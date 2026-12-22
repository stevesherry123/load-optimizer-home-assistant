"""Execute the actual EV options methods without importing Home Assistant."""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

ROOT = Path(__file__).resolve().parents[1] / "custom_components/load_optimizer"
spec = importlib.util.spec_from_file_location("ev_options_constants", ROOT / "const.py")
constants = importlib.util.module_from_spec(spec)
spec.loader.exec_module(constants)


class FlowBase:
    def async_show_menu(self, **kwargs):
        return {"type": "menu", **kwargs}

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_abort(self, **kwargs):
        return {"type": "abort", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}


class EVOptionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tree = ast.parse((ROOT / "config_flow.py").read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name == "LoadOptimizerOptionsFlow")
        namespace = {k: v for k, v in vars(constants).items() if k.isupper()}
        namespace.update({"config_entries": SimpleNamespace(OptionsFlow=FlowBase),
                          "_ApplianceValidationFlow": type("ApplianceValidationFlow", (), {}),
                          "vol": SimpleNamespace(Schema=lambda value: value),
                          "_ev_schema": Mock(return_value={"ev": "schema"}),
                          "_ev_input_errors": Mock(return_value={}),
                          "_price_cap_schema": Mock(return_value={"region": "schema"})})
        exec(compile(ast.Module(body=[cls], type_ignores=[]), "<ev-options>", "exec"), namespace)
        self.namespace = namespace
        self.flow = namespace[cls.name]()
        async def execute(function, *args):
            return function(*args)
        self.flow.hass = SimpleNamespace(async_add_executor_job=execute)
        self.data = {"load_type": "ev_charging", "name": "Car", "battery_entity": "sensor.old",
                     "target_percent_entity": "sensor.target", "ready_by": "08:00"}
        self.options = {"target_percent": 85, "price_cap_region": "Merseyside and Northern Wales",
                        "connection_status_entity": "sensor.connected"}
        self.flow.config_entry = SimpleNamespace(data=self.data, options=self.options, entry_id="unchanged")

    async def test_ev_gets_only_ev_and_benchmark_menu(self):
        result = await self.flow.async_step_init()
        self.assertEqual(result["menu_options"], ["ev", "price_cap"])

    async def test_learned_appliance_menu_is_unchanged(self):
        self.data["load_type"] = "learned_appliance"
        result = await self.flow.async_step_init()
        self.assertEqual(result["menu_options"], ["appliances_tariff", "programmes", "optimisation", "publishing",
                                                 "price_cap", "dishwasher_control"])

    async def test_unsupported_type_still_aborts(self):
        self.data["load_type"] = "future_type"
        self.assertEqual((await self.flow.async_step_init())["reason"], "not_supported")

    async def test_form_prefills_merged_settings_with_options_taking_precedence(self):
        result = await self.flow.async_step_ev()
        self.assertEqual(result["step_id"], "ev")
        self.namespace["_ev_schema"].assert_called_once_with({**self.data, **self.options})

    async def test_save_preserves_unrelated_settings_and_identity(self):
        result = await self.flow.async_step_ev({"battery_entity": "sensor.new", "target_percent": 90,
                                                "target_percent_entity": "sensor.target",
                                                "connection_status_entity": "sensor.connected", "ready_by": ""})
        self.assertEqual(result["data"]["price_cap_region"], self.options["price_cap_region"])
        self.assertEqual(result["data"]["target_percent"], 90)
        self.assertEqual(self.flow.config_entry.entry_id, "unchanged")
        self.assertEqual(self.data["battery_entity"], "sensor.old")
        self.assertEqual(self.options["target_percent"], 85)

    async def test_omitted_optional_references_override_old_data_and_options(self):
        result = await self.flow.async_step_ev({"charge_power_kw": 7.2})
        merged = {**self.data, **result["data"]}
        for key in ("target_percent_entity", "connection_status_entity", "ready_by"):
            self.assertEqual(merged[key], "")
        self.assertEqual(merged["target_percent"], 85)

    async def test_modes_and_price_ceiling_are_saved_and_preserved_across_sections(self):
        result = await self.flow.async_step_ev({"charging_mode": "opportunistic", "maximum_price_p_per_kwh": -1})
        self.assertEqual(result["data"]["charging_mode"], "opportunistic")
        self.assertEqual(result["data"]["maximum_price_p_per_kwh"], -1)
        self.options.update(result["data"])
        result = await self.flow.async_step_price_cap({"price_cap_region": "London"})
        self.assertEqual(result["data"]["charging_mode"], "opportunistic")
        self.assertEqual(result["data"]["maximum_price_p_per_kwh"], -1)

    async def test_benchmark_edit_preserves_ev_options(self):
        result = await self.flow.async_step_price_cap({"price_cap_region": "North Western England"})
        self.assertEqual(result["data"]["target_percent"], 85)
        self.assertEqual(result["data"]["connection_status_entity"], "sensor.connected")

    async def test_invalid_input_leaves_saved_options_unchanged(self):
        self.namespace["_ev_input_errors"].return_value = {"ready_by": "invalid_ready_by"}
        result = await self.flow.async_step_ev({"ready_by": "25:00"})
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["errors"], {"ready_by": "invalid_ready_by"})
        self.assertEqual(self.flow.config_entry.options, self.options)

    async def test_dishwasher_form_inherits_migrated_references_read_only(self):
        migrated = {"bosch_power_switch": "switch.dishwasher", "bosch_device_id": "migrated-device"}
        self.flow.hass = SimpleNamespace(data={constants.DOMAIN: {
            "unchanged": SimpleNamespace(orchestrator=SimpleNamespace(config=migrated))
        }})
        self.assertEqual(self.flow._dishwasher_existing["bosch_power_switch"], "switch.dishwasher")
        self.assertEqual(self.flow._dishwasher_existing["bosch_device_id"], "migrated-device")
        self.data["bosch_device_id"] = "saved-device"
        self.options["bosch_power_switch"] = ""
        self.assertEqual(self.flow._dishwasher_existing["bosch_device_id"], "saved-device")
        self.assertEqual(self.flow._dishwasher_existing["bosch_power_switch"], "")
        self.assertEqual(migrated["bosch_power_switch"], "switch.dishwasher")

    async def test_dishwasher_form_without_runtime_does_not_guess_entities(self):
        self.flow.hass = SimpleNamespace(data={})
        self.assertEqual(self.flow._dishwasher_existing, self.flow._existing)
        self.flow.hass.data = {constants.DOMAIN: {"unchanged": SimpleNamespace(orchestrator=None)}}
        self.assertEqual(self.flow._dishwasher_existing, self.flow._existing)

    async def test_clear_primary_tariff_keeps_additional_sources_and_saved_data_until_review(self):
        self.data["tariff_entity"] = "sensor.old_tariff"
        self.flow._async_prepare_appliances = AsyncMock(return_value={})
        self.flow.async_step_appliance_review = AsyncMock(return_value={"type": "form"})
        submitted = {"tariff_entities": "event.alternate_rates"}
        await self.flow.async_step_appliances_tariff(submitted)
        self.assertEqual(self.flow._appliance_pending["tariff_entity"], "")
        self.assertEqual(self.flow._appliance_pending["tariff_entities"], "event.alternate_rates")
        prepared = self.flow._async_prepare_appliances.call_args.args[0]
        self.assertEqual(prepared["tariff_entity"], "")
        self.assertEqual(self.data["tariff_entity"], "sensor.old_tariff")
        self.assertNotIn("tariff_entity", submitted)
