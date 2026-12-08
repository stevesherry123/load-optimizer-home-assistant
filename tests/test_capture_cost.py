"""Reconcile the running capture against the independent offline receipt."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components/load_optimizer"))
from legacy.app_runtime import instance_configs, update_instance
from legacy.capture_cost import advance_cost, remember_rates
from dev.reconcile_cycle_cost import reconcile


class CaptureCostTests(unittest.TestCase):
    def test_interval_parity_at_midnight_and_both_clock_changes(self):
        for day in ("2026-03-29T00:59:30+00:00", "2026-10-25T01:59:30+01:00",
                    "2026-12-07T23:59:30+00:00"):
            start = datetime.fromisoformat(day)
            periods = [
                {"start": start + timedelta(seconds=a), "end": start + timedelta(seconds=b),
                 "price_p_per_kwh": rate}
                for a, b, rate in [(-60, 30, 28), (30, 90, -12), (90, 180, 0)]
            ]
            samples = [(0, 100), (60, 2000), (120, 50)]
            state = {"capture_epoch": start.timestamp(), "profile": []}
            for offset, watts in samples:
                state["profile"].append({"offset_seconds": offset, "power_w": watts})
                advance_cost(state)
                remember_rates(state, periods)
                state = json.loads(json.dumps(state))
            expected = reconcile({
                "capture": {"start": day, "samples": samples},
                "quote": {"estimated_cost_pence": 42},
                "rates": [{**p, "start": p["start"].isoformat(), "end": p["end"].isoformat()}
                          for p in periods],
            })
            self.assertAlmostEqual(state["capture_pence"], expected["captured_cost_pence"])

    def test_missing_or_ambiguous_evidence_never_yields_a_partial_price(self):
        for rates, seconds in [([], 60), ([[0, 30, 15]], 60), ([[0, 40, 5], [30, 60, 5]], 60),
                               ([[0, 300, 20]], 181), ([[0, 300, 20]], 0)]:
            state = {"capture_rates": rates, "capture_pence": 4,
                     "profile": [{"offset_seconds": t, "power_w": 1000} for t in (0, seconds)]}
            advance_cost(state)
            self.assertIsNone(state["capture_pence"])

    def test_live_capture_freezes_at_first_idle_and_survives_feed_rollover(self):
        config, = instance_configs({
            "instances_yaml": (ROOT / "docs/examples/learned-appliance.yaml").read_text(),
            "tariff_entity": "sensor.rates", "tariff_price_unit": "p_per_kwh",
        })
        start = datetime(2026, 12, 7, 23, 54, tzinfo=timezone.utc)
        for outage in (False, True):
            db = {"schema_version": 1, "instances": {}}
            sources = {}
            with patch("legacy.app_runtime.source_state", side_effect=lambda _, key: sources.get(key)), \
                 patch("legacy.app_runtime.publish_entity") as publish, \
                 patch("legacy.app_runtime.api_request", return_value=None):
                for minute in range(18):
                    now = start + timedelta(minutes=minute)
                    sources[config["power_sensor"]] = {"state": "1000" if minute < 13 else "0"}
                    sources["sensor.rates"] = {"state": "ok", "attributes": {"rates": [{
                        "start": now.isoformat(), "end": (now + timedelta(minutes=1)).isoformat(),
                        "value_inc_vat": 30 if minute < 6 else -6,
                    }]}}
                    if outage and minute == 3:
                        del sources["sensor.rates"]
                    update_instance("fixture", db, config, now=now)
            checks = [c.args[3]["commissioning"] for c in publish.call_args_list
                      if c.args[1].endswith("_cost_status")]
            self.assertFalse(checks[0]["learned"])
            self.assertTrue(checks[-1]["learned"])
            self.assertTrue(checks[-1]["policy"])
            self.assertEqual(checks[3]["prices"], not outage)
            self.assertTrue(checks[-1]["prices"])
            instance = db["instances"]["1"]
            self.assertNotIn("capture_rates", instance)
            cost = instance["last_cycle"]["electricity_cost_pence"]
            if outage:
                self.assertIsNone(cost)
            else:
                self.assertAlmostEqual(cost, 6 / 60 * 30 - 6.5 / 60 * 6)
            profile = [c.args[3] for c in publish.call_args_list if c.args[1].endswith("_last_profile")][-1]
            self.assertEqual(profile["electricity_cost_pence"], cost)
