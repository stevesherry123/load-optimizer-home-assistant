"""Config flow for Load Optimizer."""

from __future__ import annotations

import math
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector

from .const import (
    CONF_BATTERY_CAPACITY_ENTITY,
    CONF_BATTERY_ENTITY,
    CONF_BOSCH_CONNECTED_SENSOR,
    CONF_BOSCH_DEVICE_ID,
    CONF_BOSCH_DOOR_SENSOR,
    CONF_BOSCH_OPERATION_STATE_SENSOR,
    CONF_BOSCH_POWER_STATE_SENSOR,
    CONF_BOSCH_POWER_SWITCH,
    CONF_BOSCH_PROGRAM_SELECT,
    CONF_BOSCH_REMOTE_CONTROL_SENSOR,
    CONF_BOSCH_REMOTE_START_SENSOR,
    CONF_BOSCH_SELECTED_PROGRAM_SENSOR,
    CONF_BOSCH_START_BUTTON,
    CONF_CHARGE_POWER_KW,
    CONF_CHARGING_MODE,
    CONF_MAXIMUM_PRICE,
    DEFAULT_CHARGING_MODE,
    DEFAULT_MAXIMUM_PRICE,
    EV_CHARGING_MODES,
    CONF_CHARGER_EFFICIENCY,
    CONF_BLOCKED_WINDOW_ENTITY,
    CONF_FREE_WINDOW_ENTITY,
    CONF_COST_CANDIDATE_INTERVAL,
    CONF_COST_FORECAST_HOURS,
    CONF_COST_FORECAST_INTERVAL,
    CONF_COST_SEARCH_HOURS,
    CONF_GREEN_WINDOW_ENTITY,
    CONF_INSTANCES_YAML,
    CONF_CONNECTION_STATUS_ENTITY,
    CONF_LOAD_TYPE,
    CONF_PUBLISH_COST_FORECAST,
    CONF_PUBLISH_DIAGNOSTICS,
    CONF_PUBLISH_PROFILE_DATA,
    CONF_PRICE_CAP_PAYMENT_METHOD,
    CONF_PRICE_CAP_REGION,
    CONF_READY_BY,
    CONF_SCAN_INTERVAL,
    CONF_SCHEDULE_PREFERENCE_WEIGHT_PENCE,
    CONF_SLOT_MINUTES,
    CONF_TARGET_PERCENT,
    CONF_TARGET_PERCENT_ENTITY,
    CONF_TARIFF_ENTITIES,
    CONF_TARIFF_ENTITY,
    CONF_TARIFF_PRICE_UNIT,
    CONF_TARIFF_TIMEZONE,
    DEFAULT_CHARGER_EFFICIENCY,
    DEFAULT_LEGACY_SCAN_INTERVAL_SECONDS,
    DEFAULT_NAME,
    DEFAULT_PRICE_CAP_REGION,
    DEFAULT_PRICE_CAP_PAYMENT_METHOD,
    DEFAULT_SLOT_MINUTES,
    DEFAULT_TARGET_PERCENT,
    DEFAULT_TARIFF_PRICE_UNIT,
    DEFAULT_TARIFF_TIMEZONE,
    DOMAIN,
    LOAD_TYPE_LEARNED_APPLIANCE,
    LOAD_TYPE_EV,
    OFGEM_REGIONS,
    PRICE_CAP_PAYMENT_METHODS,
    PRICE_UNITS,
)
from .legacy.app_runtime import PROGRAM_CLASSIFICATIONS, normalise_program, normalise_program_policy
from .legacy.config_validation import (
    ApplianceConfiguration,
    ConfigurationError,
    validate_appliance_options,
    edit_program_policy,
)


def _programme_suggestions(hass, item):
    """Read current and learned names only for the appliance being reviewed."""
    prefix = f"sensor.load_optimizer_{item['instance_id']}_"
    source = item.get("program_sensor")
    live = hass.states.get(source) if source else None
    names = [live.state] if live else []
    power = hass.states.get(prefix + "power")
    program = hass.states.get(prefix + "program")
    learned = hass.states.get(prefix + "learned_programs")
    if (learned and power and program and item.get("power_sensor")
            and power.attributes.get("source_entity") == item["power_sensor"]
            and program.attributes.get("source_entity") == (source or None)):
        rows = learned.attributes.get("programs")
        if isinstance(rows, (list, tuple)):
            names.extend(row.get("program") for row in rows if isinstance(row, dict))
    configured = {normalise_program(row["program"]) for row in item["program_policies"]}
    observed = {normalise_program(name) for name in names if isinstance(name, str)}
    return sorted(name for name in observed - configured
                  if name.casefold() not in {"unknown", "unavailable", "none", "idle"}
                  and re.fullmatch(r"[\w][\w .-]{0,79}", name) and name == name.strip())


def _appliance_review(hass, config: ApplianceConfiguration) -> str:
    """Describe a read-only snapshot; missing sources never prevent saving."""
    lines = [f"Appliances: {len(config.instances)}.",
             "Appliance IDs: " + ", ".join(item["instance_id"] for item in config.instances) + "."]
    sources = {}
    policy_count = 0
    for item in config.instances:
        policy_count += len(item["program_policies"])
        if suggestions := _programme_suggestions(hass, item):
            extra = f" (+{len(suggestions) - 8} more)" if len(suggestions) > 8 else ""
            lines.append(f"Appliance {item['instance_id']} has observed programmes without a policy: "
                         + ", ".join(suggestions[:8]) + extra
                         + ". Review these names in programme policies. Discovery adds no permissions.")
        if not item["program_policies"]:
            lines.append(f"Appliance {item['instance_id']} has no programme policies; learning works but recommendations need an eligible policy.")
        for key, unit in (("power_sensor", "W"), ("energy_sensor", "kWh"),
                          ("program_sensor", None), ("state_sensor", None),
                          ("schedule_earliest_start_entity", None), ("schedule_latest_finish_entity", None),
                          ("green_window_entity", None), ("blocked_window_entity", None), ("free_window_entity", None)):
            if entity_id := item.get(key):
                entity_ids = entity_id.split(",") if key in {
                    "green_window_entity", "blocked_window_entity", "free_window_entity",
                } else [entity_id]
                for source_id in entity_ids:
                    sources.setdefault(source_id.strip(), set()).add(unit)
    tariffs = config.options.get(CONF_TARIFF_ENTITIES, "")
    tariffs = tariffs.split(",") if isinstance(tariffs, str) else tariffs
    tariffs = {str(item).strip() for item in tariffs if str(item).strip()}
    if primary := config.options.get(CONF_TARIFF_ENTITY):
        tariffs.add(primary.strip())
    for entity_id in tariffs:
        sources.setdefault(entity_id, set()).add(None)
    lines.append(f"Programme policies: {policy_count}. Tariff sources: {len(tariffs)}.")
    if not tariffs:
        lines.append("No tariff source: learning can continue, but priced recommendations will not be available.")
    warnings = []
    for entity_id, units in sorted(sources.items()):
        state = hass.states.get(entity_id)
        if state is None or state.state in {"unknown", "unavailable"}:
            warnings.append(f"{entity_id}: not currently available; check the source integration.")
            continue
        for expected in sorted(unit for unit in units if unit):
            actual = state.attributes.get("unit_of_measurement")
            if actual != expected:
                warnings.append(f"{entity_id}: verify the source reports {expected}; units are not converted automatically.")
            try:
                if not math.isfinite(float(state.state)):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"{entity_id}: the source is not currently a finite number.")
    lines.extend(warnings[:20])
    if len(warnings) > 20:
        lines.append(f"{len(warnings) - 20} further source checks need attention.")
    lines.append("This is a source snapshot, not a test of a complete future tariff or remote start. Saving does not enable control or automatic runs. Changes reload the runtime; wait until appliance captures have finished before saving.")
    return "\n\n".join(lines)


class _ApplianceValidationFlow:
    """Share setup/edit validation without persisting anything before review."""

    async def _async_prepare_appliances(self, values):
        self._appliance_pending = None
        self._appliance_summary = ""
        self._validation_details = ""
        try:
            config = await self.hass.async_add_executor_job(validate_appliance_options, values)
        except ConfigurationError as error:
            self._validation_details = str(error)
            field = error.field if error.field in values else CONF_INSTANCES_YAML
            return {field: "invalid_appliance_configuration"}
        self._appliance_summary = _appliance_review(self.hass, config)
        return {}

    async def async_step_appliance_review(self, user_input=None):
        """Save only after the user has reviewed the read-only source snapshot."""
        if not getattr(self, "_appliance_pending", None):
            return self.async_abort(reason="no_pending_configuration")
        errors = self._appliance_save_errors() if user_input is not None else {}
        if user_input is not None and not errors:
            pending = self._appliance_pending
            self._appliance_pending = None
            return await self._async_save_appliances(pending)
        return self.async_show_form(
            step_id="appliance_review", data_schema=vol.Schema({}), last_step=True,
            errors=errors,
            description_placeholders={"summary": self._appliance_summary},
        )

    def _appliance_save_errors(self):
        return {}


def _price_cap_schema(existing: dict[str, Any] | None = None) -> dict[Any, Any]:
    """Return shared Ofgem price-cap configuration fields."""
    existing = existing or {}
    return {
        vol.Required(
            CONF_PRICE_CAP_REGION,
            default=existing.get(CONF_PRICE_CAP_REGION, DEFAULT_PRICE_CAP_REGION),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=OFGEM_REGIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(
            CONF_PRICE_CAP_PAYMENT_METHOD,
            default=existing.get(
                CONF_PRICE_CAP_PAYMENT_METHOD,
                DEFAULT_PRICE_CAP_PAYMENT_METHOD,
            ),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=PRICE_CAP_PAYMENT_METHODS,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }


def _ev_schema(existing: dict[str, Any] | None = None) -> dict[Any, Any]:
    """Share setup/edit fields; optional references are suggestions, not defaults."""
    existing = existing or {}
    schema: dict[Any, Any] = {}
    for key, required, domain in (
        (CONF_TARIFF_ENTITY, True, None),
        (CONF_BATTERY_ENTITY, True, "sensor"),
        (CONF_BATTERY_CAPACITY_ENTITY, True, "sensor"),
        (CONF_TARGET_PERCENT_ENTITY, False, "sensor"),
        (CONF_CONNECTION_STATUS_ENTITY, False, ["sensor", "binary_sensor"]),
    ):
        value = existing.get(key)
        kwargs = {}
        if value:
            kwargs = (
                {"default": value} if required
                else {"description": {"suggested_value": value}}
            )
        marker = vol.Required if required else vol.Optional
        config = (
            selector.EntitySelectorConfig(domain=domain)
            if domain else selector.EntitySelectorConfig()
        )
        schema[marker(key, **kwargs)] = selector.EntitySelector(config)
    power_default = (
        {"default": existing[CONF_CHARGE_POWER_KW]}
        if CONF_CHARGE_POWER_KW in existing else {}
    )
    schema.update(
        {
            vol.Optional(
                CONF_TARIFF_TIMEZONE,
                default=existing.get(CONF_TARIFF_TIMEZONE, DEFAULT_TARIFF_TIMEZONE),
            ): str,
            vol.Optional(
                CONF_TARIFF_PRICE_UNIT,
                default=existing.get(CONF_TARIFF_PRICE_UNIT, DEFAULT_TARIFF_PRICE_UNIT),
            ): selector.SelectSelector(selector.SelectSelectorConfig(
                options=PRICE_UNITS, mode=selector.SelectSelectorMode.DROPDOWN,
            )),
            vol.Optional(CONF_CHARGING_MODE, default=existing.get(CONF_CHARGING_MODE, DEFAULT_CHARGING_MODE)):
                selector.SelectSelector(selector.SelectSelectorConfig(options=[
                    {"value": "required", "label": "Required charging"},
                    {"value": "opportunistic", "label": "Opportunistic charging"},
                ], mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Optional(CONF_MAXIMUM_PRICE, default=existing.get(CONF_MAXIMUM_PRICE, DEFAULT_MAXIMUM_PRICE)):
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=-1000, max=1000, step=0.01, unit_of_measurement="p/kWh", mode=selector.NumberSelectorMode.BOX,
                )),
            vol.Required(CONF_CHARGE_POWER_KW, **power_default):
                vol.All(vol.Coerce(float), vol.Range(min=0.1, max=50)),
            vol.Optional(
                CONF_TARGET_PERCENT,
                default=existing.get(CONF_TARGET_PERCENT, DEFAULT_TARGET_PERCENT),
            ): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
            vol.Optional(
                CONF_CHARGER_EFFICIENCY,
                default=existing.get(CONF_CHARGER_EFFICIENCY, DEFAULT_CHARGER_EFFICIENCY),
            ): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=1)),
            vol.Optional(
                CONF_SLOT_MINUTES,
                default=existing.get(CONF_SLOT_MINUTES, DEFAULT_SLOT_MINUTES),
            ): vol.All(vol.Coerce(float), vol.Range(min=5, max=120)),
            vol.Optional(
                CONF_READY_BY,
                description={"suggested_value": existing[CONF_READY_BY]}
                if existing.get(CONF_READY_BY) else {},
            ): str,
        }
    )
    return schema


def _ev_input_errors(values: dict[str, Any]) -> dict[str, str]:
    """Validate values that cannot be expressed in HA's serializable form schema."""
    errors = {}
    mode = values.get(CONF_CHARGING_MODE, DEFAULT_CHARGING_MODE)
    if not isinstance(mode, str) or mode not in EV_CHARGING_MODES:
        errors[CONF_CHARGING_MODE] = "invalid_charging_mode"
    ready_by = values.get(CONF_READY_BY)
    if ready_by and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(ready_by)) is None:
        errors[CONF_READY_BY] = "invalid_ready_by"
    try:
        ZoneInfo(values.get(CONF_TARIFF_TIMEZONE, DEFAULT_TARIFF_TIMEZONE))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        errors[CONF_TARIFF_TIMEZONE] = "invalid_timezone"
    for key in (CONF_CHARGE_POWER_KW, CONF_TARGET_PERCENT, CONF_CHARGER_EFFICIENCY,
                CONF_SLOT_MINUTES, CONF_MAXIMUM_PRICE):
        if key not in values:
            continue
        try:
            number = float(values[key])
            if not math.isfinite(number) or isinstance(values[key], bool):
                raise ValueError
            if key == CONF_SLOT_MINUTES and not number.is_integer():
                raise ValueError
            if key == CONF_MAXIMUM_PRICE and not -1000 <= number <= 1000:
                raise ValueError
        except (ValueError, TypeError, OverflowError):
            errors[key] = "invalid_number"
    return errors


class LoadOptimizerConfigFlow(_ApplianceValidationFlow, config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a Load Optimizer config flow."""

    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Return the options flow."""
        return LoadOptimizerOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Choose a Load Optimizer setup path."""
        if user_input is not None:
            self._name = user_input[CONF_NAME]
            if user_input[CONF_LOAD_TYPE] == LOAD_TYPE_LEARNED_APPLIANCE:
                return await self.async_step_learned_appliance()
            return await self.async_step_ev()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
                    vol.Required(CONF_LOAD_TYPE, default=LOAD_TYPE_LEARNED_APPLIANCE): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[LOAD_TYPE_LEARNED_APPLIANCE, LOAD_TYPE_EV],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )


    async def async_step_ev(self, user_input: dict[str, Any] | None = None):
        """Create a new EV optimizer load."""
        errors = await self.hass.async_add_executor_job(_ev_input_errors, user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            user_input[CONF_SLOT_MINUTES] = int(user_input.get(CONF_SLOT_MINUTES, DEFAULT_SLOT_MINUTES))
            user_input[CONF_NAME] = self._name
            user_input[CONF_LOAD_TYPE] = LOAD_TYPE_EV
            await self.async_set_unique_id(f"{LOAD_TYPE_EV}_{str(self._name).lower()}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=self._name, data=user_input)

        return self.async_show_form(
            step_id="ev",
            errors=errors,
            data_schema=vol.Schema(
                {
                    **_ev_schema(),
                    **_price_cap_schema(),
                }
            ),
        )

    async def async_step_learned_appliance(
        self, user_input: dict[str, Any] | None = None
    ):
        """Create the learned-appliance runtime."""
        if any(
            entry.data.get(CONF_LOAD_TYPE) == LOAD_TYPE_LEARNED_APPLIANCE
            for entry in self._async_current_entries()
        ):
            return self.async_abort(reason="learned_appliance_already_configured")
        errors = {}
        if user_input is not None:
            errors = await self._async_prepare_appliances(user_input)
            if not errors:
                self._appliance_pending = dict(user_input)
                return await self.async_step_appliance_review()

        schema = vol.Schema(
            {
                vol.Required(CONF_INSTANCES_YAML): selector.TextSelector(
                    selector.TextSelectorConfig(multiline=True)
                ),
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=DEFAULT_LEGACY_SCAN_INTERVAL_SECONDS,
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
                vol.Optional(CONF_TARIFF_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig()
                ),
                vol.Optional(CONF_TARIFF_ENTITIES): str,
                vol.Optional(
                    CONF_TARIFF_TIMEZONE,
                    default=DEFAULT_TARIFF_TIMEZONE,
                ): str,
                vol.Optional(
                    CONF_TARIFF_PRICE_UNIT,
                    default=DEFAULT_TARIFF_PRICE_UNIT,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=PRICE_UNITS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_GREEN_WINDOW_ENTITY): str,
                vol.Optional(CONF_BLOCKED_WINDOW_ENTITY): str,
                vol.Optional(CONF_FREE_WINDOW_ENTITY): str,
                vol.Optional(CONF_COST_SEARCH_HOURS, default=24): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=72)
                ),
                vol.Optional(CONF_COST_FORECAST_HOURS, default=12): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=72)
                ),
                vol.Optional(CONF_COST_FORECAST_INTERVAL, default=30): vol.All(
                    vol.Coerce(int), vol.Range(min=5, max=60)
                ),
                vol.Optional(CONF_COST_CANDIDATE_INTERVAL, default=5): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=30)
                ),
                vol.Optional(
                    CONF_SCHEDULE_PREFERENCE_WEIGHT_PENCE,
                    default=0.1,
                ): vol.All(vol.Coerce(float), vol.Range(min=0, max=10)),
                vol.Optional(CONF_PUBLISH_DIAGNOSTICS, default=False): bool,
                vol.Optional(CONF_PUBLISH_PROFILE_DATA, default=True): bool,
                vol.Optional(CONF_PUBLISH_COST_FORECAST, default=True): bool,
                **_price_cap_schema(),
            }
        )
        return self.async_show_form(
            step_id="learned_appliance",
            errors=errors,
            description_placeholders={"validation_details": getattr(self, "_validation_details", "")},
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
        )

    async def _async_save_appliances(self, values):
        """Keep the single-hub guard at the final save, including racing flows."""
        await self.async_set_unique_id(LOAD_TYPE_LEARNED_APPLIANCE)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=self._name, data={
            **values, CONF_NAME: self._name, CONF_LOAD_TYPE: LOAD_TYPE_LEARNED_APPLIANCE,
        })


class LoadOptimizerOptionsFlow(_ApplianceValidationFlow, config_entries.OptionsFlow):
    """Edit load settings without exposing one giant form."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Route to the options supported by this load type."""
        load_type = self.config_entry.data.get(CONF_LOAD_TYPE)
        if load_type == LOAD_TYPE_EV:
            return self.async_show_menu(step_id="init", menu_options=["ev", "price_cap"])
        if load_type != LOAD_TYPE_LEARNED_APPLIANCE:
            return self.async_abort(reason="not_supported")

        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "appliances_tariff",
                "programmes",
                "optimisation",
                "publishing",
                "price_cap",
                "dishwasher_control",
            ],
        )

    @property
    def _existing(self) -> dict[str, Any]:
        """Return setup data with saved options taking precedence."""
        return {**self.config_entry.data, **self.config_entry.options}

    def _save_section(self, user_input: dict[str, Any]):
        """Merge one options section without discarding the other sections."""
        return self.async_create_entry(
            title="",
            data={**self.config_entry.options, **user_input},
        )

    @property
    def _dishwasher_existing(self) -> dict[str, Any]:
        """Show migrated controller references without changing or activating them."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        controller = getattr(coordinator, "orchestrator", None)
        return {**getattr(controller, "config", {}), **self._existing}

    async def async_step_ev(self, user_input: dict[str, Any] | None = None):
        """Edit EV inputs without replacing its config entry or opt-ins."""
        errors = await self.hass.async_add_executor_job(_ev_input_errors, user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            updates = dict(user_input)
            if CONF_SLOT_MINUTES in updates:
                updates[CONF_SLOT_MINUTES] = int(updates[CONF_SLOT_MINUTES])
            for field in (CONF_TARGET_PERCENT_ENTITY, CONF_CONNECTION_STATUS_ENTITY, CONF_READY_BY):
                updates.setdefault(field, "")
            return self._save_section(updates)
        return self.async_show_form(
            step_id="ev",
            errors=errors,
            data_schema=vol.Schema(_ev_schema(self._existing)),
        )

    async def async_step_programmes(self, user_input=None):
        """Pick a configured or observed programme without changing the hub."""
        if user_input is None:
            self._policy_original = self._existing.get(CONF_INSTANCES_YAML)
            try:
                config = await self.hass.async_add_executor_job(validate_appliance_options, self._existing)
            except ConfigurationError:
                return self.async_abort(reason="check_appliances")
            self._choices = {}
            for item in config.instances:
                known = {normalise_program(row["program"]): row for row in item["program_policies"]}
                for name in _programme_suggestions(self.hass, item):
                    known.setdefault(name, None)
                for name, row in sorted(known.items()):
                    self._choices[str(len(self._choices))] = (item["instance_id"], name, row)
            if not self._choices:
                return self.async_abort(reason="no_programmes")
        else:
            self._selection = self._choices[user_input["choice"]]
            return await self.async_step_programme_edit()
        choices = [{"value": key, "label": f"{instance} · {name}" + (" (new)" if row is None else "")}
                   for key, (instance, name, row) in self._choices.items()]
        return self.async_show_form(step_id="programmes", data_schema=vol.Schema({
            vol.Required("choice"): selector.SelectSelector(selector.SelectSelectorConfig(
                options=choices, mode=selector.SelectSelectorMode.DROPDOWN)),
        }))

    async def async_step_programme_edit(self, user_input=None):
        instance, name, row = self._selection
        policy = normalise_program_policy(row or {"program": name, "enabled": False})
        flags = ("enabled", "allow_normal_recommendation", "allow_negative_price_run")
        if user_input is not None:
            if self._existing.get(CONF_INSTANCES_YAML) != self._policy_original:
                return self.async_abort(reason="policy_changed")
            try:
                raw = await self.hass.async_add_executor_job(
                    edit_program_policy, self._existing, instance, name, user_input)
            except ConfigurationError:
                return self.async_abort(reason="check_appliances")
            if await self._async_prepare_appliances({**self._existing, CONF_INSTANCES_YAML: raw}):
                return self.async_abort(reason="check_appliances")
            self._appliance_pending = {CONF_INSTANCES_YAML: raw}
            updated = normalise_program_policy({**(row or {}), **user_input, "program": name})
            fields = ("classification", "preference_rank", *flags)
            details = ", ".join(f"{key.replace('_', ' ')} {policy[key]} → {updated[key]}" for key in fields)
            self._appliance_summary = (f"Appliance {instance}, programme {name}. {details}. "
                                       "Eligibility changes can affect existing automatic schedules.\n\n"
                                       + self._appliance_summary)
            return await self.async_step_appliance_review()
        return self.async_show_form(step_id="programme_edit",
            description_placeholders={"appliance": instance, "programme": name},
            data_schema=vol.Schema({
                vol.Required("classification", default=policy["classification"]): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=sorted(PROGRAM_CLASSIFICATIONS))),
                vol.Required("preference_rank", default=policy["preference_rank"]): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=100)),
                **{vol.Required(key, default=policy[key]): bool for key in flags},
            }))

    async def async_step_appliances_tariff(
        self, user_input: dict[str, Any] | None = None
    ):
        """Edit appliance sources and tariff inputs."""
        errors = {}
        if user_input is not None:
            user_input = dict(user_input)
            user_input.setdefault(CONF_TARIFF_ENTITY, "")
            errors = await self._async_prepare_appliances({**self._existing, **user_input})
            if not errors:
                self._appliance_pending = dict(user_input)
                return await self.async_step_appliance_review()
            errors = {key if key in {
                CONF_INSTANCES_YAML, CONF_SCAN_INTERVAL, CONF_TARIFF_ENTITY, CONF_TARIFF_ENTITIES,
                CONF_TARIFF_TIMEZONE, CONF_TARIFF_PRICE_UNIT, CONF_GREEN_WINDOW_ENTITY,
                CONF_BLOCKED_WINDOW_ENTITY, CONF_FREE_WINDOW_ENTITY,
            } else CONF_INSTANCES_YAML: value for key, value in errors.items()}

        existing = {**self._existing, **(user_input or {})}
        return self.async_show_form(
            step_id="appliances_tariff",
            errors=errors,
            description_placeholders={"validation_details": getattr(self, "_validation_details", "")},
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_INSTANCES_YAML,
                        default=existing.get(CONF_INSTANCES_YAML, ""),
                    ): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=existing.get(
                            CONF_SCAN_INTERVAL,
                            DEFAULT_LEGACY_SCAN_INTERVAL_SECONDS,
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
                    vol.Optional(
                        CONF_TARIFF_ENTITY,
                        description={"suggested_value": existing[CONF_TARIFF_ENTITY]}
                        if existing.get(CONF_TARIFF_ENTITY) else {},
                    ): selector.EntitySelector(selector.EntitySelectorConfig()),
                    vol.Optional(
                        CONF_TARIFF_ENTITIES,
                        default=existing.get(CONF_TARIFF_ENTITIES, ""),
                    ): str,
                    vol.Optional(
                        CONF_TARIFF_TIMEZONE,
                        default=existing.get(
                            CONF_TARIFF_TIMEZONE,
                            DEFAULT_TARIFF_TIMEZONE,
                        ),
                    ): str,
                    vol.Optional(
                        CONF_TARIFF_PRICE_UNIT,
                        default=existing.get(
                            CONF_TARIFF_PRICE_UNIT,
                            DEFAULT_TARIFF_PRICE_UNIT,
                        ),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=PRICE_UNITS,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(
                        CONF_GREEN_WINDOW_ENTITY,
                        default=existing.get(CONF_GREEN_WINDOW_ENTITY, ""),
                    ): str,
                    vol.Optional(
                        CONF_BLOCKED_WINDOW_ENTITY,
                        default=existing.get(CONF_BLOCKED_WINDOW_ENTITY, ""),
                    ): str,
                    vol.Optional(
                        CONF_FREE_WINDOW_ENTITY,
                        default=existing.get(CONF_FREE_WINDOW_ENTITY, ""),
                    ): str,
                }
            ),
        )

    async def _async_save_appliances(self, values):
        return self._save_section(values)

    def _appliance_save_errors(self):
        """Do not reload learned-hub settings during a capture or queued start."""
        if self.config_entry.data.get(CONF_LOAD_TYPE) != LOAD_TYPE_LEARNED_APPLIANCE:
            return {}
        if hasattr(self, "_policy_original") and self._existing.get(CONF_INSTANCES_YAML) != self._policy_original:
            return {"base": "policy_changed"}
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        if coordinator is None:
            return {}
        memory = coordinator.legacy_runtime.state or {}
        if any(item.get("cycle_start") for item in memory.get("instances", {}).values()):
            return {"base": "active_appliance_capture"}
        if coordinator.orchestrator and coordinator.orchestrator.state.get("request"):
            return {"base": "appliance_request_pending"}
        return {}

    async def async_step_optimisation(
        self, user_input: dict[str, Any] | None = None
    ):
        """Edit cost-search and scheduling settings."""
        errors = self._appliance_save_errors() if user_input is not None else {}
        if user_input is not None and not errors:
            return self._save_section(user_input)

        existing = {**self._existing, **(user_input or {})}
        return self.async_show_form(
            step_id="optimisation",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_COST_SEARCH_HOURS,
                        default=existing.get(CONF_COST_SEARCH_HOURS, 24),
                    ): selector.NumberSelector(selector.NumberSelectorConfig(
                        min=1, max=72, step=1, mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="h",
                    )),
                    vol.Optional(
                        CONF_COST_FORECAST_HOURS,
                        default=existing.get(CONF_COST_FORECAST_HOURS, 12),
                    ): selector.NumberSelector(selector.NumberSelectorConfig(
                        min=1, max=72, step=1, mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="h",
                    )),
                    vol.Optional(
                        CONF_COST_FORECAST_INTERVAL,
                        default=existing.get(CONF_COST_FORECAST_INTERVAL, 30),
                    ): selector.NumberSelector(selector.NumberSelectorConfig(
                        min=5, max=60, step=1, mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )),
                    vol.Optional(
                        CONF_COST_CANDIDATE_INTERVAL,
                        default=existing.get(CONF_COST_CANDIDATE_INTERVAL, 5),
                    ): selector.NumberSelector(selector.NumberSelectorConfig(
                        min=1, max=30, step=1, mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )),
                    vol.Optional(
                        CONF_SCHEDULE_PREFERENCE_WEIGHT_PENCE,
                        default=existing.get(
                            CONF_SCHEDULE_PREFERENCE_WEIGHT_PENCE,
                            0.1,
                        ),
                    ): vol.All(vol.Coerce(float), vol.Range(min=0, max=10)),
                }
            ),
        )

    async def async_step_publishing(
        self, user_input: dict[str, Any] | None = None
    ):
        """Edit optional diagnostic and forecast publishing settings."""
        errors = self._appliance_save_errors() if user_input is not None else {}
        if user_input is not None and not errors:
            return self._save_section(user_input)

        existing = {**self._existing, **(user_input or {})}
        return self.async_show_form(
            step_id="publishing",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_PUBLISH_DIAGNOSTICS,
                        default=existing.get(CONF_PUBLISH_DIAGNOSTICS, False),
                    ): bool,
                    vol.Optional(
                        CONF_PUBLISH_PROFILE_DATA,
                        default=existing.get(CONF_PUBLISH_PROFILE_DATA, True),
                    ): bool,
                    vol.Optional(
                        CONF_PUBLISH_COST_FORECAST,
                        default=existing.get(CONF_PUBLISH_COST_FORECAST, True),
                    ): bool,
                }
            ),
        )

    async def async_step_dishwasher_control(
        self, user_input: dict[str, Any] | None = None
    ):
        """Edit optional Home Connect dishwasher control references."""
        errors = self._appliance_save_errors() if user_input is not None else {}
        if user_input is not None and not errors:
            return self._save_section(user_input)

        existing = {**self._dishwasher_existing, **(user_input or {})}
        schema: dict[Any, Any] = {}
        entity_fields = (
            CONF_BOSCH_POWER_SWITCH,
            CONF_BOSCH_PROGRAM_SELECT,
            CONF_BOSCH_START_BUTTON,
            CONF_BOSCH_SELECTED_PROGRAM_SENSOR,
            CONF_BOSCH_POWER_STATE_SENSOR,
            CONF_BOSCH_CONNECTED_SENSOR,
            CONF_BOSCH_DOOR_SENSOR,
            CONF_BOSCH_REMOTE_CONTROL_SENSOR,
            CONF_BOSCH_REMOTE_START_SENSOR,
            CONF_BOSCH_OPERATION_STATE_SENSOR,
        )
        schema[
            vol.Optional(
                CONF_BOSCH_DEVICE_ID,
                default=existing.get(CONF_BOSCH_DEVICE_ID, ""),
            )
        ] = str
        for field in entity_fields:
            key = (vol.Optional(field, default=existing[field])
                   if existing.get(field) else vol.Optional(field))
            schema[key] = selector.EntitySelector(selector.EntitySelectorConfig())
        return self.async_show_form(
            step_id="dishwasher_control",
            errors=errors,
            data_schema=vol.Schema(schema),
        )

    async def async_step_price_cap(
        self, user_input: dict[str, Any] | None = None
    ):
        """Edit the regional Ofgem benchmark configuration."""
        errors = self._appliance_save_errors() if user_input is not None else {}
        if user_input is not None and not errors:
            return self._save_section(user_input)

        return self.async_show_form(
            step_id="price_cap",
            errors=errors,
            data_schema=vol.Schema(_price_cap_schema({**self._existing, **(user_input or {})})),
        )
