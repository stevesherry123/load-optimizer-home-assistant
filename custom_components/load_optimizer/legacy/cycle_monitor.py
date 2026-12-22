"""Bounded, per-appliance observations. Never used as planner inputs."""

from datetime import datetime
from math import isfinite

LIMIT = 20
METRICS = ("runtime_minutes", "energy_kwh", "electricity_cost_pence")
OPTION_KEYS = ("extradry", "halfload", "hygieneplus", "intensivzone", "variospeedplus", "silenceondemand")


def number(value):
    return type(value) in (int, float) and isfinite(value)


def options(values):
    """An unavailable sensor is unknown, never an implicit off."""
    if not isinstance(values, dict):
        return {}
    return {k: values[k] for k in OPTION_KEYS if type(values.get(k)) is bool}


def model_evidence(model):
    """Allow only the model metadata known when generating this quote."""
    result = {}
    for key, allowed in (
        ("prediction_basis", ("recent_five_completed_runs", "lifetime_fallback")),
        ("power_profile_basis", ("minute_energy_v1", "legacy_point_fallback")),
    ):
        if model.get(key) in allowed:
            result[key] = model[key]
    for key, limit in (("minute_profile_sample_count", 5), ("prediction_sample_count", 10**9)):
        value = model.get(key)
        if type(value) is int and 0 <= value <= limit:
            result[key] = value
    return result


def _duration(quote):
    try:
        start, finish = (datetime.fromisoformat(quote[key]) for key in ("start", "finish"))
        if start.utcoffset() is not None and finish.utcoffset() is not None and finish > start:
            return (finish - start).total_seconds() / 60
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


def quoted_consumption(quote):
    """Read saved consumption and electricity cost, including older interval quotes."""
    quote = quote if isinstance(quote, dict) else {}
    tariff = quote.get("tariff_evidence")
    tariff = tariff if isinstance(tariff, dict) else {}
    energy = tariff.get("energy_kwh")
    if not number(energy) or energy < 0:
        energy = quote.get("energy_kwh")
    if not number(energy) or energy < 0:
        energy = None
        rows = tariff.get("periods")
        count = tariff.get("period_count")
        if (isinstance(rows, list) and rows and type(count) is int and len(rows) == count
                and all(isinstance(row, dict) and number(row.get("energy_kwh"))
                        and row["energy_kwh"] >= 0 for row in rows)):
            energy = round(sum(row["energy_kwh"] for row in rows), 6)
    cost = tariff.get("energy_cost_pence")
    if not number(cost):
        cost = quote.get("energy_cost_pence")
    return {"energy_kwh": energy, "electricity_cost_pence": cost if number(cost) else None}


def record(instance, cycle, snapshot, build):
    """The caller supplies a snapshot only after matching a confirmed native start."""
    program = cycle.get("program") or "unknown"
    request = snapshot.get("request") if isinstance(snapshot, dict) else None
    request = request if isinstance(request, dict) else {}
    quote = request.get("recommendation_quote") or {}
    quote = quote if isinstance(quote, dict) else {}
    evidence = cycle.get("option_evidence") or {}
    initial = options(evidence.get("start"))
    excluded = bool(cycle.get("learning_excluded") or cycle.get("exclusion_reason"))
    forecast = None
    if (not excluded and not cycle.get("program_identity_conflict") and program != "unknown" and request.get("program") == program
            and quote.get("program") == program):
        forecast = {
            "start": quote.get("start"), "finish": quote.get("finish"),
            "runtime_minutes": _duration(quote),
            **quoted_consumption(quote),
            **model_evidence(quote),
        }
    row = {
        "start": cycle["start"], "finish": cycle["finish"], "program": program,
        "start_build": snapshot.get("build_version") if request else None,
        "build": build, "mode": request.get("mode") or "unmatched",
        "forecast": forecast, "excluded": excluded,
        "measurement": {key: cycle.get(key) for key in (*METRICS, "energy_source",
                        "energy_sensor_delta_kwh", "energy_sensor_status", "exclusion_reason")},
        "options_at_quote": options(quote.get("observed_options")) if forecast else {},
        "options_at_start": initial,
        "options_changed_or_unavailable": True if evidence.get("changed_or_unavailable") else (False if initial else None),
    }
    history = instance.get("cycle_observations") or []
    if not isinstance(history, list):
        history = []
    if any(isinstance(old, dict) and old.get("start") == row["start"] for old in history):
        return
    instance["cycle_observations"] = [row, *history[:LIMIT - 1]]
    totals = instance.setdefault("forecast_totals", {})
    _add(totals, row)
    if (forecast and forecast.get("power_profile_basis") == "minute_energy_v1"
            and forecast.get("minute_profile_sample_count") == 5
            and number(forecast.get("energy_kwh")) and number(cycle.get("energy_kwh"))):
        instance.setdefault("first_minute_comparisons", {}).setdefault(program, row)


def _add(groups, row):
    """Persist sufficient statistics even when a rare programme leaves the recent list."""
    group = groups.setdefault(row["program"], {
        "captures": 0, "excluded": 0, "unquoted": 0, "incomplete": 0,
        "errors": {key: [0, 0.0, 0.0] for key in METRICS},
    })
    group["captures"] += 1
    forecast, measured = row.get("forecast"), row.get("measurement")
    if row.get("excluded"):
        group["excluded"] += 1
    elif not isinstance(forecast, dict):
        group["unquoted"] += 1
    else:
        incomplete = False
        for key in METRICS:
            actual = measured.get(key) if isinstance(measured, dict) else None
            predicted = forecast.get(key)
            if not number(actual) or not number(predicted):
                incomplete = True
                continue
            delta = actual - predicted
            values = group["errors"][key]
            values[0] += 1
            values[1] += delta
            values[2] += abs(delta)
        group["incomplete"] += int(incomplete)


def summary(groups):
    """Report actual minus forecast without mutating the stored sums."""
    result = {}
    for program, group in groups.items():
        errors = {}
        for key in METRICS:
            count, signed, absolute = group["errors"][key]
            errors[key] = {
                "n": count,
                "bias": round(signed / count, 6) if count else None,
                "mae": round(absolute / count, 6) if count else None,
            }
        result[program] = {key: group[key] for key in ("captures", "excluded", "unquoted", "incomplete")}
        result[program]["errors"] = errors
    return result
