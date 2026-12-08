"""Exercise dashboard templates with the real minimum Home Assistant runtime."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util


ROOT = Path(__file__).resolve().parents[1]
PRICE_ENTITY = "sensor.load_optimizer_1_current_energy_price"
BENCHMARK_ENTITY = "sensor.load_optimizer_ofgem_price_cap_benchmark"
CASES = (
    ("20", "27.86", "#d9f2df"),
    ("27.86", "27.86", "#fff3cd"),
    ("35", "27.86", "#ef5350"),
    ("-5", "27.86", "#d9f2df"),
    ("0", "0", "#fff3cd"),
    ("27.8601", "27.86", "#fff3cd"),
    ("27.8599", "27.86", "#fff3cd"),
    ("unknown", "27.86", "var(--ha-card-background"),
    ("unavailable", "27.86", "var(--ha-card-background"),
    ("20", "unavailable", "var(--ha-card-background"),
    ("20", "unknown", "var(--ha-card-background"),
    ("nan", "27.86", "var(--ha-card-background"),
    ("20", "inf", "var(--ha-card-background"),
)


def cards(value):
    if isinstance(value, dict):
        if "type" in value:
            yield value
        for child in value.values():
            yield from cards(child)
    elif isinstance(value, list):
        for child in value:
            yield from cards(child)


async def main():
    styles = []
    scheduling_templates = []
    measurement_templates = []
    dt_util.set_default_time_zone(ZoneInfo("Europe/London"))
    with TemporaryDirectory() as directory:
        hass = HomeAssistant(directory)
        hass.config.skip_pip = True
        for path in (
            "custom_components/load_optimizer/dashboard.yaml",
            "homeassistant/dashboards/full/load_optimizer_dashboard.yaml",
        ):
            dashboard = yaml.safe_load((ROOT / path).read_text())
            tiles = list(cards(dashboard))
            current = next(card for card in tiles if card.get("entity") == PRICE_ENTITY)
            reference = next(card for card in tiles if card.get("entity") == BENCHMARK_ENTITY)
            assert "card_mod" not in reference, "Benchmark tile must remain neutral"
            style = current["card_mod"]["style"]
            styles.append(style)
            template = Template(style, hass)
            for price, benchmark, expected in CASES:
                hass.states.async_set(PRICE_ENTITY, price)
                hass.states.async_set(BENCHMARK_ENTITY, benchmark)
                rendered = template.async_render({"config": current}, parse_result=False)
                assert "background: " + expected in rendered, (path, price, benchmark, rendered)
            print(f"{path}: {len(CASES)} colour/fallback cases passed")
            content = next(card["content"] for card in tiles if card.get("title") == "Automatic Scheduling")
            scheduling_templates.append(content)
            template = Template(content, hass)
            explanation = "sensor.load_optimizer_1_automation_explanation"
            orchestration = "sensor.load_optimizer_1_orchestration_status"
            cost = "sensor.load_optimizer_1_cost_status"
            hass.states.async_set(explanation, "waiting", {
                "summary": "Waiting for prices through the whole overnight window.",
                "blockers": ["power_source_unavailable", "blocked_window_source_unavailable"],
                "warnings": ["negative_price_retry_cooldown"],
            })
            hass.states.async_set(cost, "ready", {
                "free_window_source_ready": False,
                "decision_policy": {"cooldown_programs": [
                    {"program": "MixedLoad", "cooldown_until": "2026-10-20T13:54:00+00:00"},
                    {"program": "Quick45", "cooldown_until": "invalid"},
                ]},
            })
            rendered = template.async_render(parse_result=False)
            for expected in ("automatic starts are paused", "30-minute automatic request interval",
                             "Free-electricity pricing unavailable", "MixedLoad", "Tue 20 Oct 14:54 BST",
                             "These cooldowns apply to automatic runs only", "None recorded"):
                assert expected in rendered, (path, expected, rendered)
            assert "power_source_unavailable" not in rendered
            assert "blocked_window_source_unavailable" not in rendered
            hass.states.async_set(explanation, "appliance_scheduled", {
                "summary": "The dishwasher's own delayed-start timer is set. It is waiting, not washing.",
                "action_required": "Use the dishwasher controls to change its timer.",
                "blockers": ["appliance_delayed_start_pending"],
            })
            hass.states.async_set(cost, "ready", {"free_window_source_ready": True})
            rendered = template.async_render(parse_result=False)
            assert "waiting, not washing" in rendered
            assert "Use the dishwasher controls" in rendered
            assert "The dishwasher is waiting on its own delayed-start timer" in rendered
            assert "Automatic programme cooldowns" not in rendered
            assert "Free-electricity pricing unavailable" not in rendered
            hass.states.async_remove(explanation)
            hass.states.async_remove(cost)
            hass.states.async_set(orchestration, "queued", {"request": {"program": "Eco50"}})
            rendered = template.async_render(parse_result=False)
            assert "Eco50 is queued for a start-time safety check" in rendered
            assert "Automatic programme cooldowns" not in rendered
            hass.states.async_remove(orchestration)
            rendered = template.async_render(parse_result=False)
            assert "Scheduling status is unavailable" in rendered
            print(f"{path}: scheduling reasons, native timer, cooldowns, timezone and older-version fallback passed")
            content = next(card["content"] for card in tiles if card.get("title") == "Last measured cycle")
            setup = Template(next(c["content"] for c in tiles if c.get("title") == "Setup checks"), hass)
            timeline = Template(next(c["content"] for c in tiles if c.get("title") == "Dishwasher timeline"), hass)
            assert "Awaiting scan" in setup.async_render(parse_result=False)
            assert "No scheduling events" in timeline.async_render(parse_result=False)
            cost_entity = "sensor.load_optimizer_1_cost_status"
            hass.states.async_set(cost_entity, "ready", {"commissioning": {"power": True, "policy": False}})
            assert "Allow a learned programme" in setup.async_render(parse_result=False)
            hass.states.async_set(orchestration, "idle", {"schedule_events": [
                {"event": "confirmed", "timestamp": "2026-10-25T01:30:00Z", "description": "Running"},
                {"event": "attempted", "timestamp": "2026-10-25T00:30:00Z", "description": "Requested"}]})
            rendered = timeline.async_render(parse_result=False)
            assert rendered.index("Requested") < rendered.index("Running")
            assert "BST" in rendered and "GMT" in rendered
            hass.states.async_remove(cost_entity)
            hass.states.async_remove(orchestration)
            measurement_templates.append(content)
            template = Template(content, hass)
            profile = "sensor.load_optimizer_1_last_profile"
            finish = "sensor.load_optimizer_1_last_finish"
            discarded = "sensor.load_optimizer_1_last_discarded_cycle"
            appliance = "sensor.load_optimizer_1_status"
            assert "No cycle has been accepted" in template.async_render(parse_result=False)
            hass.states.async_set(finish, "2026-12-01T02:57:01+00:00")
            measurement = {"program": "Eco50", "runtime_minutes": 266.2, "energy_kwh": .8778,
                           "energy_source": "power_profile", "energy_sensor_delta_kwh": .901}
            hass.states.async_set(profile, "ready", measurement)
            rendered = template.async_render(parse_result=False)
            assert "Counter verification was not recorded" in rendered and "0.901" not in rendered
            hass.states.async_set(profile, "ready", {**measurement, "energy_sensor_status": "midnight_reset"})
            hass.states.async_set(discarded, "ready", {"finish": "2026-12-01T03:10:00+00:00",
                                                      "exclusion_reason": "power_source_gap_during_cycle"})
            hass.states.async_set(appliance, "ready", {"energy_source_status": "unavailable"})
            rendered = template.async_render(parse_result=False)
            for expected in ("0.8778 kWh from plug power readings", "0.901 kWh across a midnight reset",
                             "currently unavailable", "Newer capture excluded from learning", "Power source gap during cycle"):
                assert expected in rendered, (path, expected, rendered)
            assert "Electricity cost unavailable" in rendered
            started = "2026-11-30T22:30:49+00:00"
            hass.states.async_set(profile, "ready", {**measurement, "start": started, "finish": "2026-12-01T02:57:01.739355+00:00", "electricity_cost_pence": -2})
            row = {"capture_started_at": started, "forecast": {"electricity_cost_pence": 3, "energy_kwh": .9,
                    "start": "2026-11-30T22:30:00Z", "finish": "2026-12-01T03:00:00Z"},
                   "measurement": {"finish": "2026-12-01T02:57:01.739355+00:00"}}
            hass.states.async_set(orchestration, "idle", {"cycle_comparison_history": [row]})
            rendered = template.async_render(parse_result=False)
            assert "difference -3.8 min" in rendered
            assert "difference -5.00p" in rendered and "difference -0.0222 kWh" in rendered
            hass.states.async_set(orchestration, "idle", {"cycle_comparison_history": [
                {**row, "capture_started_at": "2026-11-29T22:30:49+00:00"}]})
            assert "Electricity forecast" not in template.async_render(parse_result=False)
            for entity in (profile, finish, discarded, appliance, orchestration):
                hass.states.async_remove(entity)
            print(f"{path}: measured cycle, legacy counter and newer exclusion cases passed")
        learning = yaml.safe_load((ROOT / "homeassistant/dashboards/full/dishwasher_learning_insights.yaml").read_text())
        learning_cards = learning["views"][0]["sections"][0]["cards"]
        programs = [dict(program=name, runs=3, expected_runtime_minutes=45,
            expected_energy_kwh=.7, average_peak_power_w=2400, confidence=80,
            status="needs_review") for name in ("Quick45", "MixedLoad")]
        for title, entity in (
            ("Learned Programs", "sensor.load_optimizer_1_learned_programs"),
            ("Discovered Programs Needing Review", "sensor.load_optimizer_1_discovered_programs"),
        ):
            candidates = [card.get("card", card) for card in learning_cards]
            card = next(card for card in candidates if card.get("title") == title)
            for records in ([], programs[:1], programs):
                hass.states.async_set(entity, str(len(records)), {"programs": records})
                rendered = Template(card["content"], hass).async_render(parse_result=False)
                rows = [line for line in rendered.splitlines() if line.startswith("|")]
                assert len(rows) == (len(records) + 2 if records or title.startswith("Discovered") else 0), rendered
                if records:
                    table = "\n".join(rows)
                    assert table in rendered, "Blank lines broke the Markdown table: " + rendered
                    assert any("Quick45" in row for row in rows)
            print(f"{title}: empty, one-row and multi-row tables render contiguously")
    assert styles[0] == styles[1], "Public and full dashboards must compare prices identically"
    assert scheduling_templates[0] == scheduling_templates[1], "Scheduling explanations must match across dashboards"
    assert measurement_templates[0] == measurement_templates[1], "Measurement explanations must match across dashboards"


asyncio.run(main())
