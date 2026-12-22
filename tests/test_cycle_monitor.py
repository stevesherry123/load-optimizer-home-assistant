"""Forecast observations remain independent of appliance and programme names."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/load_optimizer"))
from legacy.cycle_monitor import LIMIT, summary, record


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.instance = {}
        self.cycle = dict(start="a", finish="b", program="NewCycle", runtime_minutes=32,
                          energy_kwh=None, electricity_cost_pence=-2)
        self.quote = dict(program="NewCycle", start="2026-12-01T23:45:00Z",
                          finish="2026-12-02T00:15:00Z", energy_kwh=1,
                          energy_cost_pence=0, estimated_cost_pence=50,
                          observed_options={"extradry": False, "halfload": "unknown", "private": True})
        self.snapshot = {"request": {"program": "NewCycle", "recommendation_quote": self.quote}}

    def test_partial_and_negative(self):
        record(self.instance, self.cycle, self.snapshot, "test")
        record(self.instance, dict(self.cycle, start="c", runtime_minutes=28,
                                   energy_kwh=1.5, electricity_cost_pence=None), self.snapshot, "test")
        rows = self.instance["cycle_observations"]
        self.assertEqual(rows[0]["options_at_quote"], {"extradry": False})
        self.assertIsNone(rows[0]["options_changed_or_unavailable"])
        errors = summary(self.instance["forecast_totals"])["NewCycle"]["errors"]
        self.assertEqual(errors["runtime_minutes"], dict(n=2, bias=0, mae=2))
        self.assertEqual(errors["energy_kwh"], dict(n=1, bias=.5, mae=.5))
        self.assertEqual(errors["electricity_cost_pence"], dict(n=1, bias=-2, mae=2))

    def test_legacy_interval_quote_complete_and_truncated(self):
        del self.quote["energy_kwh"]
        self.quote["tariff_evidence"] = {"energy_cost_pence": -2, "period_count": 2,
                                         "periods": [{"energy_kwh": 0.4}, {"energy_kwh": 0.6}]}
        for count, expected in ((2, 1.0), (3, None)):
            self.quote["tariff_evidence"]["period_count"] = count
            record(self.instance, dict(self.cycle, start=str(count), energy_kwh=0.9), self.snapshot, "test")
            saved = self.instance["cycle_observations"][0]["forecast"]
            self.assertEqual(saved["energy_kwh"], expected)
            self.assertEqual(saved["electricity_cost_pence"], -2)
        errors = summary(self.instance["forecast_totals"])["NewCycle"]["errors"]
        self.assertEqual(errors["energy_kwh"]["n"], 1)
        self.assertEqual(errors["electricity_cost_pence"]["n"], 2)

    def test_unmatched_excluded_and_conflicting(self):
        for i, program in enumerate(("unknown", "Default", "Another")):
            record(self.instance, dict(self.cycle, start=str(i), program=program), self.snapshot, "test")
        record(self.instance, self.cycle, None, "test")
        record(self.instance, dict(self.cycle, start="x", learning_excluded=True), self.snapshot, "test")
        record(self.instance, dict(self.cycle, start="y", program_identity_conflict=True), self.snapshot, "test")
        groups = summary(self.instance["forecast_totals"])
        self.assertEqual(len(groups), 4)
        self.assertEqual(groups["NewCycle"]["excluded"], 1)
        self.assertEqual(groups["NewCycle"]["unquoted"], 2)
        for group in groups.values():
            self.assertEqual(group["errors"]["runtime_minutes"], dict(n=0, bias=None, mae=None))

    def test_bounded_and_independent(self):
        other = {}
        for target in (self.instance, other, other):
            record(target, self.cycle, None, "test")
        for i in range(LIMIT + 1):
            record(self.instance, dict(self.cycle, start=str(i)), None, "test")
        self.assertEqual(len(other["cycle_observations"]), 1)
        self.assertEqual(len(self.instance["cycle_observations"]), LIMIT)
        self.assertEqual(self.instance["cycle_observations"][0]["start"], str(LIMIT))

    def test_first_qualified_energy_pair_survives_eviction(self):
        self.quote.update(power_profile_basis="minute_energy_v1", minute_profile_sample_count=5)
        record(self.instance, self.cycle, self.snapshot, "test")
        self.assertNotIn("first_minute_comparisons", self.instance)
        for i in range(LIMIT + 2):
            record(self.instance, dict(self.cycle, start=str(i), energy_kwh=2), self.snapshot, "test")
        first = self.instance["first_minute_comparisons"]["NewCycle"]
        self.assertEqual(first["start"], "0")
        self.assertNotIn(first, self.instance["cycle_observations"])
        result = summary(self.instance["forecast_totals"])["NewCycle"]
        self.assertEqual(result["incomplete"], 1)
        self.assertEqual(result["errors"]["energy_kwh"]["n"], LIMIT + 2)
        self.assertEqual(result, summary(self.instance["forecast_totals"])["NewCycle"])
