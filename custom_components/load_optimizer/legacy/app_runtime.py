"""Migrated learned-appliance engine for the Load Optimizer integration."""

from __future__ import annotations

import json
import logging
import math
import os
import textwrap
import time
from copy import deepcopy
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config_validation import ConfigurationError, appliance_document
from .prediction import recent_prediction
from .capture_cost import advance_cost, remember_rates
from . import cycle_monitor
from .minute_profile import capture as capture_minute_profile, chart_points, program_options, option_snapshot, validate as valid_minute_profile

try:
    from .costing import _profile_segments, TariffDataUnavailable, non_energy_cost_breakdown, normalize_tariff_periods, operational_overnight_window, overlay_price_window, recommend_cycle, tariff_periods_from_entity
    from .observability import EventEngine, configure_logging as configure_event_logging
except ImportError:  # Running as /app/main.py in the Home Assistant container.
    from costing import TariffDataUnavailable, non_energy_cost_breakdown, normalize_tariff_periods, operational_overnight_window, overlay_price_window, recommend_cycle, tariff_periods_from_entity
    from observability import EventEngine, configure_logging as configure_event_logging

APP_VERSION = "1.12.0rc1"
HEARTBEAT_INTERVAL_SECONDS = 300
FULL_REPUBLISH_INTERVAL_SECONDS = 900
LAST_HEARTBEAT_AT: datetime | None = None
LAST_FULL_REPUBLISH_AT: float | None = None
RUNTIME_STARTED_AT: datetime | None = None
LAST_SCAN_STARTED_AT: datetime | None = None
LAST_SCAN_COMPLETED_AT: datetime | None = None
SCAN_HEALTH_TIMEOUT_SECONDS = 210
MAX_PUBLISHED_COST_BREAKDOWN_ROWS = 24
DATA_PATH = Path("/data/load_optimizer.json")
OPTIONS_PATH = Path("/data/options.json")
STATUS_ENTITY = "sensor.load_optimizer_status"
RESTART_SAFETY_ENTITY = "sensor.load_optimizer_restart_safety"
EMPTY_STATE = {"schema_version": 1, "instances": {}}

SPECIAL_PRICE_WINDOW_ENTITIES = {
    "enabled": "input_boolean.load_optimizer_special_price_window_enabled",
    "start": "input_datetime.load_optimizer_special_price_window_start",
    "end": "input_datetime.load_optimizer_special_price_window_end",
    "price": "input_number.load_optimizer_special_price_window_price",
    "label": "input_text.load_optimizer_special_price_window_label",
}

PROGRAM_CLASSIFICATIONS = {
    "unclassified",
    "preferred",
    "alternative",
    "maintenance",
    "opportunistic",
    "disabled",
}

LOGGER = logging.getLogger("load_optimizer")
EVENTS = EventEngine(LOGGER)
PUBLISHED_ENTITY_CACHE: dict[str, str] = {}


def refresh_publish_cache(now_monotonic: float | None = None) -> bool:
    """Periodically force all entities to be recreated after HA state loss."""
    global LAST_FULL_REPUBLISH_AT

    now_monotonic = time.monotonic() if now_monotonic is None else now_monotonic
    if (
        LAST_FULL_REPUBLISH_AT is not None
        and now_monotonic - LAST_FULL_REPUBLISH_AT < FULL_REPUBLISH_INTERVAL_SECONDS
    ):
        return False
    PUBLISHED_ENTITY_CACHE.clear()
    LAST_FULL_REPUBLISH_AT = now_monotonic
    return True


def runtime_health(now: datetime | None = None) -> tuple[bool, dict]:
    """Report whether the main scan loop is completing within its deadline."""
    now = now or datetime.now(timezone.utc)
    reference = LAST_SCAN_COMPLETED_AT or RUNTIME_STARTED_AT
    age_seconds = (now - reference).total_seconds() if reference else None
    healthy = age_seconds is not None and age_seconds <= SCAN_HEALTH_TIMEOUT_SECONDS
    return healthy, {
        "status": "ok" if healthy else "stalled",
        "version": APP_VERSION,
        "last_scan_started": LAST_SCAN_STARTED_AT.isoformat() if LAST_SCAN_STARTED_AT else None,
        "last_scan_completed": LAST_SCAN_COMPLETED_AT.isoformat() if LAST_SCAN_COMPLETED_AT else None,
        "scan_age_seconds": round(age_seconds, 1) if age_seconds is not None else None,
        "scan_timeout_seconds": SCAN_HEALTH_TIMEOUT_SECONDS,
    }


def configure_logging() -> None:
    global LOGGER, EVENTS
    level_name = os.getenv("LOAD_OPTIMIZER_LOG_LEVEL", "info")
    LOGGER = configure_event_logging(level_name)
    EVENTS = EventEngine(LOGGER, int(os.getenv("LOAD_OPTIMIZER_LOG_HISTORY", "25")))


def load_state(path: Path = DATA_PATH) -> dict:
    if not path.exists():
        return dict(EMPTY_STATE)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        LOGGER.error("Could not read persisted state: %s", error)
        backup_path = path.with_suffix(f"{path.suffix}.bak")
        try:
            if backup_path.exists():
                restored = json.loads(backup_path.read_text(encoding="utf-8"))
                quarantine_corrupt_state(path)
                LOGGER.warning("Restored persisted state from backup %s", backup_path)
                return restored
        except (OSError, json.JSONDecodeError) as backup_error:
            LOGGER.error("Could not restore persisted state backup: %s", backup_error)
        quarantine_corrupt_state(path)
        return dict(EMPTY_STATE)


def quarantine_corrupt_state(path: Path) -> None:
    if not path.exists():
        return
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    quarantine_path = path.with_suffix(f"{path.suffix}.corrupt-{timestamp}")
    try:
        path.replace(quarantine_path)
        LOGGER.warning("Moved unreadable persisted state to %s", quarantine_path)
    except OSError as error:
        LOGGER.error("Could not quarantine unreadable persisted state: %s", error)


def save_state(data: dict, path: Path = DATA_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = path.with_suffix(f"{path.suffix}.bak")
    if path.exists():
        try:
            backup_path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError as error:
            LOGGER.warning("Could not refresh persisted state backup: %s", error)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def state_signature(data: dict) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def save_state_if_changed(data: dict, previous_signature: str | None, path: Path = DATA_PATH) -> str:
    signature = state_signature(data)
    if signature != previous_signature:
        save_state(data, path)
    return signature


def load_options(path: Path = OPTIONS_PATH) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        LOGGER.error("Could not read app options from %s: %s", path, error)
        return {}


def api_request(token: str, path: str, payload: dict | None = None) -> dict | None:
    """Fail closed unless the integration has installed its in-process adapter."""
    raise RuntimeError("Load Optimizer requires the Home Assistant integration adapter")


def render_template(token: str, template: str) -> object | None:
    response = api_request(token, "/template", {"template": template})
    if isinstance(response, str):
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            return response
    return response


def publish_entity(token: str, entity_id: str, state: object, attributes: dict) -> None:
    payload = {"state": str(state), "attributes": attributes}
    signature = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    if PUBLISHED_ENTITY_CACHE.get(entity_id) == signature:
        return
    response = api_request(token, f"/states/{entity_id}", payload)
    if response is not None:
        PUBLISHED_ENTITY_CACHE[entity_id] = signature


def source_state(token: str, entity_id: str) -> dict | None:
    if not entity_id:
        return None
    return api_request(token, f"/states/{entity_id}")


def configured_timezone(name: object, default: str = "UTC") -> timezone | ZoneInfo:
    timezone_name = str(name or default).strip() or default
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        LOGGER.warning("Unknown timezone %s; falling back to %s", timezone_name, default)
        return ZoneInfo(default)


def datetime_from_entity_state(
    entity_state: dict | None,
    *,
    naive_timezone: str | timezone | ZoneInfo = timezone.utc,
) -> datetime | None:
    if not entity_state:
        return None
    value = str(entity_state.get("state") or "").strip()
    if value in {"", "unknown", "unavailable", "none", "None"}:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(
            tzinfo=configured_timezone(naive_timezone) if isinstance(naive_timezone, str) else naive_timezone
        )
    return parsed.astimezone(timezone.utc)


def schedule_constraints(config: dict, now: datetime, state_reader) -> dict:
    """Resolve live constraints identically for planning and command checks.

    A deadline predating a request is stale. Once applicable to that request,
    it remains binding even after time advances or its helper is cleared.
    """
    reference = datetime_from_entity_state({"state": config.get("schedule_request_created_at")}) or now
    result = {"earliest_start_utc": None, "latest_finish_utc": None, "unreadable": []}
    for setting, argument in (("schedule_earliest_start_entity", "earliest_start_utc"),
                              ("schedule_latest_finish_entity", "latest_finish_utc")):
        entity = config.get(setting)
        if not entity:
            continue
        value = datetime_from_entity_state(state_reader(entity),
                                           naive_timezone=config.get("tariff_timezone", "Europe/London"))
        if value is None:
            result["unreadable"].append(entity)
        elif value > (reference if argument == "latest_finish_utc" else now):
            result[argument] = value
    pinned = datetime_from_entity_state({"state": config.get("schedule_request_latest_finish")})
    if pinned:
        result["latest_finish_utc"] = min(pinned, result["latest_finish_utc"] or pinned)
    return result


def datetime_from_value(
    value: object,
    *,
    naive_timezone: str | timezone | ZoneInfo = timezone.utc,
) -> datetime | None:
    if isinstance(value, dict):
        value = value.get("dateTime") or value.get("date")
    if value is None:
        return None
    value = str(value).strip()
    if value in {"", "unknown", "unavailable", "none", "None"}:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(
            tzinfo=configured_timezone(naive_timezone) if isinstance(naive_timezone, str) else naive_timezone
        )
    return parsed.astimezone(timezone.utc)


def current_tariff_period(periods: list[dict], reference_utc: datetime) -> dict | None:
    now_utc = reference_utc.astimezone(timezone.utc)
    for period in periods:
        start = period.get("start")
        end = period.get("end")
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            continue
        if start.astimezone(timezone.utc) <= now_utc < end.astimezone(timezone.utc):
            return period
    return None


def special_price_window(
    token: str, *, timezone_name: str, reference_utc: datetime,
    state_reader: Callable[[str], dict | None] | None = None, publish: bool = True,
) -> dict:
    """Read and validate the manual special-price helpers from Home Assistant."""
    states = {
        key: state_reader(entity_id) if state_reader else source_state(token, entity_id)
        for key, entity_id in SPECIAL_PRICE_WINDOW_ENTITIES.items()
    }
    enabled = bool(states["enabled"] and states["enabled"].get("state") == "on")
    start = datetime_from_entity_state(states["start"], naive_timezone=timezone_name)
    end = datetime_from_entity_state(states["end"], naive_timezone=timezone_name)
    price = numeric_state(states["price"])
    price = 0.0 if price is None else price
    raw_label = str((states["label"] or {}).get("state") or "").strip()
    label = raw_label if raw_label not in {"unknown", "unavailable", "none"} else "Octopus free electricity"
    now = reference_utc.astimezone(timezone.utc)

    if not enabled:
        status = "disabled"
        reason = "Manual special-price window is switched off."
    elif start is None or end is None:
        status = "invalid"
        reason = "Set both a start and end time."
    elif end <= start:
        status = "invalid"
        reason = "The end time must be after the start time."
    elif end <= now:
        status = "expired"
        reason = "The configured window has ended and is not being applied."
    elif start <= now < end:
        status = "active"
        reason = "The manual price is currently overriding the tariff feed."
    else:
        status = "scheduled"
        reason = "The manual price will override the tariff feed during this window."

    public = {
        "status": status,
        "enabled": enabled,
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "price_p_per_kwh": round(price, 4),
        "label": label,
        "source": "manual_special_price_window",
        "reason": reason,
        "applied": status in {"scheduled", "active"},
        "helper_entities": SPECIAL_PRICE_WINDOW_ENTITIES,
    }
    if publish:
        publish_entity(token, "sensor.load_optimizer_special_price_window", status, {
            "friendly_name": "Load Optimizer Special Price Window",
            "icon": "mdi:cash-clock",
            **public,
        })
    return {**public, "start_datetime": start, "end_datetime": end}


WINDOW_EVENT_KEYS = (
    "events",
    "available_events",
    "joined_events",
    "saving_sessions",
    "power_down_sessions",
    "power_up_sessions",
    "windows",
)


def _state_window_from_values(
    *,
    start_value: object,
    end_value: object,
    range_start: datetime,
    range_end: datetime,
    summary: object = None,
    naive_timezone: str | timezone | ZoneInfo = timezone.utc,
) -> dict | None:
    window_start = datetime_from_value(start_value, naive_timezone=naive_timezone)
    window_end = datetime_from_value(end_value, naive_timezone=naive_timezone)
    if not window_start or not window_end or window_end <= window_start:
        return None
    if window_end <= range_start or window_start >= range_end:
        return None
    return {
        "start": max(window_start, range_start),
        "end": min(window_end, range_end),
        "summary": str(summary or "").strip() or None,
    }


def _state_windows_from_event_lists(attributes: dict, *, start: datetime, end: datetime,
                                   naive_timezone: str | timezone | ZoneInfo = timezone.utc) -> tuple[list[dict], dict]:
    """Extract no-run or green windows from common event-list attributes."""
    windows = []
    list_counts = {}
    invalid_events = 0
    for key in WINDOW_EVENT_KEYS:
        items = attributes.get(key)
        if not isinstance(items, list):
            if key in attributes:
                invalid_events += 1
            continue
        list_counts[key] = len(items)
        for item in items:
            if not isinstance(item, dict):
                invalid_events += 1
                continue
            item_start = datetime_from_value(item.get("start") or item.get("start_time") or item.get("from"), naive_timezone=naive_timezone)
            item_end = datetime_from_value(item.get("end") or item.get("end_time") or item.get("to"), naive_timezone=naive_timezone)
            if not item_start or not item_end or item_end <= item_start:
                invalid_events += 1
                continue
            window = _state_window_from_values(
                start_value=item.get("start") or item.get("start_time") or item.get("from"),
                end_value=item.get("end") or item.get("end_time") or item.get("to"),
                range_start=start,
                range_end=end,
                summary=item.get("summary") or item.get("message") or item.get("name") or item.get("id"),
                naive_timezone=naive_timezone,
            )
            if window:
                metadata = {
                    extra_key: item.get(extra_key)
                    for extra_key in (
                        "id",
                        "duration_in_minutes",
                        "rewarded_octopoints",
                        "octopoints_per_kwh",
                        "greenness_index",
                        "greenness_score",
                    )
                    if item.get(extra_key) is not None
                }
                if metadata:
                    window["metadata"] = metadata
                windows.append(window)
    return windows, {"event_list_counts": list_counts, "invalid_events": invalid_events}


def _deduplicate_windows(windows: list[dict]) -> list[dict]:
    deduplicated = {}
    for window in windows:
        key = (
            window["start"].isoformat(),
            window["end"].isoformat(),
            window.get("summary"),
        )
        deduplicated[key] = window
    return sorted(deduplicated.values(), key=lambda item: item["start"])


def green_windows_from_entity(
    token: str,
    entity_id: str,
    *,
    start: datetime,
    end: datetime,
    strict: bool = False,
    state_reader: Callable[[str], dict | None] | None = None,
    calendar_reader: Callable[[str], list | None] | None = None,
    naive_timezone: str | timezone | ZoneInfo = timezone.utc,
) -> tuple[list[dict], dict | None]:
    """Read provider-neutral green windows from a calendar or state entity."""
    if not entity_id:
        return [], None
    entity_ids = entity_list(entity_id)
    if len(entity_ids) > 1:
        all_windows = []
        diagnostics = []
        for item_id in entity_ids:
            windows, diagnostic = green_windows_from_entity(
                token, item_id, start=start, end=end, strict=strict,
                state_reader=state_reader, calendar_reader=calendar_reader,
                naive_timezone=naive_timezone,
            )
            all_windows.extend(windows)
            if diagnostic:
                diagnostics.append(diagnostic)
        windows = _deduplicate_windows(all_windows)
        return windows, {
            "entity_id": entity_id,
            "readable": all(diagnostic.get("readable") for diagnostic in diagnostics) if diagnostics else False,
            "source": "multiple_entities",
            "entities": diagnostics,
            "windows": len(windows),
        }
    entity = state_reader(entity_id) if state_reader else source_state(token, entity_id)
    diagnostic = {
        "entity_id": entity_id,
        "readable": entity is not None,
        "source": "state",
        "windows": 0,
    }
    if entity is None:
        diagnostic["reason"] = "entity_unavailable"
        return [], diagnostic
    if strict and str(entity.get("state") or "").strip().casefold() in {"", "none", "unknown", "unavailable"}:
        diagnostic.update(readable=False, reason="entity_unavailable")
        return [], diagnostic

    windows = []
    if str(entity_id).startswith("calendar."):
        query = urlencode({
            "start": start.astimezone(timezone.utc).isoformat(),
            "end": end.astimezone(timezone.utc).isoformat(),
        })
        events = (calendar_reader(entity_id) if calendar_reader else
                  api_request(token, f"/calendars/{quote(entity_id, safe='.')}?{query}"))
        if isinstance(events, list):
            diagnostic["source"] = "calendar_events"
            diagnostic["events"] = len(events)
            for event in events:
                if not isinstance(event, dict):
                    diagnostic.update(readable=not strict, reason="invalid_calendar_event")
                    continue
                event_start = datetime_from_value(event.get("start"), naive_timezone=naive_timezone)
                event_end = datetime_from_value(event.get("end"), naive_timezone=naive_timezone)
                if not event_start or not event_end or event_end <= event_start:
                    diagnostic.update(readable=not strict, reason="invalid_calendar_event")
                    continue
                if event_start and event_end and event_end > start and event_start < end:
                    windows.append({
                        "start": max(event_start, start),
                        "end": min(event_end, end),
                        "summary": event.get("summary") or event.get("message"),
                    })
        else:
            diagnostic["calendar_events_readable"] = False
            if strict:
                diagnostic.update(readable=False, reason="calendar_events_unavailable")

    attributes = entity.get("attributes", {})
    if not isinstance(attributes, dict):
        diagnostic.update(readable=False, reason="invalid_window_attributes")
        return [], diagnostic
    state_start = datetime_from_value(attributes.get("start_time") or attributes.get("start") or attributes.get("from"), naive_timezone=naive_timezone)
    state_end = datetime_from_value(attributes.get("end_time") or attributes.get("end") or attributes.get("to"), naive_timezone=naive_timezone)
    if state_start and state_end and state_end > start and state_start < end:
        windows.append({
            "start": max(state_start, start),
            "end": min(state_end, end),
            "summary": attributes.get("friendly_name") or entity_id,
        })

    event_windows, event_diagnostic = _state_windows_from_event_lists(attributes, start=start, end=end, naive_timezone=naive_timezone)
    windows.extend(event_windows)
    diagnostic.update(event_diagnostic)
    if strict:
        has_state_window = any(attributes.get(key) not in (None, "") for key in ("start_time", "start", "from", "end_time", "end", "to"))
        valid_state_window = bool(state_start and state_end and state_end > state_start)
        if event_diagnostic["invalid_events"] or has_state_window and not valid_state_window:
            diagnostic.update(readable=False, reason="invalid_window_events")
        elif not str(entity_id).startswith("calendar.") and not (
            event_diagnostic["event_list_counts"] or valid_state_window
        ):
            diagnostic.update(readable=False, reason="window_events_missing")

    windows = _deduplicate_windows(windows)
    diagnostic["windows"] = len(windows)
    diagnostic["window_source_state"] = entity.get("state")
    return windows, diagnostic


def blocked_windows_from_entity(
    token: str,
    entity_id: str,
    *,
    start: datetime,
    end: datetime,
    state_reader: Callable[[str], dict | None] | None = None,
    calendar_reader: Callable[[str], list | None] | None = None,
    naive_timezone: str | timezone | ZoneInfo = timezone.utc,
) -> tuple[list[dict], dict | None]:
    """Read provider-neutral no-run windows from a calendar or state entity."""
    return green_windows_from_entity(
        token, entity_id, start=start, end=end, strict=True,
        state_reader=state_reader, calendar_reader=calendar_reader,
        naive_timezone=naive_timezone,
    )


def _free_event_time(value: object) -> datetime | None:
    raw = value.get("dateTime") if isinstance(value, dict) else value
    if not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.utcoffset() is not None else None


def free_windows_from_entity(token: str, entity_ids: str, *, start: datetime, end: datetime,
                             state_reader=None, calendar_reader=None) -> tuple[list[dict], dict]:
    """Only a successful calendar event query can grant free electricity."""
    windows, errors = [], []
    for entity_id in entity_list(entity_ids):
        entity = state_reader(entity_id) if state_reader else source_state(token, entity_id)
        if (not entity_id.startswith("calendar.") or not entity
                or str(entity.get("state", "")).lower() in {"unknown", "unavailable", "none", ""}):
            errors.append("source_unavailable")
            continue
        events = (calendar_reader(entity_id) if calendar_reader else api_request(
            token, f"/calendars/{quote(entity_id, safe='.')}?" + urlencode({"start": start.isoformat(), "end": end.isoformat()})))
        if not isinstance(events, list):
            errors.append("calendar_events_unavailable")
            continue
        for event in events:
            if not isinstance(event, dict):
                errors.append("invalid_calendar_event")
                continue
            if event.get("status") == "cancelled":
                continue
            a = _free_event_time(event.get("start"))
            b = _free_event_time(event.get("end"))
            if a is None or b is None or b <= a:
                errors.append("invalid_calendar_event")
                continue
            if a < end and b > start:
                windows.append({"start": max(a, start), "end": min(b, end), "summary": "Free electricity", "entity_id": entity_id})
    return ([] if errors else _deduplicate_windows(windows)), {
        "readable": not errors, "source": "free_electricity_calendar", "errors": sorted(set(errors)),
        "windows": 0 if errors else len(windows),
    }


def overlay_free_windows(periods: list[dict], windows: list[dict]) -> list[dict]:
    """Split only existing priced periods; free events cannot fill tariff gaps."""
    result = [dict(period) for period in periods]
    for window in windows:
        updated = []
        for period in result:
            a, b = max(period["start"], window["start"]), min(period["end"], window["end"])
            if b <= a:
                updated.append(period)
                continue
            if period["start"] < a:
                updated.append({**period, "end": a})
            updated.append({**period, "start": a, "end": b, "price_p_per_kwh": 0.0,
                            "contracted_price_p_per_kwh": period.get("contracted_price_p_per_kwh", period["price_p_per_kwh"]),
                            "source": "free_electricity_calendar", "is_free_electricity_window": True})
            if b < period["end"]:
                updated.append({**period, "start": b})
        result = updated
    return sorted(result, key=lambda item: item["start"])


def price_chart_bounds(now: datetime, timezone_name: str) -> tuple[datetime, datetime]:
    """Two tariff-local calendar days, including 23/25-hour DST days."""
    start = now.astimezone(ZoneInfo(timezone_name)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc), (start + timedelta(days=2)).astimezone(timezone.utc)


def price_chart_data(periods: list[dict], *, now: datetime, timezone_name: str) -> dict:
    """Publish bounded plotting data without losing free-window boundaries."""
    start, end = price_chart_bounds(now, timezone_name)
    rows = set()
    for period in periods:
        a, b = max(start, period["start"]), min(end, period["end"])
        if b <= a:
            continue
        price = float(period["price_p_per_kwh"])
        if not math.isfinite(price):
            return {"chart_price_periods": [], "chart_price_status": "invalid_price"}
        rows.add((round(a.timestamp() * 1000), round(b.timestamp() * 1000), price))
        if len(rows) > 256:
            return {"chart_price_periods": [], "chart_price_status": "too_many_periods"}
    data = sorted(rows)
    if len(json.dumps(data, separators=(",", ":"))) > 12000:
        return {"chart_price_periods": [], "chart_price_status": "too_many_periods"}
    return {"chart_price_periods": data, "chart_price_status": "ready" if data else "no_prices"}


def tariff_state_from_entity(token: str, entity_id: str) -> dict | None:
    state = source_state(token, entity_id)
    if state is None:
        return None
    attributes = state.setdefault("attributes", {})
    if any(
        isinstance(attributes.get(key), Sequence)
        and not isinstance(attributes.get(key), (str, bytes, bytearray))
        and attributes.get(key)
        for key in ("rates", "prices", "forecast", "all_rates")
    ):
        return state
    for attribute in ("rates", "prices", "forecast", "all_rates"):
        template = "{{ state_attr('" + entity_id.replace("'", "\\'") + "', '" + attribute + "') | to_json }}"
        value = render_template(token, template)
        if (
            isinstance(value, Sequence)
            and not isinstance(value, (str, bytes, bytearray))
            and value
        ):
            attributes[attribute] = value
            attributes["tariff_rates_source"] = f"template_state_attr:{attribute}"
            break
    return state


def tariff_entity_diagnostic(state: dict | None) -> dict:
    if state is None:
        return {"readable": False}
    attributes = state.get("attributes", {})
    diagnostic = {
        "entity_id": state.get("entity_id"),
        "state": state.get("state"),
        "readable": True,
        "attribute_keys": sorted(attributes.keys()),
    }
    for key in ("rates", "prices", "forecast", "all_rates", "last_event_attributes"):
        value = attributes.get(key)
        if isinstance(value, list):
            diagnostic[f"{key}_type"] = "list"
            diagnostic[f"{key}_count"] = len(value)
        elif isinstance(value, dict):
            diagnostic[f"{key}_type"] = "dict"
            diagnostic[f"{key}_keys"] = sorted(value.keys())
        elif value is not None:
            diagnostic[f"{key}_type"] = type(value).__name__
    return diagnostic


def numeric_state(entity: dict | None) -> float | None:
    try:
        value = entity["state"] if entity else None
        if isinstance(value, bool):
            return None
        number = float(value)
        return number if math.isfinite(number) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def operation_state_indicates_cycle_complete(entity: dict | None) -> bool:
    """Return True only for an explicit appliance terminal state.

    Bosch reports a completed dishwasher as ``...OperationState.Ready``. That
    positive signal is more timely than waiting for a low-power debounce, while
    power remains the fallback for appliances without an operation state.
    """
    state = str((entity or {}).get("state") or "").strip().casefold()
    return state in {
        "ready",
        "finished",
        "complete",
        "completed",
        "bsh.common.enumtype.operationstate.ready",
        "bsh.common.enumtype.operationstate.finished",
    }


def normalise_program(value: object) -> str:
    if value in (None, "", "unknown", "unavailable"):
        return "unknown"
    program = str(value)
    for prefix in (
        "Dishcare.Dishwasher.Program.",
        "BSH.Common.EnumType.Program.",
    ):
        if program.startswith(prefix):
            return program.removeprefix(prefix)
    return program


def profile_sample(start: datetime, now: datetime, power: float | None, energy: float | None) -> dict:
    return {
        "offset_seconds": max(0, round((now - start).total_seconds())),
        "power_w": round(power, 3) if power is not None else None,
        "energy_kwh": round(energy, 6) if energy is not None else None,
    }


def cycle_counter_delta(
    start: datetime,
    finish: datetime,
    start_energy: float | None,
    finish_energy: float | None,
    profile: list[dict],
    zone: timezone | ZoneInfo,
) -> tuple[float | None, str]:
    """Sum counter increments, accepting only an observed zero near local midnight."""
    points = [(start, start_energy)]
    duration = (finish - start).total_seconds()
    for sample in profile:
        if "energy_kwh" in sample and 0 < sample["offset_seconds"] < duration:
            points.append((start + timedelta(seconds=sample["offset_seconds"]), sample["energy_kwh"]))
    points.append((finish, finish_energy))
    if any(numeric_state({"state": value}) is None or float(value) < 0 for _, value in points):
        return None, "missing_or_invalid_reading"

    total = 0.0
    reset_dates = set()
    # Capture polls roughly once a minute. A wider gap cannot locate the reset
    # closely enough to use the preceding reading as the old day's total.
    tolerance = timedelta(minutes=5)
    for (previous_time, previous), (current_time, current) in zip(points, points[1:]):
        previous, current = float(previous), float(current)
        if current >= previous:
            total += current - previous
            continue
        local = current_time.astimezone(zone)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        if (current != 0 or local.date() in reset_dates
                or not midnight <= current_time <= midnight + tolerance
                or not timedelta(0) <= current_time - previous_time <= tolerance):
            return None, "unverified_reset"
        reset_dates.add(local.date())
    return round(total, 4), "midnight_reset" if reset_dates else "monotonic"


def normalise_profile(profile: list[dict], bins: int = 20) -> list[float]:
    points = sorted(
        (float(sample["offset_seconds"]), float(sample["power_w"]))
        for sample in profile
        if sample.get("power_w") is not None
    )
    if not points:
        return []
    if len(points) == 1:
        return [round(points[0][1], 3)] * bins

    duration = max(points[-1][0], 1.0)
    result = []
    right = 1
    for index in range(bins):
        target = duration * index / (bins - 1)
        while right < len(points) - 1 and points[right][0] < target:
            right += 1
        left_time, left_power = points[right - 1]
        right_time, right_power = points[right]
        if right_time == left_time:
            value = right_power
        else:
            ratio = (target - left_time) / (right_time - left_time)
            value = left_power + ratio * (right_power - left_power)
        result.append(round(value, 3))
    return result


def profile_energy_kwh(profile: list[dict]) -> float | None:
    points = sorted(
        (float(sample["offset_seconds"]), float(sample["power_w"]))
        for sample in profile
        if sample.get("offset_seconds") is not None and sample.get("power_w") is not None
    )
    if len(points) < 2:
        return None
    energy = 0.0
    for (start_seconds, start_power), (end_seconds, end_power) in zip(points, points[1:]):
        duration_seconds = end_seconds - start_seconds
        if duration_seconds <= 0:
            continue
        energy += ((start_power + end_power) / 2) * duration_seconds / 3_600_000
    return round(energy, 4)


def update_running_stat(model: dict, name: str, value: float | None) -> None:
    if value is None:
        return
    stat = model.setdefault("statistics", {}).setdefault(name, {"count": 0, "mean": 0.0, "m2": 0.0})
    stat["count"] += 1
    delta = float(value) - stat["mean"]
    stat["mean"] += delta / stat["count"]
    stat["m2"] += delta * (float(value) - stat["mean"])


def stat_summary(model: dict, name: str, digits: int) -> tuple[float | None, float | None]:
    stat = model.get("statistics", {}).get(name)
    if not stat or not stat["count"]:
        return None, None
    variance = stat["m2"] / (stat["count"] - 1) if stat["count"] > 1 else 0.0
    return round(stat["mean"], digits), round(math.sqrt(max(0.0, variance)), digits)


def cycle_quality_issue(config: dict, cycle: dict) -> str | None:
    if cycle.get("program_identity_conflict"):
        return "program_identity_changed_during_cycle"
    if config.get("program_sensor") and normalise_program(cycle.get("program")) == "unknown":
        return "program_identity_unavailable"
    if cycle.get("power_source_gap"):
        return "power_source_gap_during_cycle"
    min_runtime = float(config.get("learning_min_runtime_minutes", 5))
    min_samples = int(config.get("learning_min_samples", 3))
    min_energy = float(config.get("learning_min_energy_kwh", 0.001))
    runtime = cycle.get("runtime_minutes")
    samples = cycle.get("sample_count")
    energy = cycle.get("energy_kwh")
    if runtime is not None and float(runtime) < min_runtime:
        return f"runtime_below_{min_runtime:g}_minutes"
    if samples is not None and int(samples) < min_samples:
        return f"samples_below_{min_samples}"
    if energy is not None and float(energy) < min_energy:
        return f"energy_below_{min_energy:g}_kwh"
    return None


def rebuild_model_from_recent_cycles(model: dict, valid_cycles: list[dict]) -> None:
    existing_profile = model.get("representative_profile_w", [])
    valid_profiles = [
        cycle["normalised_power_profile_w"]
        for cycle in valid_cycles
        if isinstance(cycle.get("normalised_power_profile_w"), list)
        and len(cycle.get("normalised_power_profile_w", [])) >= 2
    ]
    model.clear()
    model["runs"] = 0
    model["recent_cycles"] = []
    if existing_profile:
        model["representative_profile_cleared_reason"] = "quality_repair_removed_suspicious_cycles"
    for cycle in valid_cycles:
        model["runs"] += 1
        finish = cycle.get("finish")
        if finish and not model.get("first_seen"):
            model["first_seen"] = finish
        if finish:
            model["last_seen"] = finish
            model["last_updated"] = finish
        update_running_stat(model, "runtime_minutes", cycle.get("runtime_minutes"))
        update_running_stat(model, "energy_kwh", cycle.get("energy_kwh"))
        update_running_stat(model, "peak_power_w", cycle.get("peak_power_w"))
        model.setdefault("recent_cycles", []).append(cycle)
    del model["recent_cycles"][:-10]
    if valid_profiles:
        profile_count = len(valid_profiles)
        model["representative_profile_w"] = [
            round(sum(profile[index] for profile in valid_profiles) / profile_count, 3)
            for index in range(len(valid_profiles[0]))
        ]
        model["profile_count"] = profile_count
    else:
        model["representative_profile_w"] = existing_profile
        model["profile_count"] = 1 if len(existing_profile) >= 2 else 0


def repair_missing_profile_from_last_cycle(instance: dict) -> None:
    last = instance.get("last_cycle", {})
    program = normalise_program(last.get("program"))
    if program == "unknown":
        return
    model = instance.get("program_models", {}).get(program)
    if not model or len(model.get("representative_profile_w", [])) >= 2:
        return
    profile = normalise_profile(last.get("power_profile", []))
    if len(profile) < 2:
        return
    model["representative_profile_w"] = profile
    model["profile_count"] = max(1, int(model.get("profile_count", 0)))
    model["representative_profile_repaired_from"] = "last_cycle_power_profile"


def repair_learning_quality(database: dict, configs: list[dict]) -> None:
    config_by_id = {str(config["instance_id"]): config for config in configs}
    for instance_id, instance in database.get("instances", {}).items():
        config = config_by_id.get(str(instance_id))
        if not config:
            continue
        excluded = None
        repaired = False
        for program, model in list(instance.get("program_models", {}).items()):
            recent_cycles = model.get("recent_cycles", [])
            if not recent_cycles:
                continue
            valid_cycles = []
            removed_cycles = []
            for cycle in recent_cycles:
                reason = cycle_quality_issue(config, dict(cycle, program=program))
                if reason:
                    removed = dict(cycle)
                    removed.update({
                        "program": program,
                        "learning_excluded": True,
                        "exclusion_reason": reason,
                    })
                    removed_cycles.append(removed)
                else:
                    valid_cycles.append(cycle)
            if not removed_cycles:
                continue
            repaired = True
            excluded = instance.setdefault("quality_excluded_cycles", [])
            excluded.extend(removed_cycles)
            instance["last_discarded_cycle"] = removed_cycles[-1]
            if valid_cycles:
                rebuild_model_from_recent_cycles(model, valid_cycles)
            else:
                instance["program_models"].pop(program, None)
        if repaired:
            del instance["quality_excluded_cycles"][:-20]
            instance["runs"] = sum(
                int(model.get("runs", 0))
                for model in instance.get("program_models", {}).values()
            )
        repair_missing_profile_from_last_cycle(instance)


def program_summary(program: str, model: dict) -> dict:
    retained_cycles = model.get("recent_cycles")
    if not isinstance(retained_cycles, list):
        retained_cycles = []
    runtime, runtime_stddev = stat_summary(model, "runtime_minutes", 1)
    energy, energy_stddev = stat_summary(model, "energy_kwh", 4)
    peak, _ = stat_summary(model, "peak_power_w", 1)
    variations = []
    if runtime and runtime_stddev is not None:
        variations.append(runtime_stddev / runtime)
    if energy and energy_stddev is not None:
        variations.append(energy_stddev / energy)
    consistency = max(0.0, 1.0 - min(max(variations, default=0.0), 1.0))
    confidence = round(100 * min(model.get("runs", 0) / 5, 1.0) * consistency)
    summary = {
        "program": program,
        "runs": model.get("runs", 0),
        "first_seen": model.get("first_seen"),
        "last_seen": model.get("last_seen") or model.get("last_updated"),
        "profile_count": model.get("profile_count", 0),
        "expected_runtime_minutes": runtime,
        "runtime_stddev_minutes": runtime_stddev,
        "expected_energy_kwh": energy,
        "energy_stddev_kwh": energy_stddev,
        "average_peak_power_w": peak,
        "confidence": confidence,
        "representative_profile_w": model.get("representative_profile_w", []),
        "recent_cycles": model.get("recent_cycles", []),
    }
    summary.update({
        "lifetime_runtime_minutes": runtime,
        "lifetime_energy_kwh": energy,
        "prediction_basis": "lifetime_fallback",
        "prediction_sample_count": model.get("runs", 0),
        "power_profile_basis": "legacy_point_fallback",
        "minute_profile_sample_count": sum(valid_minute_profile(c.get("minute_energy_profile"))
            for c in retained_cycles[-5:] if isinstance(c, dict)),
        "minute_profile_fallback_reason": "insufficient_recent_cycles",
    })
    # All consumers (costs, finish times and profile charts) use the same
    # prediction. This never modifies the persisted lifetime model.
    summary.update(recent_prediction(model) or {})
    count = summary["minute_profile_sample_count"]
    summary["power_profile_summary"] = (
        "Using minute energy from five compatible completed captures."
        if summary["power_profile_basis"] == "minute_energy_v1" else
        "Minute profiles have different programme-option metadata; the existing profile remains active."
        if summary["minute_profile_fallback_reason"] == "programme_option_metadata_differs" else
        f"Collecting minute profiles: {count} of 5 complete captures; the existing profile remains active."
    )
    return summary



def planning_window_end(config: dict, instance: dict, now: datetime) -> datetime:
    """Cover every candidate's finish without extending its allowed start range."""
    reference = now.astimezone(timezone.utc)
    horizons = [float(config.get("cost_search_hours", 24)),
                float(config.get("cost_forecast_hours", 12))]
    if any(not math.isfinite(hours) or not 0 <= hours <= 72 for hours in horizons):
        raise ValueError("Planning horizon must be between 0 and 72 hours")
    runtimes = [program_summary(program, model)["expected_runtime_minutes"] or 0
                for program, model in instance.get("program_models", {}).items()]
    # A finishing capture can teach a longer model after calendars are fetched.
    if started := datetime_from_value(instance.get("cycle_start")):
        elapsed = max(0, (reference - started).total_seconds() / 60)
        runtimes.append(math.ceil(elapsed * 10) / 10)
    if any(not math.isfinite(runtime) or runtime < 0 for runtime in runtimes):
        raise ValueError("Learned cycle duration must be finite and non-negative")
    try:
        return reference + timedelta(hours=max(horizons), minutes=max(runtimes, default=0))
    except OverflowError as error:
        raise ValueError("Learned cycle duration exceeds the planning date range") from error


def overnight_planning_coverage(config: dict, summaries: list[dict], policies: list[dict],
                                periods: list[dict], now: datetime,
                                earliest: datetime | None = None,
                                latest: datetime | None = None) -> dict:
    """Require the whole operational night, including possible cycle tails."""
    window_start, window_end = operational_overnight_window(
        now, config.get("schedule_overnight_start", "21:00"),
        config.get("schedule_overnight_end", "07:00"),
        config.get("tariff_timezone", "Europe/London"),
    )
    if config.get("schedule_request_window_start") and config.get("schedule_request_window_end"):
        window_start = datetime_from_value(config["schedule_request_window_start"])
        window_end = datetime_from_value(config["schedule_request_window_end"])
    allowed = {p["program"] for p in policies if p.get("enabled") and p.get("allow_normal_recommendation")}
    runtimes = [float(m["expected_runtime_minutes"]) for m in summaries
                if m.get("program") in allowed and m.get("expected_runtime_minutes") is not None]
    start = max(now, window_start, earliest or now)
    end = window_end + timedelta(minutes=max(runtimes, default=0))
    if latest:
        end = min(end, latest)
    search_hours = config["cost_search_hours"]
    search_end = now + timedelta(hours=search_hours)
    required_search_end = min(window_end, latest or window_end)
    search_complete = search_end >= required_search_end
    result = {"complete": False, "window_start": window_start.isoformat(),
              "window_end": window_end.isoformat(), "required_start": start.isoformat(),
              "required_end": end.isoformat(), "search_complete": search_complete,
              "reason": "overnight_tariff_coverage_incomplete"}
    if not search_complete:
        result.update(reason="overnight_search_horizon_incomplete", search_hours=search_hours,
                      search_ready_at=(required_search_end - timedelta(hours=search_hours)).isoformat(),
                      search_shortfall_minutes=math.ceil((required_search_end - search_end).total_seconds() / 60))
        return result
    if start >= min(window_end, latest or window_end) or not runtimes:
        return result
    relevant = sorted({(p["start"], p["end"], p["price_p_per_kwh"])
                       for p in periods if p["end"] > start and p["start"] < end})
    cursor = start
    previous_end = None
    for first, last, price in relevant:
        if not math.isfinite(price) or last <= first:
            result.update(coverage_issue="invalid_interval", covered_until=min(cursor, end).isoformat())
            return result
        if first > cursor:
            result.update(coverage_issue="gap", covered_until=cursor.isoformat(),
                          next_priced_start=first.isoformat())
            return result
        if previous_end is not None and first < previous_end:
            result.update(coverage_issue="overlap", covered_until=min(cursor, end).isoformat())
            return result
        cursor = max(cursor, last)
        previous_end = last
    result["covered_until"] = min(cursor, end).isoformat()
    result["complete"] = cursor >= end
    if not result["complete"]:
        result["coverage_issue"] = "rates_end_before_required_finish"
    result["reason"] = "overnight_tariff_coverage_complete" if result["complete"] else result["reason"]
    return result


def bounded_cost_breakdown(rows: object) -> tuple[list[dict], int, bool]:
    """Publish enough cost detail for a dashboard without retaining a long history."""
    if not isinstance(rows, list):
        return [], 0, False
    clean_rows = [row for row in rows if isinstance(row, dict)]
    total = len(clean_rows)
    return clean_rows[:MAX_PUBLISHED_COST_BREAKDOWN_ROWS], total, total > MAX_PUBLISHED_COST_BREAKDOWN_ROWS


def estimated_cycle_finish(instance: dict) -> tuple[str | None, int | None]:
    """Estimate a running cycle's finish from its learned program duration."""
    cycle_start = instance.get("cycle_start")
    program = instance.get("program")
    model = instance.get("program_models", {}).get(program, {})
    runtime_minutes = program_summary(program, model)["expected_runtime_minutes"]
    if not cycle_start or not runtime_minutes:
        return None, None
    try:
        started = datetime.fromisoformat(str(cycle_start).replace("Z", "+00:00"))
    except ValueError:
        return None, None
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    finish = started + timedelta(minutes=float(runtime_minutes))
    remaining = max(0, math.ceil((finish - datetime.now(timezone.utc)).total_seconds() / 60))
    return finish.astimezone(timezone.utc).isoformat(), remaining


def public_program_summary(summary: dict) -> dict:
    """Remove large internal profile/history fields before publishing to HA."""
    public_keys = (
        "program",
        "runs",
        "first_seen",
        "last_seen",
        "profile_count",
        "expected_runtime_minutes",
        "runtime_stddev_minutes",
        "expected_energy_kwh",
        "energy_stddev_kwh",
        "average_peak_power_w",
        "confidence",
        "lifetime_runtime_minutes", "lifetime_energy_kwh",
        "prediction_basis", "prediction_sample_count",
        "prediction_runtime_range_minutes", "prediction_energy_range_kwh",
        "power_profile_basis", "minute_profile_sample_count", "minute_profile_fallback_reason",
        "program_options_status", "power_profile_summary",
    )
    return {key: summary.get(key) for key in public_keys}


def compact_profile_data(models: dict, last_cycle: dict) -> dict:
    """Build a small chart-friendly profile payload for dashboard cards."""
    program_profiles = []
    for program, model in sorted(models.items()):
        summary = program_summary(program, model)
        profile = summary.get("representative_profile_w") or []
        runtime = summary.get("expected_runtime_minutes")
        if len(profile) < 2 or not runtime:
            continue
        denominator = max(len(profile) - 1, 1)
        points = [
            [
                round(index * float(runtime) / denominator, 3),
                round(float(power), 3),
            ]
            for index, power in enumerate(profile)
            if power is not None
        ]
        if summary.get("minute_energy_profile"):
            points = chart_points(_profile_segments(summary), max_groups=max(10, min(180, 1800 // max(len(models), 1))))
        program_profiles.append({
            "program": program,
            "power_profile_basis": summary.get("power_profile_basis"),
            "runs": summary.get("runs", 0),
            "runtime_minutes": runtime,
            "energy_kwh": summary.get("expected_energy_kwh"),
            "confidence": summary.get("confidence", 0),
            "profile_count": summary.get("profile_count", 0),
            "points": points,
        })

    last_profile = last_cycle.get("power_profile") or []
    last_cycle_points = [
        [
            round(float(sample.get("offset_seconds", 0)) / 60, 3),
            round(float(sample["power_w"]), 3),
        ]
        for sample in last_profile
        if sample.get("power_w") is not None
    ]

    return {
        "point_format": ["offset_minutes", "power_w"],
        "program_profiles": program_profiles,
        "last_cycle": {
            "program": normalise_program(last_cycle.get("program")),
            "runtime_minutes": last_cycle.get("runtime_minutes"),
            "energy_kwh": last_cycle.get("energy_kwh"),
            "sample_count": len(last_cycle_points),
            "points": last_cycle_points,
        },
    }


def confirmed_capture_program(config: dict, capture_start: object, now: datetime, *, allow_completed: bool = False) -> dict | None:
    """Match this power capture to a successfully confirmed native start only."""
    if str(config.get("instance_id")) != "1":
        return None
    evidence = config.get("program_execution_evidence") or {}
    attempt = datetime_from_value(evidence.get("attempt"))
    start = datetime_from_value(capture_start)
    snapshot = evidence.get("snapshot") or {}
    program = normalise_program((snapshot.get("request") or {}).get("program"))
    if (not attempt or not start or program == "unknown"
            or snapshot.get("action") != "execute"
            or datetime_from_value(snapshot.get("captured_at")) != attempt):
        return None
    # Capture begins after power-up, possibly before confirmation is published.
    # Bound both delays so an old successful command cannot label a manual wash.
    if not attempt <= start <= attempt + timedelta(minutes=10):
        return None
    completed = datetime_from_value(evidence.get("completed_capture_start"))
    if completed and completed >= start and not allow_completed:
        return None
    confirmations = [row for row in evidence.get("history", [])
                     if row.get("result") == "confirmed" and row.get("reason") == "start_confirmed"
                     and normalise_program(row.get("program")) == program]
    for row in confirmations:
        confirmed = datetime_from_value(row.get("timestamp"))
        if (confirmed and attempt <= confirmed <= min(now, attempt + timedelta(minutes=10))
                and start <= confirmed + timedelta(minutes=2)):
            return {"program": program, "source": "confirmed_native_start",
                    "attempt": attempt.isoformat(), "confirmed_at": confirmed.isoformat(),
                    "capture_start": start.isoformat()}
    return None


def repair_unidentified_last_capture(instance: dict, config: dict, now: datetime) -> bool:
    """Recover only an exact, fully retained Default record; preserve originals."""
    last = instance.get("last_cycle") or {}
    if (normalise_program(last.get("program")) != "unknown" or instance.get("cycle_start")
            or last.get("learning_excluded") or not config.get("program_sensor")
            or instance.get("program_identity_repair")):
        return False
    evidence = config.get("program_execution_evidence") or {}
    reported_start = datetime_from_value(evidence.get("completed_capture_start"))
    reported_finish = datetime_from_value(evidence.get("completed_at"))
    capture_start = datetime_from_value(last.get("start"))
    capture_finish = datetime_from_value(last.get("finish"))
    # Native lifecycle timestamps come from HA state publication, a few seconds
    # after the worker's measurements. Require both ends to agree within 30s;
    # the start snapshot, successful confirmation and unique record still match.
    if (not all((reported_start, reported_finish, capture_start, capture_finish))
            or not 0 <= (reported_start - capture_start).total_seconds() <= 30
            or not 0 <= (reported_finish - capture_finish).total_seconds() <= 30):
        return False
    identity = confirmed_capture_program(config, last.get("start"), now, allow_completed=True)
    finish = datetime_from_value(last.get("finish"))
    if (not identity or not finish or finish > now or cycle_quality_issue(config, dict(last, program=identity["program"]))
            or not capture_minute_profile(last)):
        return False
    models = instance.get("program_models", {})
    default = models.get("Default") or {}
    rows = default.get("recent_cycles", [])
    # Rebuilding from a truncated recent window would destroy lifetime history.
    if (not rows or default.get("runs") != len(rows)
            or default.get("profile_count") != len(rows)
            or any(len(row.get("normalised_power_profile_w", [])) != 20 for row in rows)):
        return False
    matches = [row for row in rows if all(row.get(key) == last.get(key)
               for key in ("start", "finish", "runtime_minutes", "energy_kwh"))]
    destination = models.get(identity["program"], {})
    if len(matches) != 1 or any(row.get("finish") == last.get("finish")
                               for row in destination.get("recent_cycles", [])):
        return False
    instance["program_identity_repair"] = {
        "original_default_model": deepcopy(default), "original_last_cycle": deepcopy(last),
        "identity": identity, "repaired_at": now.isoformat(),
    }
    remaining = [row for row in rows if row is not matches[0]]
    if remaining:
        rebuild_model_from_recent_cycles(default, remaining)
    else:
        models.pop("Default")
    last.update(program=identity["program"], program_identity=identity)
    update_program_model(instance, last)
    EVENTS.info("LO-PROGRAM-RECOVERED", "Retained capture matched to its confirmed start", program=last["program"])
    return True


def update_program_model(instance: dict, cycle: dict) -> dict:
    program = normalise_program(cycle.get("program"))
    if program == "unknown":
        program = "Default"
    model = instance.setdefault("program_models", {}).setdefault(program, {"runs": 0})
    model["runs"] += 1
    if not model.get("first_seen"):
        model["first_seen"] = cycle.get("finish")
    model["last_seen"] = cycle.get("finish")
    update_running_stat(model, "runtime_minutes", cycle.get("runtime_minutes"))
    update_running_stat(model, "energy_kwh", cycle.get("energy_kwh"))
    update_running_stat(model, "peak_power_w", cycle.get("peak_power"))

    profile = normalise_profile(cycle.get("power_profile", []))
    if profile:
        profile_count = int(model.get("profile_count", 0)) + 1
        previous = model.get("representative_profile_w", [0.0] * len(profile))
        model["representative_profile_w"] = [
            round(old + (new - old) / profile_count, 3)
            for old, new in zip(previous, profile)
        ]
        model["profile_count"] = profile_count
    model["last_updated"] = cycle.get("finish")
    recent_cycles = model.setdefault("recent_cycles", [])
    recent_cycles.append({
        "start": cycle.get("start"),
        "finish": cycle.get("finish"),
        "runtime_minutes": cycle.get("runtime_minutes"),
        "energy_kwh": cycle.get("energy_kwh"),
        "peak_power_w": cycle.get("peak_power"),
        "sample_count": cycle.get("sample_count"),
        "energy_source": cycle.get("energy_source"),
        "normalised_power_profile_w": profile,
        "minute_energy_profile": capture_minute_profile(cycle),
        "energy_sensor_delta_kwh": cycle.get("energy_sensor_delta_kwh"),
        "program_options": option_snapshot(cycle.get("program_options")),
    })
    del recent_cycles[:-10]
    return program_summary(program, model)


def bootstrap_program_models(database: dict) -> None:
    for instance in database.get("instances", {}).values():
        if "program_models" not in instance and instance.get("last_cycle"):
            update_program_model(instance, instance["last_cycle"])
        # Recover only a retained full capture matching its exact historical
        # completion. Never invent detail from the older twenty-point profile.
        last = instance.get("last_cycle") or {}
        model = instance.get("program_models", {}).get(normalise_program(last.get("program")))
        if model and (minute_profile := capture_minute_profile(last)):
            matches = [cycle for cycle in model.get("recent_cycles", []) if cycle.get("finish") == last.get("finish")]
            if len(matches) == 1 and not matches[0].get("minute_energy_profile"):
                matches[0]["minute_energy_profile"] = minute_profile
                matches[0]["energy_sensor_delta_kwh"] = last.get("energy_sensor_delta_kwh")
                matches[0]["program_options"] = option_snapshot(last.get("program_options"))
                matches[0]["minute_profile_recovered_from_last_capture"] = True


def default_program_policy(program: str) -> dict:
    return {
        "program": program,
        "configured": False,
        "classification": "unclassified",
        "enabled": True,
        "preference_rank": 50,
        "allow_normal_recommendation": False,
        "allow_negative_price_run": False,
        "minimum_days_between_runs": 0,
        "minimum_hours_between_runs": 0,
        "maximum_runs_per_window": 0,
        "negative_price_priority": 50,
        "estimated_overhead_cost_pence": 0.0,
        "fixed_cost_pence": 0.0,
        "consumables_cost_pence": 0.0,
        "unconfigured_costs": ["fixed_cost_pence", "consumables_cost_pence", "water_litres", "water_cost_pence_per_litre", "wear_cost_pence"],
        "water_litres": 0.0,
        "water_cost_pence_per_litre": 0.0,
        "water_cost_pence": 0.0,
        "wear_cost_pence": 0.0,
        "non_energy_cost_pence": 0.0,
    }


def normalise_program_policy(raw: dict) -> dict:
    program = normalise_program(raw.get("program"))
    if program == "unknown":
        raise ValueError("Program policy requires a program name")
    policy = default_program_policy(program)
    classification = str(raw.get("classification", "unclassified")).lower()
    if classification not in PROGRAM_CLASSIFICATIONS:
        raise ValueError(f"Unsupported program classification: {classification}")
    costs = non_energy_cost_breakdown(raw)
    policy.update({
        "configured": True,
        "classification": classification,
        "enabled": bool_option(raw.get("enabled", policy["enabled"])),
        "preference_rank": max(1, min(100, int(raw.get("preference_rank", policy["preference_rank"])))),
        "allow_normal_recommendation": bool_option(raw.get("allow_normal_recommendation", policy["allow_normal_recommendation"])),
        "allow_negative_price_run": bool_option(raw.get("allow_negative_price_run", policy["allow_negative_price_run"])),
        "minimum_days_between_runs": max(0, int(raw.get("minimum_days_between_runs", policy["minimum_days_between_runs"]))),
        "minimum_hours_between_runs": max(0, int(raw.get(
            "minimum_hours_between_runs",
            int(raw.get("minimum_days_between_runs", policy["minimum_days_between_runs"])) * 24
        ))),
        "maximum_runs_per_window": max(0, int(raw.get("maximum_runs_per_window", policy["maximum_runs_per_window"]))),
        "negative_price_priority": max(1, min(100, int(raw.get("negative_price_priority", policy["negative_price_priority"])))),
        **costs,
        "estimated_overhead_cost_pence": costs["fixed_cost_pence"],
    })
    if classification == "disabled":
        policy.update(enabled=False, allow_normal_recommendation=False, allow_negative_price_run=False)
    return policy


def resolve_program_policies(models: dict, configured: list[dict]) -> list[dict]:
    resolved = {program: default_program_policy(program) for program in models}
    for raw in configured:
        try:
            policy = normalise_program_policy(raw)
        except (TypeError, ValueError) as error:
            LOGGER.warning("Ignoring invalid program policy: %s", error)
            continue
        resolved[policy["program"]] = policy
    return [resolved[program] for program in sorted(resolved)]


def program_catalogue(models: dict, policies: list[dict]) -> list[dict]:
    model_programs = set(models)
    policy_by_program = {policy["program"]: policy for policy in policies}
    catalogue = []
    for program in sorted(model_programs | set(policy_by_program)):
        summary = program_summary(program, models[program]) if program in models else {
            "program": program,
            "runs": 0,
            "profile_count": 0,
            "expected_runtime_minutes": None,
            "expected_energy_kwh": None,
            "average_peak_power_w": None,
            "confidence": 0,
        }
        policy = policy_by_program.get(program, default_program_policy(program))
        learned = program in model_programs and int(summary.get("runs", 0)) > 0
        configured = bool(policy.get("configured"))
        if learned and configured:
            status = "learned_configured"
        elif learned:
            status = "learned_unconfigured"
        else:
            status = "configured_unlearned"
        catalogue.append({
            "program": program,
            "status": status,
            "learned": learned,
            "configured": configured,
            "runs": summary.get("runs", 0),
            "profile_count": summary.get("profile_count", 0),
            "expected_runtime_minutes": summary.get("expected_runtime_minutes"),
            "expected_energy_kwh": summary.get("expected_energy_kwh"),
            "average_peak_power_w": summary.get("average_peak_power_w"),
            "confidence": summary.get("confidence", 0),
            "classification": policy.get("classification"),
            "enabled": policy.get("enabled"),
            "allow_normal_recommendation": policy.get("allow_normal_recommendation"),
            "allow_negative_price_run": policy.get("allow_negative_price_run"),
            "preference_rank": policy.get("preference_rank"),
            "minimum_days_between_runs": policy.get("minimum_days_between_runs"),
            "minimum_hours_between_runs": policy.get("minimum_hours_between_runs"),
            "maximum_runs_per_window": policy.get("maximum_runs_per_window"),
            "negative_price_priority": policy.get("negative_price_priority"),
            "fixed_cost_pence": policy.get("fixed_cost_pence"),
            "consumables_cost_pence": policy.get("consumables_cost_pence"),
            "unconfigured_costs": policy.get("unconfigured_costs", []),
            "water_litres": policy.get("water_litres"),
            "water_cost_pence_per_litre": policy.get("water_cost_pence_per_litre"),
            "water_cost_pence": policy.get("water_cost_pence"),
            "wear_cost_pence": policy.get("wear_cost_pence"),
            "non_energy_cost_pence": policy.get("non_energy_cost_pence"),
        })
    return catalogue


def _option_or_env(options: dict, key: str, default: object = "") -> object:
    env_key = f"LOAD_OPTIMIZER_{key.upper()}"
    return os.getenv(env_key, options.get(key, default))


def instance_config(instance_id: str | dict = "1", options: dict | None = None) -> dict:
    if isinstance(instance_id, dict) and options is None:
        options = instance_id
        instance_id = "1"
    instance_id = str(instance_id)
    options = options if options is not None else load_options()
    prefix = f"instance_{instance_id}"
    tariff_entities = entity_list(options.get("tariff_entities", ""))
    single_tariff_entity = str(options.get("tariff_entity", "")).strip()
    if single_tariff_entity and single_tariff_entity not in tariff_entities:
        tariff_entities.append(single_tariff_entity)
    return {
        "instance_id": instance_id,
        "name": str(_option_or_env(options, f"{prefix}_name", f"Appliance {instance_id}")),
        "power_sensor": str(_option_or_env(options, f"{prefix}_power_sensor", "")).strip(),
        "energy_sensor": str(_option_or_env(options, f"{prefix}_energy_sensor", "")).strip(),
        "program_sensor": str(_option_or_env(options, f"{prefix}_program_sensor", "")).strip(),
        "state_sensor": str(_option_or_env(options, f"{prefix}_state_sensor", "")).strip(),
        "active_power_threshold": float(_option_or_env(options, f"{prefix}_active_power_threshold", 10)),
        "finish_delay": int(_option_or_env(options, f"{prefix}_finish_delay", 5)),
        "learning_min_runtime_minutes": float(_option_or_env(options, f"{prefix}_learning_min_runtime_minutes", 5)),
        "learning_min_samples": int(_option_or_env(options, f"{prefix}_learning_min_samples", 3)),
        "learning_min_energy_kwh": float(_option_or_env(options, f"{prefix}_learning_min_energy_kwh", 0.001)),
        "schedule_confidence_threshold": int(_option_or_env(options, f"{prefix}_schedule_confidence_threshold", 20)),
        "schedule_start_tolerance_minutes": int(_option_or_env(options, f"{prefix}_schedule_start_tolerance_minutes", 5)),
        "schedule_strategy": str(_option_or_env(options, f"{prefix}_schedule_strategy", "cheapest_absolute")),
        "schedule_equivalent_cost_tolerance_pence": float(_option_or_env(options, f"{prefix}_schedule_equivalent_cost_tolerance_pence", 0)),
        "schedule_preference_weight_pence": float(_option_or_env(options, f"{prefix}_schedule_preference_weight_pence", options.get("schedule_preference_weight_pence", 0.1))),
        "schedule_window_preference": str(_option_or_env(options, f"{prefix}_schedule_window_preference", "any")),
        "schedule_overnight_start": str(_option_or_env(options, f"{prefix}_schedule_overnight_start", "21:00")),
        "schedule_overnight_end": str(_option_or_env(options, f"{prefix}_schedule_overnight_end", "07:00")),
        "schedule_earliest_start_entity": str(_option_or_env(options, f"{prefix}_schedule_earliest_start_entity", "")).strip(),
        "schedule_latest_finish_entity": str(_option_or_env(options, f"{prefix}_schedule_latest_finish_entity", "")).strip(),
        "program_policies": options.get(f"{prefix}_program_policies", []),
        "tariff_entity": str(options.get("tariff_entity", "")).strip(),
        "tariff_entities": tariff_entities,
        "tariff_timezone": str(options.get("tariff_timezone", "Europe/London")).strip(),
        "tariff_price_unit": str(options.get("tariff_price_unit", "p_per_kwh")),
        "green_window_entity": str(_option_or_env(options, f"{prefix}_green_window_entity", options.get("green_window_entity", ""))).strip(),
        "blocked_window_entity": str(_option_or_env(options, f"{prefix}_blocked_window_entity", options.get("blocked_window_entity", ""))).strip(),
        "free_window_entity": str(_option_or_env(options, f"{prefix}_free_window_entity", options.get("free_window_entity", ""))).strip(),
        "cost_search_hours": int(options.get("cost_search_hours", 24)),
        "cost_forecast_hours": int(options.get("cost_forecast_hours", 12)),
        "cost_forecast_interval": int(options.get("cost_forecast_interval", 30)),
        "cost_candidate_interval": int(options.get("cost_candidate_interval", 5)),
        "publish_diagnostics": bool_option(options.get("publish_diagnostics"), False),
        "publish_profile_data": bool_option(options.get("publish_profile_data"), True),
        "publish_cost_forecast": bool_option(options.get("publish_cost_forecast"), True),
    }


def instance_config_from_entry(entry: dict, index: int, options: dict) -> dict:
    instance_id = str(entry.get("id") or entry.get("instance_id") or index).strip()
    if not instance_id.isdigit() or int(instance_id) <= 0:
        instance_id = str(index)
    tariff_entities = entity_list(options.get("tariff_entities", ""))
    single_tariff_entity = str(options.get("tariff_entity", "")).strip()
    if single_tariff_entity and single_tariff_entity not in tariff_entities:
        tariff_entities.append(single_tariff_entity)
    return {
        "instance_id": instance_id,
        "name": str(entry.get("name") or f"Appliance {instance_id}"),
        "power_sensor": str(entry.get("power_sensor", "")).strip(),
        "energy_sensor": str(entry.get("energy_sensor", "")).strip(),
        "program_sensor": str(entry.get("program_sensor", "")).strip(),
        "state_sensor": str(entry.get("state_sensor", "")).strip(),
        "active_power_threshold": float(entry.get("active_power_threshold", 10)),
        "finish_delay": int(entry.get("finish_delay", 5)),
        "learning_min_runtime_minutes": float(entry.get("learning_min_runtime_minutes", 5)),
        "learning_min_samples": int(entry.get("learning_min_samples", 3)),
        "learning_min_energy_kwh": float(entry.get("learning_min_energy_kwh", 0.001)),
        "schedule_confidence_threshold": int(entry.get("schedule_confidence_threshold", 20)),
        "schedule_start_tolerance_minutes": int(entry.get("schedule_start_tolerance_minutes", 5)),
        "schedule_strategy": str(entry.get("schedule_strategy", "cheapest_absolute")),
        "schedule_equivalent_cost_tolerance_pence": float(entry.get("schedule_equivalent_cost_tolerance_pence", 0)),
        "schedule_preference_weight_pence": float(entry.get("schedule_preference_weight_pence", options.get("schedule_preference_weight_pence", 0.1))),
        "schedule_window_preference": str(entry.get("schedule_window_preference", "any")),
        "schedule_overnight_start": str(entry.get("schedule_overnight_start", "21:00")),
        "schedule_overnight_end": str(entry.get("schedule_overnight_end", "07:00")),
        "schedule_earliest_start_entity": str(entry.get("schedule_earliest_start_entity", "")).strip(),
        "schedule_latest_finish_entity": str(entry.get("schedule_latest_finish_entity", "")).strip(),
        "program_policies": entry.get("program_policies", []),
        "tariff_entity": str(options.get("tariff_entity", "")).strip(),
        "tariff_entities": tariff_entities,
        "tariff_timezone": str(options.get("tariff_timezone", "Europe/London")).strip(),
        "tariff_price_unit": str(options.get("tariff_price_unit", "p_per_kwh")),
        "green_window_entity": str(entry.get("green_window_entity", options.get("green_window_entity", ""))).strip(),
        "blocked_window_entity": str(entry.get("blocked_window_entity", options.get("blocked_window_entity", ""))).strip(),
        "free_window_entity": str(entry.get("free_window_entity", options.get("free_window_entity", ""))).strip(),
        "cost_search_hours": int(options.get("cost_search_hours", 24)),
        "cost_forecast_hours": int(options.get("cost_forecast_hours", 12)),
        "cost_forecast_interval": int(options.get("cost_forecast_interval", 30)),
        "cost_candidate_interval": int(options.get("cost_candidate_interval", 5)),
        "publish_diagnostics": bool_option(entry.get("publish_diagnostics", options.get("publish_diagnostics")), False),
        "publish_profile_data": bool_option(entry.get("publish_profile_data", options.get("publish_profile_data")), True),
        "publish_cost_forecast": bool_option(entry.get("publish_cost_forecast", options.get("publish_cost_forecast")), True),
    }


def parse_config_scalar(value: str) -> object:
    value = value.strip()
    if not value:
        return ""
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        return value[1:-1]
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"null", "none"}:
        return ""
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def parse_key_value(text: str) -> tuple[str, object] | None:
    if ":" not in text:
        return None
    key, value = text.split(":", 1)
    return key.strip(), parse_config_scalar(value)


def normalise_instances_yaml(raw: object) -> str:
    """Return just the appliance instance list from pasted add-on YAML."""
    text = str(raw or "")
    if not text.strip():
        return ""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("instances_yaml:"):
            continue
        _, value = stripped.split(":", 1)
        value = value.strip()
        if value and value not in {"|", "|-", "|+", ">", ">-", ">+"}:
            return value
        base_indent = len(line) - len(line.lstrip(" "))
        block = []
        for block_line in lines[index + 1:]:
            if not block_line.strip():
                block.append("")
                continue
            indent = len(block_line) - len(block_line.lstrip(" "))
            if indent <= base_indent:
                break
            block.append(block_line)
        return textwrap.dedent("\n".join(block)).strip()
    return textwrap.dedent(text).strip()


def parse_instances_yaml(raw: object) -> list[dict]:
    if raw in (None, ""):
        return []
    try:
        instances, _ = appliance_document(raw)
        return instances
    except ConfigurationError:
        LOGGER.warning("Invalid appliance configuration; correct it through the integration settings")
        return []


def entity_list(raw: object) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    return [item.strip() for item in str(raw).split(",") if item.strip()]


def bool_option(value: object, default: bool = False) -> bool:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        try:
            return math.isfinite(value) and bool(value)
        except OverflowError:
            return False
    return str(value).strip().lower() in {"1", "true", "yes", "on", "enable", "enabled"}


def parse_instance_ids(raw_ids: object, default: list[str] | None = None) -> list[str]:
    raw_ids = str(raw_ids)
    instance_ids = []
    for raw_id in raw_ids.split(","):
        instance_id = raw_id.strip()
        if instance_id.isdigit() and int(instance_id) > 0 and instance_id not in instance_ids:
            instance_ids.append(instance_id)
    return instance_ids or (default if default is not None else [])


def reset_request_status(database: dict, options: dict) -> dict:
    raw_reset = str(options.get("reset_instance_ids", "")).strip()
    if not raw_reset:
        return {
            "reset_status": "idle",
            "reset_requested_instance_ids": [],
            "reset_processed_instance_ids": [],
            "reset_pending_instance_ids": [],
            "reset_invalid_tokens": [],
            "reset_message": "No reset request is configured.",
        }

    requested = parse_instance_ids(raw_reset)
    invalid = [
        token.strip()
        for token in raw_reset.split(",")
        if token.strip() and token.strip() not in requested
    ]
    processed = sorted(
        {
            str(instance_id)
            for instance_id in database.get("processed_reset_instance_ids", [])
            if str(instance_id).isdigit()
        },
        key=int,
    )
    pending = [instance_id for instance_id in requested if instance_id not in processed]

    if pending:
        status = "pending"
        message = f"Reset pending for instance(s): {', '.join(pending)}."
    elif requested:
        status = "consumed"
        message = (
            f"Reset request has already been applied for instance(s): "
            f"{', '.join(requested)}."
        )
    else:
        status = "invalid"
        message = "Reset request does not contain any valid positive instance IDs."

    if invalid and status != "invalid":
        status = "partially_invalid"
        message = f"{message} Ignored invalid value(s): {', '.join(invalid)}."

    return {
        "reset_status": status,
        "reset_requested_instance_ids": requested,
        "reset_processed_instance_ids": processed,
        "reset_pending_instance_ids": pending,
        "reset_invalid_tokens": invalid,
        "reset_message": message,
    }


def reset_configured_instances(database: dict, options: dict) -> list[str]:
    raw_reset = str(options.get("reset_instance_ids", "")).strip()
    if not raw_reset:
        database.pop("processed_reset_instance_ids", None)
        return []
    reset_ids = parse_instance_ids(raw_reset)
    processed = set(database.get("processed_reset_instance_ids", []))
    reset_ids = [instance_id for instance_id in reset_ids if instance_id not in processed]
    if not reset_ids:
        return []
    instances = database.setdefault("instances", {})
    removed = []
    for instance_id in reset_ids:
        if instance_id in instances:
            instances.pop(instance_id, None)
            removed.append(instance_id)
        processed.add(instance_id)
    database["processed_reset_instance_ids"] = sorted(processed, key=int)
    if removed:
        LOGGER.warning("Reset Load Optimizer instance data for: %s", ", ".join(removed))
    return removed


def running_instances(database: dict, configs: list[dict]) -> list[dict]:
    instances = database.get("instances", {})
    running = []
    for config in configs:
        instance_id = str(config["instance_id"])
        instance = instances.get(instance_id, {})
        if instance.get("cycle_start"):
            estimated_finish, remaining_minutes = estimated_cycle_finish(instance)
            item = {
                "instance_id": instance_id,
                "name": config["name"],
                "cycle_start": instance["cycle_start"],
            }
            if estimated_finish:
                item["program"] = instance.get("program") or "unknown"
                item["estimated_finish"] = estimated_finish
                item["estimated_remaining_minutes"] = remaining_minutes
            running.append(item)
    return running


def mark_interrupted_captures(database: dict, running: list[dict]) -> None:
    instances = database.setdefault("instances", {})
    for item in running:
        instance = instances.get(str(item["instance_id"]))
        if instance and instance.get("cycle_start"):
            instance["capture_interrupted"] = True
            instance["capture_interrupted_at"] = datetime.now(timezone.utc).isoformat()


def publish_restart_warning(token: str, running: list[dict]) -> None:
    if not running:
        return
    lines = [
        f"- Instance {item['instance_id']} ({item['name']}) started at {item['cycle_start']}"
        for item in running
    ]
    api_request(token, "/services/persistent_notification/create", {
        "notification_id": "load_optimizer_restart_running_cycle",
        "title": "Load Optimizer restarted during a cycle",
        "message": (
            "Load Optimizer started while one or more appliance cycles were already "
            "being tracked. The current cycle data may be incomplete or split.\n\n"
            + "\n".join(lines)
        ),
    })


def publish_restart_safety(token: str, running: list[dict]) -> None:
    blocked = bool(running)
    publish_entity(token, RESTART_SAFETY_ENTITY, "blocked" if blocked else "safe", {
        "friendly_name": "Load Optimizer Restart Safety",
        "icon": "mdi:restart-alert" if blocked else "mdi:restart",
        "restart_blocked": blocked,
        "active_capture_count": len(running),
        "active_capture_instances": running,
        "message": (
            "Do not restart or update Load Optimizer while appliance cycle capture is active."
            if blocked else
            "No active appliance captures. Restart or update is safe."
        ),
    })


def instance_configs(options: dict | None = None) -> list[dict]:
    options = options if options is not None else load_options()
    configured_instances_yaml = parse_instances_yaml(options.get("instances_yaml", ""))
    if configured_instances_yaml:
        return [
            instance_config_from_entry(entry, index, options)
            for index, entry in enumerate(configured_instances_yaml, start=1)
            if isinstance(entry, dict)
        ]
    configured_instances = options.get("instances")
    if isinstance(configured_instances, list) and configured_instances:
        return [
            instance_config_from_entry(entry, index, options)
            for index, entry in enumerate(configured_instances, start=1)
            if isinstance(entry, dict)
        ]
    return []


def schedule_advice(
    result: dict,
    config: dict,
    now: datetime,
    *,
    cycle_running: bool = False,
    active_cycle_start: str | None = None,
) -> dict:
    blocked_source_unavailable = result.get("blocked_window_source_ready") is False
    if blocked_source_unavailable or result.get("status") != "ready" or not result.get("start"):
        return {
            "status": ("cycle_running" if cycle_running else "blocked_window_unavailable"
                       if blocked_source_unavailable else result.get("status", "not_ready")),
            "program": "none",
            "recommended_start": "unknown",
            "good_to_start": False,
            "automation_ready": False,
            "reason": ("cycle_already_running" if cycle_running else "blocked_window_source_unavailable"
                       if blocked_source_unavailable else result.get("reason") or result.get("status", "not_ready")),
            "blocked_window_source_ready": not blocked_source_unavailable,
            "automatic_block_reason": result.get("automatic_block_reason"),
            "confidence_threshold": int(config.get("schedule_confidence_threshold", 20)),
            "cycle_running": cycle_running,
            "blocked_by_active_capture": cycle_running,
            "active_cycle_start": active_cycle_start,
        }
    start = result["start"].astimezone(timezone.utc)
    now = now.astimezone(timezone.utc)
    confidence = int(result.get("confidence") or 0)
    confidence_threshold = int(config.get("schedule_confidence_threshold", 20))
    tolerance_minutes = int(config.get("schedule_start_tolerance_minutes", 5))
    seconds_until_start = round((start - now).total_seconds())
    good_to_start = abs(seconds_until_start) <= tolerance_minutes * 60
    automation_ready = good_to_start and confidence >= confidence_threshold
    if cycle_running:
        good_to_start = False
        automation_ready = False
        reason = "cycle_already_running"
    elif confidence < confidence_threshold:
        reason = f"confidence_below_{confidence_threshold}"
    elif seconds_until_start > tolerance_minutes * 60:
        reason = "recommended_start_in_future"
    elif seconds_until_start < -tolerance_minutes * 60:
        reason = "recommended_start_passed"
    else:
        reason = "ready"
    return {
        "status": "cycle_running" if cycle_running else "ready",
        "program": result.get("program", "none"),
        "recommended_start": start.isoformat(),
        "recommended_finish": result.get("finish").isoformat() if result.get("finish") else None,
        "seconds_until_start": seconds_until_start,
        "good_to_start": good_to_start,
        "automation_ready": automation_ready,
        "reason": reason,
        "cycle_running": cycle_running,
        "blocked_by_active_capture": cycle_running,
        "active_cycle_start": active_cycle_start,
        "confidence": confidence,
        "confidence_threshold": confidence_threshold,
        "start_tolerance_minutes": tolerance_minutes,
        "estimated_cost_pence": result.get("total_cost_pence"),
        "cost_if_started_now_pence": result.get("cost_if_started_now_pence"),
        "potential_saving_pence": result.get("potential_saving_pence"),
        "overnight_comparison": result.get("overnight_comparison"),
        "daytime_comparison": result.get("daytime_comparison"),
        "negative_price_run": result.get("negative_price_run", False),
        "schedule_strategy": result.get("schedule_strategy"),
        "equivalent_cost_tolerance_pence": result.get("equivalent_cost_tolerance_pence"),
        "window_preference": result.get("window_preference"),
        "is_overnight_start": result.get("is_overnight_start"),
        "is_daytime_start": result.get("is_daytime_start"),
        "overnight_window": {
            "start": result.get("overnight_start"),
            "end": result.get("overnight_end"),
            "timezone": result.get("schedule_timezone"),
            "operational_start": result.get("operational_overnight_start"),
            "operational_end": result.get("operational_overnight_end"),
        },
        "schedule_earliest_start_entity": result.get("schedule_earliest_start_entity"),
        "schedule_latest_finish_entity": result.get("schedule_latest_finish_entity"),
        "green_window_entity": result.get("green_window_entity"),
        "green_window_count": result.get("green_window_count", 0),
        "green_window_candidate_count": result.get("green_window_candidate_count", 0),
        "blocked_window_entity": result.get("blocked_window_entity"),
        "blocked_window_count": result.get("blocked_window_count", 0),
        "blocked_window_candidate_count": result.get("blocked_window_candidate_count", 0),
        "blocked_window_source_ready": result.get("blocked_window_source_ready", True),
        "automatic_block_reason": result.get("automatic_block_reason"),
        "constraints": {
            "earliest_allowed_start": result.get("earliest_allowed_start"),
            "latest_allowed_finish": result.get("latest_allowed_finish"),
            "rejected_constraints": result.get("rejected_constraints", 0),
            "rejected_cooldowns": result.get("rejected_cooldowns", 0),
            "rejected_blocked": result.get("rejected_blocked", 0),
        },
        "decision_policy": result.get("decision_policy"),
        "program_diagnostics": result.get("program_diagnostics", []),
    }


def publish_cost_entities(
    token: str,
    prefix: str,
    name: str,
    result: dict,
    *,
    publish_diagnostics: bool = False,
    publish_cost_forecast: bool = True,
    cycle_running: bool = False,
    active_cycle_start: str | None = None,
    reference_utc: datetime | None = None,
) -> None:
    status = result.get("status", "error")
    common = {
        "tariff_entity": result.get("tariff_entity"),
        "tariff_entities": result.get("tariff_entities", []),
        "tariff_periods": result.get("tariff_periods", 0),
        "commissioning": result.get("commissioning", {}),
        "tariff_start": result.get("tariff_start"),
        "tariff_end": result.get("tariff_end"),
        "tariff_timezone": result.get("schedule_timezone"),
        "reason": result.get("reason"),
        "schedule_earliest_start_entity": result.get("schedule_earliest_start_entity"),
        "schedule_latest_finish_entity": result.get("schedule_latest_finish_entity"),
        "constraints": {
            "earliest_allowed_start": result.get("earliest_allowed_start"),
            "latest_allowed_finish": result.get("latest_allowed_finish"),
            "rejected_constraints": result.get("rejected_constraints", 0),
            "rejected_cooldowns": result.get("rejected_cooldowns", 0),
            "rejected_blocked": result.get("rejected_blocked", 0),
        },
        "green_window_entity": result.get("green_window_entity"),
        "green_window_count": result.get("green_window_count", 0),
        "green_window_candidate_count": result.get("green_window_candidate_count", 0),
        "blocked_window_entity": result.get("blocked_window_entity"),
        "blocked_window_count": result.get("blocked_window_count", 0),
        "blocked_window_candidate_count": result.get("blocked_window_candidate_count", 0),
        "blocked_window_source_ready": result.get("blocked_window_source_ready", True),
        "automatic_block_reason": result.get("automatic_block_reason"),
        "free_window_entity": result.get("free_window_entity"),
        "free_window_count": result.get("free_window_count", 0),
        "free_window_source_ready": result.get("free_window_diagnostic", {}).get("readable", True),
        "special_price_window": result.get("special_price_window"),
        "operational_overnight_start": result.get("operational_overnight_start"),
        "operational_overnight_end": result.get("operational_overnight_end"),
        "overnight_planning_coverage": result.get("overnight_planning_coverage", {}),
        "decision_policy": result.get("decision_policy"),
    }
    if publish_diagnostics:
        common["program_diagnostics"] = result.get("program_diagnostics", [])
    if publish_diagnostics and result.get("tariff_diagnostics") is not None:
        common["tariff_diagnostics"] = result["tariff_diagnostics"]
    if publish_diagnostics and result.get("tariff_parse_errors") is not None:
        common["tariff_parse_errors"] = result["tariff_parse_errors"]
    if publish_diagnostics and result.get("green_window_diagnostic") is not None:
        common["green_window_diagnostic"] = result["green_window_diagnostic"]
    if publish_diagnostics and result.get("blocked_window_diagnostic") is not None:
        common["blocked_window_diagnostic"] = result["blocked_window_diagnostic"]
    current_price = result.get("current_price_p_per_kwh")
    current_price_state = "unknown"
    current_price_attribute: float | str = "unknown"
    if current_price is not None and current_price != "unknown":
        try:
            current_price_attribute = round(float(current_price), 2)
            current_price_state = current_price_attribute
        except (TypeError, ValueError):
            current_price_attribute = "unknown"
    publish_entity(token, f"{prefix}_current_energy_price", current_price_state, {
        "friendly_name": f"{name} Current Energy Price",
        "icon": "mdi:cash-clock",
        "unit_of_measurement": "p/kWh",
        "price_unit": "p/kWh",
        "current_price_p_per_kwh": current_price_attribute,
        "current_price_start": result.get("current_price_start"),
        "current_price_end": result.get("current_price_end"),
        "chart_price_periods": result.get("chart_price_periods", []),
        "chart_price_status": result.get("chart_price_status", "no_prices"),
        "chart_price_basis": "effective_import_price",
        "chart_price_period_format": ["start_utc_ms", "end_utc_ms", "price_p_per_kwh"],
        **common,
    })
    publish_entity(token, f"{prefix}_cost_status", status, {
        "friendly_name": f"{name} Cost Status",
        "icon": "mdi:currency-gbp",
        **common,
    })
    tariff_hours = 0.0
    try:
        tariff_start = datetime.fromisoformat(str(result.get("tariff_start") or "").replace("Z", "+00:00"))
        tariff_end = datetime.fromisoformat(str(result.get("tariff_end") or "").replace("Z", "+00:00"))
        tariff_hours = max(0.0, (tariff_end - tariff_start).total_seconds() / 3600)
    except ValueError:
        pass
    local_now = (reference_utc or datetime.now(timezone.utc)).astimezone(
        configured_timezone(result.get("schedule_timezone") or "Europe/London")
    )
    next_midnight = (local_now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    tariff_horizon_hours = 24
    if tariff_hours and tariff_end.astimezone(timezone.utc) > next_midnight.astimezone(timezone.utc):
        tariff_horizon_hours = 48
    publish_entity(token, f"{prefix}_tariff_horizon", f"{tariff_horizon_hours}h", {
        "friendly_name": f"{name} Tariff Horizon",
        "icon": "mdi:calendar-range",
        "available_hours": round(tariff_hours, 1),
        "available_until": result.get("tariff_end"),
        **common,
    })
    ready = status == "ready"
    overnight_comparison = result.get("overnight_comparison") or {}
    daytime_comparison = result.get("daytime_comparison") or {}
    greenest_comparison = result.get("greenest_comparison") or {}
    cost_forecast = result.get("cost_forecast", []) if ready else []
    forecast_total_points = len(cost_forecast)
    forecast_stride = 1
    while cost_forecast and len(json.dumps(cost_forecast[::forecast_stride], separators=(",", ":"))) > 12000:
        forecast_stride += 1
    published_cost_forecast = cost_forecast[::forecast_stride]

    def rounded_pence(value):
        if value is None or value == "unknown":
            return "unknown"
        return round(float(value), 2)

    values = (
        ("cost_if_started_now", rounded_pence(result.get("cost_if_started_now_pence")) if ready else "unknown", "p", "mdi:cash-clock"),
        ("cheapest_start", result.get("start").isoformat() if ready else "unknown", None, "mdi:clock-start"),
        ("cheapest_cost", rounded_pence(result.get("total_cost_pence")) if ready else "unknown", "p", "mdi:cash-check"),
        ("overnight_cost", rounded_pence(overnight_comparison.get("cost_pence")) if ready and overnight_comparison else "unknown", "p", "mdi:weather-night"),
        ("daytime_cost", rounded_pence(daytime_comparison.get("cost_pence")) if ready and daytime_comparison else "unknown", "p", "mdi:white-balance-sunny"),
        ("greenest_cost", rounded_pence(greenest_comparison.get("cost_pence")) if ready and greenest_comparison else "unknown", "p", "mdi:leaf"),
        ("greenest_extra_cost", rounded_pence(max(0.0, greenest_comparison.get("cost_pence", 0) - result.get("total_cost_pence", 0))) if ready and greenest_comparison else "unknown", "p", "mdi:leaf-circle"),
        ("potential_saving", rounded_pence(result.get("potential_saving_pence")) if ready else "unknown", "p", "mdi:piggy-bank"),
        ("overnight_saving", rounded_pence(overnight_comparison.get("saving_vs_now_pence")) if ready and overnight_comparison else "unknown", "p", "mdi:weather-night"),
        ("daytime_saving", rounded_pence(daytime_comparison.get("saving_vs_now_pence")) if ready and daytime_comparison else "unknown", "p", "mdi:white-balance-sunny"),
        ("cost_confidence", result.get("confidence") if ready else "unknown", "%", "mdi:gauge"),
        ("recommended_program", result.get("program") if ready else "none", None, "mdi:playlist-check"),
    )
    for suffix, value, unit, icon in values:
        attributes = {
            "friendly_name": f"{name} {suffix.replace('_', ' ').title()}",
            "icon": icon,
            **common,
        }
        if unit:
            attributes["unit_of_measurement"] = unit
        if suffix == "cheapest_start":
            attributes["device_class"] = "timestamp"
        if ready:
            attributes.update({
                "program": result.get("program"),
                "energy_kwh": result.get("energy_kwh"),
                "energy_cost_pence": result.get("energy_cost_pence"),
                "overhead_cost_pence": result.get("overhead_cost_pence"),
                "fixed_cost_pence": result.get("fixed_cost_pence"),
                "water_litres": result.get("water_litres"),
                "water_cost_pence_per_litre": result.get("water_cost_pence_per_litre"),
                "water_cost_pence": result.get("water_cost_pence"),
                "wear_cost_pence": result.get("wear_cost_pence"),
                "non_energy_cost_pence": result.get("non_energy_cost_pence"),
                "operating_cost_breakdown": result.get("operating_cost_breakdown"),
                "negative_price_run": result.get("negative_price_run"),
                "candidate_count": result.get("candidate_count"),
                "comparison_candidate_count": result.get("comparison_candidate_count"),
                "recommended_finish": result.get("finish").isoformat() if result.get("finish") else None,
                "schedule_strategy": result.get("schedule_strategy"),
                "equivalent_cost_tolerance_pence": result.get("equivalent_cost_tolerance_pence"),
                "window_preference": result.get("window_preference"),
                "is_overnight_start": result.get("is_overnight_start"),
                "is_daytime_start": result.get("is_daytime_start"),
                "overnight_window": {
                    "start": result.get("overnight_start"),
                    "end": result.get("overnight_end"),
                    "timezone": result.get("schedule_timezone"),
                    "operational_start": result.get("operational_overnight_start"),
                    "operational_end": result.get("operational_overnight_end"),
                },
                "constraints": {
                    "earliest_allowed_start": result.get("earliest_allowed_start"),
                    "latest_allowed_finish": result.get("latest_allowed_finish"),
                    "rejected_constraints": result.get("rejected_constraints", 0),
                    "rejected_cooldowns": result.get("rejected_cooldowns", 0),
                },
                "decision_policy": result.get("decision_policy"),
                "overnight_comparison": result.get("overnight_comparison"),
                "daytime_comparison": result.get("daytime_comparison"),
                "greenest_comparison": result.get("greenest_comparison"),
                "forecast_hours": result.get("forecast_hours"),
                "forecast_interval_minutes": result.get("forecast_interval_minutes"),
            })
            if publish_diagnostics:
                attributes["program_diagnostics"] = result.get("program_diagnostics", [])
            if suffix.startswith("overnight_") and result.get("overnight_comparison"):
                attributes.update(result["overnight_comparison"])
            if suffix.startswith("daytime_") and result.get("daytime_comparison"):
                attributes.update(result["daytime_comparison"])
            if suffix.startswith("greenest_") and result.get("greenest_comparison"):
                attributes.update(result["greenest_comparison"])
                attributes["extra_cost_vs_cheapest_pence"] = rounded_pence(max(
                    0.0,
                    result["greenest_comparison"].get("cost_pence", 0) - result.get("total_cost_pence", 0),
                ))
            if suffix in {"cheapest_cost", "cost_if_started_now"}:
                source_rows = (
                    result.get("cost_breakdown", [])
                    if suffix == "cheapest_cost"
                    else result.get("cost_if_started_now_breakdown", [])
                )
                rows, total_rows, truncated = bounded_cost_breakdown(source_rows)
                attributes["cost_breakdown"] = rows
                attributes["cost_breakdown_total_rows"] = total_rows
                attributes["cost_breakdown_truncated"] = truncated
                attributes["breakdown_format"] = "start, end, price_p_per_kwh, energy_kwh, energy_cost_pence"
                if suffix == "cost_if_started_now":
                    attributes["operating_cost_breakdown"] = result.get("cost_if_started_now_operating_breakdown")
        publish_entity(token, f"{prefix}_{suffix}", value if value is not None else "unknown", attributes)
    for intent, icon in (
        ("now", "mdi:play-circle"),
        ("soon", "mdi:clock-fast"),
        ("overnight", "mdi:weather-night"),
        ("negative_price", "mdi:transmission-tower-export"),
        ("greenest", "mdi:leaf"),
    ):
        recommendation = result.get(f"{intent}_recommendation") or {}
        recommendation_ready = ready and recommendation.get("status") == "ready"
        recommendation_status = recommendation.get("status", "not_ready")
        recommendation_reason = recommendation.get("reason")
        recommendation_ready_to_start = recommendation.get("ready_to_start", False)
        if result.get("blocked_window_source_ready") is False:
            recommendation_ready = False
            recommendation_status = "blocked_window_unavailable"
            recommendation_reason = "blocked_window_source_unavailable"
            recommendation_ready_to_start = False
        window_active = False
        try:
            start_at = datetime.fromisoformat(str(recommendation.get("start")).replace("Z", "+00:00"))
            finish_at = datetime.fromisoformat(str(recommendation.get("finish")).replace("Z", "+00:00"))
            current_at = datetime.now(start_at.tzinfo or timezone.utc)
            window_active = start_at <= current_at <= finish_at
        except (TypeError, ValueError):
            pass
        if result.get("blocked_window_source_ready") is False:
            window_active = False
        if cycle_running and recommendation_ready:
            recommendation_status = "cycle_running"
            recommendation_reason = "cycle_already_running"
            recommendation_ready_to_start = False
        state = (
            "cycle_running"
            if cycle_running and recommendation_ready
            else recommendation.get("program") if recommendation_ready
            else recommendation_status
        )
        def with_models(rows):
            return [{**row, **result.get("forecast_models", {}).get(row.get("program"), {})}
                    for row in rows]

        attributes = {
            "friendly_name": f"{name} {intent.title()} Recommendation",
            "icon": icon,
            **common,
            "intent": intent,
            "status": recommendation_status,
            "reason": recommendation_reason,
            "program": recommendation.get("program"),
            "candidate_program": recommendation.get("program"),
            "observed_options": result.get("observed_options", {}),
            "start": recommendation.get("start"),
            "finish": recommendation.get("finish"),
            "seconds_until_start": recommendation.get("seconds_until_start"),
            "cost_pence": rounded_pence(recommendation.get("cost_pence")) if recommendation_ready else None,
            "energy_cost_pence": rounded_pence(recommendation.get("energy_cost_pence")) if recommendation_ready else None,
            "non_energy_cost_pence": rounded_pence(recommendation.get("non_energy_cost_pence")) if recommendation_ready else None,
            "net_benefit_pence": recommendation.get("net_benefit_pence") if recommendation_ready else None,
            "positive_net_benefit": recommendation_ready and recommendation.get("positive_net_benefit", False),
            "unconfigured_costs": recommendation.get("unconfigured_costs", []),
            "operating_cost_breakdown": recommendation.get("operating_cost_breakdown"),
            "saving_vs_now_pence": rounded_pence(recommendation.get("saving_vs_now_pence")) if recommendation_ready else None,
            "energy_kwh": recommendation.get("energy_kwh"),
            "energy_kwh_per_minute": recommendation.get("energy_kwh_per_minute"),
            **result.get("forecast_models", {}).get(recommendation.get("program"), {}),
            "confidence": recommendation.get("confidence"),
            "ready_to_start": recommendation_ready_to_start,
            "window_active": window_active,
            "cycle_running": cycle_running,
            "blocked_by_active_capture": cycle_running and recommendation_ready,
            "active_cycle_start": active_cycle_start,
            "negative_price_run": recommendation.get("negative_price_run"),
            "cooldown_bypassed_for_negative_price": recommendation.get(
                "cooldown_bypassed_for_negative_price",
                False,
            ),
            "power_hungry_window_fits_negative_price": recommendation.get("power_hungry_window_fits_negative_price"),
            "power_hungry_window_reason": recommendation.get("power_hungry_window_reason"),
            "negative_window_start": recommendation.get("negative_window_start"),
            "negative_window_end": recommendation.get("negative_window_end"),
            "negative_window_runs": recommendation.get("negative_window_runs"),
            "maximum_runs_per_window": recommendation.get("maximum_runs_per_window"),
            "is_overnight_start": recommendation.get("is_overnight_start"),
            "is_daytime_start": recommendation.get("is_daytime_start"),
            "decision_policy": result.get("decision_policy"),
            "program_options": [] if result.get("blocked_window_source_ready") is False else with_models(
                recommendation.get("program_options", [])
            ),
            "display_program_options": with_models(recommendation.get(
                "display_program_options", recommendation.get("program_options", [])
            )),
        }
        if (recommendation_status == "ready" and recommendation_ready
                and intent in ("overnight", "negative_price") and "tariff_evidence" in recommendation):
            attributes["tariff_evidence"] = recommendation["tariff_evidence"]
        publish_entity(token, f"{prefix}_{intent}_recommendation", state or "not_ready", attributes)
        if intent in {"overnight", "negative_price"}:
            publish_entity(
                token,
                f"{prefix}_{intent}_window_active",
                "on" if window_active else "off",
                {
                    "friendly_name": f"{name} {intent.title()} Window Active",
                    "icon": "mdi:calendar-clock",
                    "device_class": "occupancy",
                    "program": recommendation.get("program"),
                    "start": recommendation.get("start"),
                    "finish": recommendation.get("finish"),
                    "window_active": window_active,
                    **common,
                },
            )
    forecast_costs = [
        float(row["cost_pence"]) for row in cost_forecast
        if row.get("cost_pence") is not None
    ]
    forecast_attributes = {
        "friendly_name": f"{name} Cost Forecast",
        "icon": "mdi:chart-line",
        "unit_of_measurement": "p",
        **common,
        "forecast_hours": result.get("forecast_hours") if ready else None,
        "forecast_interval_minutes": result.get("forecast_interval_minutes") if ready else None,
        "forecast_points": len(published_cost_forecast),
        "forecast_total_points": forecast_total_points,
        "forecast_stride": forecast_stride,
        "forecast_truncated": forecast_stride > 1,
        "forecast_publishing": publish_cost_forecast,
        "forecast_format": "program, start, finish, cost_pence, energy_kwh, confidence, is_overnight_start, is_daytime_start",
    }
    if publish_diagnostics:
        forecast_attributes["forecast_diagnostics"] = result.get("forecast_diagnostics", []) if ready else []
    if publish_cost_forecast:
        forecast_attributes["forecast"] = published_cost_forecast
    publish_entity(
        token,
        f"{prefix}_cost_forecast",
        rounded_pence(min(float(row["cost_pence"]) for row in published_cost_forecast if row.get("cost_pence") is not None)) if published_cost_forecast and publish_cost_forecast else "unknown",
        forecast_attributes,
    )


def publish_schedule_entities(token: str, prefix: str, name: str, advice: dict) -> None:
    common = {
        "program": advice.get("program"),
        "recommended_start": advice.get("recommended_start"),
        "seconds_until_start": advice.get("seconds_until_start"),
        "good_to_start": advice.get("good_to_start"),
        "automation_ready": advice.get("automation_ready"),
        "blocked_window_source_ready": advice.get("blocked_window_source_ready", True),
        "automatic_block_reason": advice.get("automatic_block_reason"),
        "reason": advice.get("reason"),
        "confidence": advice.get("confidence"),
        "confidence_threshold": advice.get("confidence_threshold"),
        "start_tolerance_minutes": advice.get("start_tolerance_minutes"),
        "estimated_cost_pence": advice.get("estimated_cost_pence"),
        "cost_if_started_now_pence": advice.get("cost_if_started_now_pence"),
        "potential_saving_pence": advice.get("potential_saving_pence"),
        "negative_price_run": advice.get("negative_price_run"),
        "recommended_finish": advice.get("recommended_finish"),
        "schedule_strategy": advice.get("schedule_strategy"),
        "equivalent_cost_tolerance_pence": advice.get("equivalent_cost_tolerance_pence"),
        "window_preference": advice.get("window_preference"),
        "is_overnight_start": advice.get("is_overnight_start"),
        "is_daytime_start": advice.get("is_daytime_start"),
        "overnight_window": advice.get("overnight_window"),
        "constraints": advice.get("constraints"),
    }
    publish_entity(token, f"{prefix}_schedule_status", advice.get("status", "not_ready"), {
        "friendly_name": f"{name} Schedule Status",
        "icon": "mdi:calendar-clock",
        **common,
    })
    publish_entity(token, f"{prefix}_recommended_start", advice.get("recommended_start", "unknown"), {
        "friendly_name": f"{name} Recommended Start",
        "device_class": "timestamp",
        "icon": "mdi:clock-start",
        **common,
    })
    publish_entity(token, f"{prefix}_recommended_finish", advice.get("recommended_finish") or "unknown", {
        "friendly_name": f"{name} Recommended Finish",
        "device_class": "timestamp",
        "icon": "mdi:clock-end",
        **common,
    })
    estimated_cost = advice.get("estimated_cost_pence")
    try:
        estimated_cost_state = round(float(estimated_cost), 2)
    except (TypeError, ValueError):
        estimated_cost_state = "unknown"
    publish_entity(token, f"{prefix}_estimated_scheduled_cost", estimated_cost_state, {
        "friendly_name": f"{name} Estimated Scheduled Cost",
        "unit_of_measurement": "p",
        "icon": "mdi:cash-fast",
        **common,
    })
    publish_entity(token, f"{prefix}_good_to_start", "on" if advice.get("good_to_start") else "off", {
        "friendly_name": f"{name} Good To Start",
        "device_class": "running",
        "icon": "mdi:play-circle",
        **common,
    })


def publish_execution_entities(token: str, prefix: str, name: str, instance_id: str) -> None:
    helper_prefix = f"load_optimizer_{instance_id}"
    snapshot = render_template(token, """
{% set helper_prefix = 'load_optimizer_""" + instance_id.replace("'", "\\'") + """' %}
{% set connected_entity = states('input_text.' ~ helper_prefix ~ '_bosch_connected_sensor') %}
{% set door_entity = states('input_text.' ~ helper_prefix ~ '_bosch_door_sensor') %}
{% set remote_control_entity = states('input_text.' ~ helper_prefix ~ '_bosch_remote_control_sensor') %}
{% set remote_start_entity = states('input_text.' ~ helper_prefix ~ '_bosch_remote_start_sensor') %}
{% set operation_entity = states('input_text.' ~ helper_prefix ~ '_bosch_operation_state_sensor') %}
{% set selected_program_entity = states('input_text.' ~ helper_prefix ~ '_bosch_selected_program_sensor') %}
{% set power_state_entity = states('input_text.' ~ helper_prefix ~ '_bosch_power_state_sensor') %}
{{ {
  'status': states('input_text.' ~ helper_prefix ~ '_start_attempt_status'),
  'message': states('input_text.' ~ helper_prefix ~ '_start_attempt_message'),
  'result': states('input_text.' ~ helper_prefix ~ '_last_start_result'),
  'failure_reason': states('input_text.' ~ helper_prefix ~ '_last_start_failure_reason'),
  'reason_code': states('input_text.' ~ helper_prefix ~ '_last_start_reason_code'),
  'reason_detail': states('input_text.' ~ helper_prefix ~ '_last_start_reason_detail'),
  'decision_snapshot': states('input_text.' ~ helper_prefix ~ '_last_start_decision_snapshot'),
  'execution_event': states('input_text.' ~ helper_prefix ~ '_last_execution_event'),
  'program': states('input_text.' ~ helper_prefix ~ '_last_start_program'),
  'attempt': states('input_datetime.' ~ helper_prefix ~ '_last_start_attempt'),
  'mode': states('input_text.' ~ helper_prefix ~ '_last_start_mode'),
  'program_key': states('input_text.' ~ helper_prefix ~ '_last_start_program_key'),
  'selected_program_state': states('input_text.' ~ helper_prefix ~ '_last_start_selected_program'),
  'operation_state': states('input_text.' ~ helper_prefix ~ '_last_start_operation_state'),
  'readiness': states('input_text.' ~ helper_prefix ~ '_last_start_readiness'),
  'remote_blocked_programs': states('input_text.' ~ helper_prefix ~ '_remote_start_blocked_programs'),
  'bosch_connected_entity': connected_entity,
  'bosch_connected_state': states(connected_entity),
  'bosch_door_entity': door_entity,
  'bosch_door_state': states(door_entity),
  'bosch_remote_control_entity': remote_control_entity,
  'bosch_remote_control_state': states(remote_control_entity),
  'bosch_remote_start_entity': remote_start_entity,
  'bosch_remote_start_state': states(remote_start_entity),
  'bosch_operation_entity': operation_entity,
  'bosch_operation_state': states(operation_entity),
  'bosch_selected_program_entity': selected_program_entity,
  'bosch_selected_program_state_current': states(selected_program_entity),
  'bosch_power_state_entity': power_state_entity,
  'bosch_power_state': states(power_state_entity),
  'cycle_state': states('sensor.' ~ helper_prefix ~ '_cycle_state')
} | to_json }}
""")
    if not isinstance(snapshot, dict):
        snapshot = {}

    def text_value(key: str) -> str | None:
        value = str(snapshot.get(key) or "").strip()
        if value in {"", "unknown", "unavailable", "none", "None"}:
            return None
        return value

    status = text_value("status") or "not_configured"
    cycle_state = text_value("cycle_state") or "idle"
    message = text_value("message")
    result = text_value("result")
    failure_reason = text_value("failure_reason")
    reason_code = text_value("reason_code")
    reason_detail = text_value("reason_detail")
    decision_snapshot = text_value("decision_snapshot")
    execution_event = text_value("execution_event")
    program = text_value("program")
    mode = text_value("mode")
    program_key = text_value("program_key")
    selected_program_state = text_value("selected_program_state")
    operation_state = text_value("operation_state")
    readiness = text_value("readiness")
    remote_blocked_programs = [
        item.strip()
        for item in (text_value("remote_blocked_programs") or "").split(",")
        if item.strip()
    ]
    attempt_at = datetime_from_entity_state({"state": text_value("attempt")})
    attempt_value = attempt_at.isoformat() if attempt_at else "unknown"
    common = {
        "status_helper": f"input_text.{helper_prefix}_start_attempt_status",
        "message_helper": f"input_text.{helper_prefix}_start_attempt_message",
        "last_result_helper": f"input_text.{helper_prefix}_last_start_result",
        "last_failure_helper": f"input_text.{helper_prefix}_last_start_failure_reason",
        "last_program_helper": f"input_text.{helper_prefix}_last_start_program",
        "last_attempt_helper": f"input_datetime.{helper_prefix}_last_start_attempt",
        "last_start_attempt": attempt_value if attempt_at else None,
        "last_start_program": program,
        "last_start_result": result,
        "last_start_failure_reason": failure_reason,
        "last_start_reason_code": reason_code,
        "last_start_reason_detail": reason_detail,
        "last_start_decision_snapshot": decision_snapshot,
        "last_execution_event": execution_event,
        "last_start_mode": mode,
        "last_start_program_key": program_key,
        "last_start_selected_program": selected_program_state,
        "last_start_operation_state": operation_state,
        "last_start_readiness": readiness,
        "remote_start_blocked_programs": remote_blocked_programs,
        "bosch_connected_entity": text_value("bosch_connected_entity"),
        "bosch_connected_state": text_value("bosch_connected_state"),
        "bosch_door_entity": text_value("bosch_door_entity"),
        "bosch_door_state": text_value("bosch_door_state"),
        "bosch_remote_control_entity": text_value("bosch_remote_control_entity"),
        "bosch_remote_control_state": text_value("bosch_remote_control_state"),
        "bosch_remote_start_entity": text_value("bosch_remote_start_entity"),
        "bosch_remote_start_state": text_value("bosch_remote_start_state"),
        "bosch_operation_entity": text_value("bosch_operation_entity"),
        "bosch_operation_state": text_value("bosch_operation_state"),
        "bosch_selected_program_entity": text_value("bosch_selected_program_entity"),
        "bosch_selected_program_state_current": text_value("bosch_selected_program_state_current"),
        "bosch_power_state_entity": text_value("bosch_power_state_entity"),
        "bosch_power_state": text_value("bosch_power_state"),
        "message": message,
        "lifecycle": (
            "running" if cycle_state == "running" else
            "starting" if status in {"attempting", "pending", "commanding"} else
            "aborted" if status == "cancelled" or result == "cancelled" else
            "blocked" if status == "blocked" or result == "blocked" else
            "expired" if status == "expired" or result == "expired" else
            "failed" if status == "failed" or result == "failed" else
            "completed" if result in {"confirmed", "completed"} and cycle_state != "running" else
            "ready"
        ),
    }
    publish_entity(token, f"{prefix}_execution_status", status, {
        "friendly_name": f"{name} Execution Status",
        "icon": "mdi:play-network",
        **common,
    })
    publish_entity(token, f"{prefix}_execution_lifecycle", common["lifecycle"], {
        "friendly_name": f"{name} Execution Lifecycle",
        "icon": "mdi:progress-clock",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_attempt", attempt_value, {
        "friendly_name": f"{name} Last Start Attempt",
        "device_class": "timestamp",
        "icon": "mdi:clock-play",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_program", program or "unknown", {
        "friendly_name": f"{name} Last Start Program",
        "icon": "mdi:format-list-bulleted",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_result", result or "unknown", {
        "friendly_name": f"{name} Last Start Result",
        "icon": "mdi:check-decagram",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_failure_reason", failure_reason or "none", {
        "friendly_name": f"{name} Last Start Failure Reason",
        "icon": "mdi:alert-circle",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_reason_code", reason_code or "none", {
        "friendly_name": f"{name} Last Start Reason Code",
        "icon": "mdi:code-tags",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_reason_detail", reason_detail or "none", {
        "friendly_name": f"{name} Last Start Reason Detail",
        "icon": "mdi:text-box-search-outline",
        **common,
    })
    publish_entity(token, f"{prefix}_last_start_decision_snapshot", decision_snapshot or "none", {
        "friendly_name": f"{name} Last Start Decision Snapshot",
        "icon": "mdi:source-branch-check",
        **common,
    })
    publish_entity(token, f"{prefix}_remote_start_blocked_programs", len(remote_blocked_programs), {
        "friendly_name": f"{name} Remote Start Blocked Programs",
        "icon": "mdi:playlist-remove",
        "blocked_programs": remote_blocked_programs,
        **common,
    })


def remote_start_blocked_programs(
    token: str, instance_id: str, *, state_reader: Callable[[str], dict | None] | None = None,
) -> list[str]:
    helper = f"input_text.load_optimizer_{instance_id}_remote_start_blocked_programs"
    state = (state_reader(helper) if state_reader else source_state(token, helper)) or {}
    raw = str(state.get("state") or "").strip()
    if raw in {"", "unknown", "unavailable", "none", "None"}:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def publish_program_capabilities(
    token: str,
    prefix: str,
    name: str,
    summaries: list[dict],
    policies: list[dict],
    blocked_programs: list[str],
) -> None:
    policy_by_program = {policy["program"]: policy for policy in policies}
    blocked = set(blocked_programs)
    capabilities = []
    auto_startable = 0
    for summary in sorted(summaries, key=lambda item: str(item.get("program", ""))):
        program = summary.get("program")
        policy = policy_by_program.get(program, default_program_policy(program))
        learned = int(summary.get("runs") or 0) > 0
        remote_blocked = program in blocked
        can_recommend = bool(
            learned
            and policy.get("enabled")
            and policy.get("allow_normal_recommendation")
            and not remote_blocked
        )
        can_negative_price = bool(
            learned
            and policy.get("enabled")
            and policy.get("allow_negative_price_run")
            and not remote_blocked
        )
        can_auto_start = can_recommend or can_negative_price
        if can_auto_start:
            auto_startable += 1
        capabilities.append({
            "program": program,
            "runs": summary.get("runs", 0),
            "confidence": summary.get("confidence", 0),
            "classification": policy.get("classification"),
            "enabled": policy.get("enabled"),
            "allow_normal_recommendation": policy.get("allow_normal_recommendation"),
            "allow_negative_price_run": policy.get("allow_negative_price_run"),
            "remote_start_status": "blocked_by_last_failure" if remote_blocked else "available",
            "can_recommend": can_recommend,
            "can_negative_price": can_negative_price,
            "can_auto_start": can_auto_start,
        })
    publish_entity(token, f"{prefix}_program_capabilities", auto_startable, {
        "friendly_name": f"{name} Program Capabilities",
        "icon": "mdi:shield-check",
        "auto_startable_programs": auto_startable,
        "remote_start_blocked_programs": blocked_programs,
        "programs": capabilities,
    })


def update_instance(token: str, database: dict, config: dict, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    instance_id = str(config.get("instance_id", "1"))
    instance = database.setdefault("instances", {}).setdefault(instance_id, {})
    repair_unidentified_last_capture(instance, config, now)
    prefix = f"sensor.load_optimizer_{instance_id}"
    name = config["name"]
    configured = bool(config["power_sensor"])

    # Publish the lifecycle entities before reading the configured source
    # entities. A temporarily unavailable source must not leave HA with an
    # `unknown` optimizer/cycle state: those entities are safety gates for
    # pending automatic plans and must survive a partial source failure.
    cycle_state = "running" if instance.get("cycle_start") else "idle"
    publish_entity(token, f"{prefix}_status", (
        "configuration_required" if not configured else
        "capturing" if instance.get("cycle_start") else "ready"
    ), {
        "friendly_name": f"{name} Optimizer Status", "icon": "mdi:progress-wrench",
        "power_sensor": config["power_sensor"] or None, "energy_sensor": config["energy_sensor"] or None,
        "health_status": "configured" if configured else "configuration_required",
        "cycle_state": cycle_state,
    })
    publish_entity(token, f"{prefix}_cycle_state", cycle_state, {
        "friendly_name": f"{name} Cycle State", "icon": "mdi:dishwasher" if "dishwasher" in name.lower() else "mdi:lightning-bolt",
        "source_state": None,
    })

    power_entity = source_state(token, config["power_sensor"])
    energy_entity = source_state(token, config["energy_sensor"])
    program_entity = source_state(token, config["program_sensor"])
    device_state_entity = source_state(token, config["state_sensor"])
    if not config["state_sensor"] and instance_id == "1":
        operation_helper = source_state(token, "input_text.load_optimizer_1_bosch_operation_state_sensor")
        operation_entity_id = str((operation_helper or {}).get("state") or "")
        if operation_entity_id.startswith("sensor."):
            device_state_entity = source_state(token, operation_entity_id)
    power = numeric_state(power_entity)
    energy = numeric_state(energy_entity)
    if power is not None and power < 0:
        power = None
    if energy is not None and energy < 0:
        energy = None
    energy_source_status = (
        "not_configured" if not config["energy_sensor"] else
        "unavailable" if energy is None else "available"
    )
    operation_state_finished = operation_state_indicates_cycle_complete(device_state_entity)
    delayed_start = str((device_state_entity or {}).get("state") or "").strip().casefold() in {
        "delayedstart", "delayed_start", "bsh.common.enumtype.operationstate.delayedstart",
    }
    publish_entity(token, f"{prefix}_power", power if power is not None else "unavailable", {
        "friendly_name": f"{name} Power", "device_class": "power", "unit_of_measurement": "W",
        "state_class": "measurement", "source_entity": config["power_sensor"] or None,
    })
    publish_entity(token, f"{prefix}_energy", energy if energy is not None else "unavailable", {
        "friendly_name": f"{name} Energy", "device_class": "energy", "unit_of_measurement": "kWh",
        "state_class": "total_increasing", "source_entity": config["energy_sensor"] or None,
    })
    program = normalise_program(program_entity["state"] if program_entity else None)
    publish_entity(token, f"{prefix}_program", program, {
        "friendly_name": f"{name} Program", "icon": "mdi:format-list-bulleted", "source_entity": config["program_sensor"] or None,
    })

    if instance.get("cycle_start"):
        identity = confirmed_capture_program(config, instance["cycle_start"], now)
        if program != "unknown":
            if instance.get("program") and instance["program"] != program:
                instance["capture_program_conflict"] = True
            instance["program"] = program
            instance["capture_program_identity"] = {"source": "active_program_sensor", "program": program}
        elif not instance.get("program") and identity:
            instance["program"] = identity["program"]
            instance["capture_program_identity"] = identity

    if power is None and instance.get("cycle_start"):
        if not instance.get("capture_power_gap"):
            EVENTS.warning("LO-CYCLE-SOURCE-GAP", "Power readings missing; capture retained but excluded from learning", instance_id=instance_id)
        instance["capture_power_gap"] = True
        instance.setdefault("power_source_missing_since", now.isoformat())
        instance["below_threshold"] = 0
        instance.pop("finish_candidate", None)
    elif power is not None:
        instance.pop("power_source_missing_since", None)

    if delayed_start and instance.get("cycle_start"):
        instance["last_discarded_cycle"] = {
            "program": instance.get("program") or program, "start": instance["cycle_start"],
            "finish": now.isoformat(), "exclusion_reason": "delayed_start_not_washing",
        }
        for key in ("cycle_start", "option_evidence", "capture_epoch", "capture_rates", "capture_pence", "start_energy", "peak_power", "samples", "profile", "below_threshold",
                    "finish_candidate", "program", "capture_interrupted", "capture_interrupted_at",
                    "capture_power_gap", "power_source_missing_since", "capture_program_options", "capture_program_options_changed", "capture_program_identity", "capture_program_conflict"):
            instance.pop(key, None)
    active = power is not None and power >= config["active_power_threshold"] and not delayed_start
    if active and not operation_state_finished:
        if not instance.get("cycle_start"):
            instance.update(cycle_start=now.isoformat(), capture_epoch=now.timestamp(), start_energy=energy, peak_power=power, samples=0, profile=[], below_threshold=0,
                            capture_program_options=program_options(program_entity))
            instance["option_evidence"] = {"start": dict(config.get("observed_options") or {})}
            EVENTS.info("LO-CYCLE-START", "Cycle capture started", instance_id=instance_id, instance_name=name, power_w=power, program=program)
        evidence = instance.get("option_evidence")
        if evidence is not None and evidence["start"] != (config.get("observed_options") or {}):
            evidence["changed_or_unavailable"] = True
        observed_options = program_options(program_entity)
        previous_options = instance.get("capture_program_options", {"status": "not_exposed", "values": {}})
        if previous_options["status"] == "not_exposed" and observed_options["status"] == "observed":
            instance["capture_program_options"] = observed_options
        elif observed_options != previous_options:
            instance["capture_program_options_changed"] = True
        start = datetime.fromisoformat(instance["cycle_start"])
        instance.setdefault("profile", []).append(profile_sample(start, now, power, energy))
        advance_cost(instance)
        instance["samples"] = len(instance["profile"])
        instance["peak_power"] = max(float(instance.get("peak_power", 0)), power)
        instance["below_threshold"] = 0
        instance.pop("finish_candidate", None)
    elif instance.get("cycle_start") and (power is not None or operation_state_finished):
        start = datetime.fromisoformat(instance["cycle_start"])
        if power is not None:
            instance.setdefault("profile", []).append(profile_sample(start, now, power, energy))
            advance_cost(instance)
        instance["samples"] = len(instance["profile"])
        instance["below_threshold"] = (
            config["finish_delay"] if operation_state_finished
            else int(instance.get("below_threshold", 0)) + 1
        )
        if not instance.get("finish_candidate"):
            instance["finish_candidate"] = {
                "time": now.isoformat(),
                "energy": energy,
                "profile_length": len(instance["profile"]),
                "electricity_cost_pence": instance.get("capture_pence"),
            }
        if instance["below_threshold"] >= config["finish_delay"]:
            finish_candidate = instance["finish_candidate"]
            finish = datetime.fromisoformat(finish_candidate["time"])
            finish_energy = finish_candidate.get("energy")
            completed_profile = instance["profile"][:finish_candidate["profile_length"]]
            profile_energy = (
                None if instance.get("capture_power_gap") else profile_energy_kwh(completed_profile)
            )
            sensor_energy, counter_status = cycle_counter_delta(
                start, finish, instance.get("start_energy"), finish_energy, completed_profile,
                configured_timezone(config.get("window_timezone") or config.get("tariff_timezone"), "Europe/London"),
            )
            energy_kwh = profile_energy if profile_energy is not None else sensor_energy
            energy_source = None
            if profile_energy is not None:
                energy_source = "power_profile"
            elif sensor_energy is not None:
                energy_source = "energy_sensor_delta"
            if instance.get("capture_power_gap"):
                energy_kwh, energy_source = None, "incomplete_power_profile"
            last = {
                "program": instance.get("program") or (program if config.get("program_sensor") else "Default"),
                "program_identity": instance.get("capture_program_identity"),
                "program_identity_conflict": bool(instance.get("capture_program_conflict")),
                "start": instance["cycle_start"],
                "program_options": instance.get("capture_program_options", {"status": "not_exposed", "values": {}}),
                "program_options_changed": bool(instance.get("capture_program_options_changed")),
                "option_evidence": instance.get("option_evidence", {}),
                "runtime_minutes": round((finish - start).total_seconds() / 60, 1),
                "energy_kwh": energy_kwh,
                "energy_source": energy_source,
                "power_source_gap": bool(instance.get("capture_power_gap")),
                "energy_sensor_delta_kwh": sensor_energy,
                "energy_sensor_status": counter_status if config["energy_sensor"] else "not_configured",
                "peak_power": instance.get("peak_power", 0),
                "sample_count": len(completed_profile),
                "power_profile": completed_profile,
                "electricity_cost_pence": (
                    finish_candidate.get("electricity_cost_pence")
                    if energy_source == "power_profile" and not instance.get("capture_interrupted")
                    else None
                ),
                "finish": finish.isoformat(),
                "completion_signal": "bosch_operation_ready" if operation_state_finished else "power_below_threshold",
            }
            if instance.get("capture_interrupted"):
                last["learning_excluded"] = True
                last["exclusion_reason"] = "app_restarted_during_cycle"
                instance["last_discarded_cycle"] = last
                EVENTS.warning("LO-CYCLE-DISCARDED", "Cycle excluded because the app restarted during capture", instance_id=instance_id, program=last.get("program"), runtime_minutes=last.get("runtime_minutes"))
            elif quality_issue := cycle_quality_issue(config, last):
                last["learning_excluded"] = True
                last["exclusion_reason"] = quality_issue
                instance["last_discarded_cycle"] = last
                excluded = instance.setdefault("quality_excluded_cycles", [])
                excluded.append({
                    "program": normalise_program(last.get("program")),
                    "finish": last.get("finish"),
                    "runtime_minutes": last.get("runtime_minutes"),
                    "energy_kwh": last.get("energy_kwh"),
                    "peak_power_w": last.get("peak_power"),
                    "sample_count": last.get("sample_count"),
                    "energy_source": last.get("energy_source"),
                    "learning_excluded": True,
                    "exclusion_reason": quality_issue,
                })
                del excluded[:-20]
                EVENTS.warning("LO-CYCLE-DISCARDED", "Cycle excluded by learning quality checks", instance_id=instance_id, program=last.get("program"), reason=quality_issue, sample_count=last.get("sample_count"))
            else:
                instance["last_cycle"] = last
                update_program_model(instance, last)
                instance["runs"] = int(instance.get("runs", 0)) + 1
                EVENTS.info("LO-CYCLE-COMPLETE", "Cycle learned successfully", instance_id=instance_id, program=last.get("program"), runtime_minutes=last.get("runtime_minutes"), energy_kwh=last.get("energy_kwh"), total_runs=instance["runs"])
            matched = confirmed_capture_program(config, last["start"], now)
            snapshot = (config.get("program_execution_evidence") or {}).get("snapshot") if matched else None
            cycle_monitor.record(instance, last, snapshot, APP_VERSION)
            for key in ("cycle_start", "option_evidence", "capture_epoch", "capture_rates", "capture_pence", "start_energy", "peak_power", "samples", "profile", "below_threshold", "finish_candidate", "program", "capture_interrupted", "capture_interrupted_at", "capture_power_gap", "power_source_missing_since", "capture_program_options", "capture_program_options_changed", "capture_program_identity", "capture_program_conflict"):
                instance.pop(key, None)
    if instance.get("cycle_start") and program != "unknown":
        instance["program"] = program
        instance["capture_program_identity"] = {"source": "active_program_sensor", "program": program}

    cycle_state = "running" if instance.get("cycle_start") else "scheduled" if delayed_start else "idle"
    missing_since = datetime_from_value(instance.get("power_source_missing_since"))
    outage_minutes = round((now - missing_since).total_seconds() / 60, 1) if missing_since else None
    publish_entity(token, f"{prefix}_status", (
        "configuration_required" if not configured else "source_unavailable" if power is None
        else "capturing" if instance.get("cycle_start") else "ready"
    ), {
        "friendly_name": f"{name} Optimizer Status", "icon": "mdi:progress-wrench",
        "power_sensor": config["power_sensor"] or None, "energy_sensor": config["energy_sensor"] or None,
        "health_status": "configuration_required" if not configured else "power_source_unavailable" if power is None else "configured",
        "forecast_accuracy": cycle_monitor.summary(instance.get("forecast_totals", {})),
        "energy_source_status": energy_source_status,
        "cycle_state": cycle_state,
        "capture_learning_excluded": bool(instance.get("capture_power_gap")),
        "power_source_outage_minutes": outage_minutes,
        "attention_required": outage_minutes is not None and outage_minutes >= 30,
    })
    publish_entity(token, f"{prefix}_cycle_state", cycle_state, {
        "friendly_name": f"{name} Cycle State", "icon": "mdi:dishwasher" if "dishwasher" in name.lower() else "mdi:lightning-bolt",
        "capture_started_at": instance.get("cycle_start"),
        "source_state": device_state_entity["state"] if device_state_entity else None,
    })
    publish_entity(token, f"{prefix}_sample_count", instance.get("samples", instance.get("last_cycle", {}).get("sample_count", 0)), {
        "friendly_name": f"{name} Cycle Samples", "state_class": "measurement", "icon": "mdi:counter",
    })
    publish_entity(token, f"{prefix}_peak_power", instance.get("peak_power", instance.get("last_cycle", {}).get("peak_power", 0)), {
        "friendly_name": f"{name} Peak Power", "device_class": "power", "unit_of_measurement": "W", "state_class": "measurement",
    })
    last = instance.get("last_cycle", {})
    models = instance.get("program_models", {})
    policies = resolve_program_policies(models, config.get("program_policies", []))
    policy_defaults = default_program_policy("program")
    policy_defaults.pop("program")
    publish_entity(token, f"{prefix}_program_policies", len(policies), {
        "friendly_name": f"{name} Program Policies",
        "icon": "mdi:shield-check",
        "policies": policies,
        "classifications": sorted(PROGRAM_CLASSIFICATIONS),
        "optional_field_defaults": policy_defaults,
    })
    catalogue = program_catalogue(models, policies)
    publish_entity(token, f"{prefix}_program_catalogue", len(catalogue), {
        "friendly_name": f"{name} Program Catalogue",
        "icon": "mdi:format-list-checks",
        "programs": catalogue,
        "statuses": sorted({item["status"] for item in catalogue}),
        "status_meanings": {
            "learned_configured": "Program has learned run data and an explicit policy.",
            "learned_unconfigured": "Program has been observed but has no explicit policy.",
            "configured_unlearned": "Program is configured in policy but has no learned runs yet.",
        },
    })
    discovered = [item for item in catalogue if item["status"] == "learned_unconfigured"]
    publish_entity(token, f"{prefix}_discovered_programs", len(discovered), {
        "friendly_name": f"{name} Discovered Programs",
        "icon": "mdi:alert-decagram",
        "programs": discovered,
        "message": (
            "Review newly observed programs and add explicit program policies."
            if discovered else
            "No newly observed unconfigured programs."
        ),
    })
    summaries = [program_summary(program_name, model) for program_name, model in sorted(models.items())]
    blocked_remote_start_programs = remote_start_blocked_programs(token, instance_id)
    tariff_entities = config.get("tariff_entities", [])
    manual_window = special_price_window(
        token,
        timezone_name=config.get("tariff_timezone", "Europe/London"),
        reference_utc=now,
    )
    manual_window_public = {
        key: value for key, value in manual_window.items()
        if key not in {"start_datetime", "end_datetime"}
    }
    cost_result = {
        "status": "tariff_not_configured",
        "tariff_entity": config.get("tariff_entity"),
        "tariff_entities": tariff_entities,
        "special_price_window": manual_window_public,
    }
    blocked_window_entity = config.get("blocked_window_entity", "")
    window_end = planning_window_end(config, instance, now)
    blocked_windows, blocked_window_diagnostic = blocked_windows_from_entity(
        token, blocked_window_entity, start=now.astimezone(timezone.utc), end=window_end,
        naive_timezone=config.get("window_timezone", config.get("tariff_timezone", "Europe/London")),
    ) if blocked_window_entity else ([], None)
    published_tariff_invalid = False
    instance.pop("capture_rates", None)
    if tariff_entities:
        earliest_start_entity = config.get("schedule_earliest_start_entity")
        latest_finish_entity = config.get("schedule_latest_finish_entity")
        schedule_timezone = config.get("tariff_timezone", "Europe/London")
        constraint_values = schedule_constraints(config, now, lambda entity: source_state(token, entity))
        earliest_start_utc = constraint_values["earliest_start_utc"]
        latest_finish_utc = constraint_values["latest_finish_utc"]
        tariff_states = []
        missing_entities = []
        for entity_id in tariff_entities:
            tariff_state = tariff_state_from_entity(token, entity_id)
            if tariff_state is None:
                missing_entities.append(entity_id)
            else:
                tariff_states.append(tariff_state)
        if constraint_values["unreadable"]:
            cost_result = {
                "status": "schedule_constraint_unavailable",
                "reason": "A configured start/finish constraint could not be read.",
                "unreadable_constraints": constraint_values["unreadable"],
            }
        elif missing_entities:
            cost_result = {
                "status": "tariff_unavailable",
                "tariff_entity": ", ".join(tariff_entities),
                "tariff_entities": tariff_entities,
                "reason": f"Home Assistant tariff entities could not be read: {', '.join(missing_entities)}",
                "special_price_window": manual_window_public,
            }
        else:
            tariff_diagnostics = [tariff_entity_diagnostic(state) for state in tariff_states]
            try:
                periods = []
                tariff_parse_errors = []
                for tariff_state in tariff_states:
                    try:
                        periods.extend(tariff_periods_from_entity(
                            tariff_state,
                            reference_utc=now,
                            timezone_name=config["tariff_timezone"],
                            price_unit=config["tariff_price_unit"],
                        ))
                    except (TypeError, ValueError) as error:
                        published_tariff_invalid |= not isinstance(error, TariffDataUnavailable)
                        tariff_parse_errors.append({
                            "entity_id": tariff_state.get("entity_id"),
                            "reason": str(error),
                        })
                if not periods:
                    raise ValueError("No configured tariff entity produced a supported future-rate attribute")
                periods = normalize_tariff_periods(periods)
                free_entity = config.get("free_window_entity", "")
                chart_start, chart_end = price_chart_bounds(now, config["tariff_timezone"])
                chart_windows, _ = free_windows_from_entity(
                    token, free_entity, start=chart_start, end=chart_end,
                ) if free_entity else ([], {})
                chart_periods = overlay_free_windows(periods, chart_windows)
                free_windows, free_diagnostic = free_windows_from_entity(
                    token, free_entity, start=now.astimezone(timezone.utc), end=window_end,
                ) if free_entity else ([], {"readable": True, "windows": 0})
                periods = overlay_free_windows(periods, free_windows)
                if manual_window["applied"]:
                    chart_periods = overlay_price_window(
                        chart_periods,
                        start=manual_window["start_datetime"],
                        end=manual_window["end_datetime"],
                        price_p_per_kwh=manual_window["price_p_per_kwh"],
                        label=manual_window["label"],
                    )
                    periods = overlay_price_window(
                        periods,
                        start=manual_window["start_datetime"],
                        end=manual_window["end_datetime"],
                        price_p_per_kwh=manual_window["price_p_per_kwh"],
                        label=manual_window["label"],
                    )
                periods.sort(key=lambda period: period["start"])
                if (instance.get("cycle_start") and instance.get("profile")
                        and instance.get("capture_epoch") is not None
                        and not published_tariff_invalid and free_diagnostic.get("readable")
                        and manual_window.get("status") != "invalid"):
                    remember_rates(instance, periods)
                current_period = current_tariff_period(periods, now)
                current_price_p_per_kwh = (
                    current_period.get("price_p_per_kwh")
                    if current_period
                    else None
                )
                green_window_entity = config.get("green_window_entity", "")
                green_windows, green_window_diagnostic = green_windows_from_entity(
                    token,
                    green_window_entity,
                    start=now.astimezone(timezone.utc),
                    end=window_end,
                ) if green_window_entity else ([], None)
                cost_result = recommend_cycle(
                    summaries,
                    policies,
                    periods,
                    reference_utc=now,
                    search_hours=config["cost_search_hours"],
                    candidate_interval_minutes=config["cost_candidate_interval"],
                    schedule_strategy=config.get("schedule_strategy", "cheapest_absolute"),
                    equivalent_cost_tolerance_pence=config.get("schedule_equivalent_cost_tolerance_pence", 0),
                    preference_weight_pence=config.get("schedule_preference_weight_pence", 0.1),
                    window_preference=config.get("schedule_window_preference", "any"),
                    overnight_start=config.get("schedule_overnight_start", "21:00"),
                    overnight_end=config.get("schedule_overnight_end", "07:00"),
                    schedule_timezone=config.get("tariff_timezone", "Europe/London"),
                    earliest_start_utc=earliest_start_utc,
                    latest_finish_utc=latest_finish_utc,
                    forecast_hours=config.get("cost_forecast_hours", 12),
                    forecast_interval_minutes=config.get("cost_forecast_interval", 30),
                    green_windows=green_windows,
                    blocked_windows=blocked_windows,
                    excluded_programs=blocked_remote_start_programs,
                    overnight_window_utc=(
                        datetime_from_value(config["schedule_request_window_start"]),
                        datetime_from_value(config["schedule_request_window_end"]),
                    ) if config.get("schedule_request_window_start") and config.get("schedule_request_window_end") else None,
                )
                cost_result.update({
                    **price_chart_data(chart_periods, now=now, timezone_name=config["tariff_timezone"]),
                    "overnight_planning_coverage": overnight_planning_coverage(
                        config, summaries, policies, periods, now, earliest_start_utc, latest_finish_utc,
                    ),
                    "tariff_entity": ", ".join(tariff_entities),
                    "tariff_entities": tariff_entities,
                    "tariff_periods": len(periods),
                    "tariff_start": periods[0]["start"].isoformat(),
                    "tariff_end": periods[-1]["end"].isoformat(),
                    "current_price_p_per_kwh": current_price_p_per_kwh,
                    "current_price_start": current_period["start"].isoformat() if current_period else None,
                    "current_price_end": current_period["end"].isoformat() if current_period else None,
                    "tariff_diagnostics": tariff_diagnostics,
                    "tariff_parse_errors": tariff_parse_errors,
                    "schedule_earliest_start_entity": earliest_start_entity,
                    "schedule_latest_finish_entity": latest_finish_entity,
                    "green_window_entity": green_window_entity,
                    "free_window_entity": free_entity,
                    "free_window_diagnostic": free_diagnostic,
                    "free_window_count": len(free_windows),
                    "green_window_diagnostic": green_window_diagnostic,
                    "blocked_window_entity": blocked_window_entity,
                    "blocked_window_diagnostic": blocked_window_diagnostic,
                    "blocked_windows": [
                        {
                            "start": window["start"].isoformat(),
                            "end": window["end"].isoformat(),
                        }
                        for window in blocked_windows
                    ],
                    "remote_start_blocked_programs": blocked_remote_start_programs,
                    "special_price_window": manual_window_public,
                })
                if published_tariff_invalid:
                    cost_result["overnight_planning_coverage"].update(
                        complete=False, reason="published_tariff_invalid",
                    )
            except (TypeError, ValueError) as error:
                cost_result = {
                    "status": "tariff_invalid",
                    "tariff_entity": ", ".join(tariff_entities),
                    "tariff_entities": tariff_entities,
                    "tariff_diagnostics": tariff_diagnostics,
                    "reason": str(error),
                    "special_price_window": manual_window_public,
                }
    blocked_source_ready = not blocked_window_entity or bool(
        blocked_window_diagnostic and blocked_window_diagnostic.get("readable")
    )
    cost_result.update({
        "blocked_window_entity": blocked_window_entity,
        "blocked_window_diagnostic": blocked_window_diagnostic,
        "blocked_window_source_ready": blocked_source_ready,
        "automatic_block_reason": None if blocked_source_ready else "blocked_window_source_unavailable",
    })
    cost_result["observed_options"] = config.get("observed_options") or {}
    cost_result["forecast_models"] = {
        summary["program"]: cycle_monitor.model_evidence(summary) for summary in summaries
    }
    cost_result["commissioning"] = {
        "power": power is not None,
        "learned": any(row["learned"] for row in catalogue),
        "policy": any(row["learned"] and row["enabled"] and row["allow_normal_recommendation"]
                      for row in catalogue),
        "prices": bool(cost_result.get("tariff_periods")) and not published_tariff_invalid,
        "recommendation": cost_result.get("status") == "ready",
    }
    publish_cost_entities(
        token,
        prefix,
        name,
        cost_result,
        publish_diagnostics=config.get("publish_diagnostics", False),
        publish_cost_forecast=config.get("publish_cost_forecast", True),
        cycle_running=bool(instance.get("cycle_start")),
        active_cycle_start=instance.get("cycle_start"),
        reference_utc=now,
    )
    publish_schedule_entities(
        token,
        prefix,
        name,
        schedule_advice(
            cost_result,
            config,
            now,
            cycle_running=bool(instance.get("cycle_start")),
            active_cycle_start=instance.get("cycle_start"),
        ),
    )
    if instance_id == "1":
        publish_execution_entities(token, prefix, name, instance_id)
    publish_program_capabilities(token, prefix, name, summaries, policies, blocked_remote_start_programs)
    latest_program = normalise_program(last.get("program"))
    selected_program = latest_program if latest_program in models else (next(iter(sorted(models)), None))
    selected_summary = program_summary(selected_program, models[selected_program]) if selected_program else {}
    publish_entity(token, f"{prefix}_learned_programs", len(models), {
        "friendly_name": f"{name} Learned Programs",
        "icon": "mdi:database-check",
        "programs": [public_program_summary(summary) for summary in summaries],
    })
    publish_entity(token, f"{prefix}_program_model", selected_program or "none", {
        "friendly_name": f"{name} Program Model",
        "icon": "mdi:chart-bell-curve-cumulative",
        **selected_summary,
        "profile_format": ["progress_percent", "power_w"],
        "representative_profile": [
            [round(index * 100 / (len(selected_summary.get("representative_profile_w", [])) - 1), 1), power]
            for index, power in enumerate(selected_summary.get("representative_profile_w", []))
        ] if len(selected_summary.get("representative_profile_w", [])) > 1 else [],
        **({"representative_profile": [
                [round(minute * 100 / selected_summary["expected_runtime_minutes"], 4), power]
                for minute, power in chart_points(_profile_segments(selected_summary))]}
           if selected_summary.get("minute_energy_profile") else {}),
    })
    profile = last.get("power_profile", [])
    if config.get("publish_profile_data", True):
        profile_payload = compact_profile_data(models, last)
        publish_entity(token, f"{prefix}_profile_data", len(profile_payload["program_profiles"]), {
            "friendly_name": f"{name} Profile Data",
            "icon": "mdi:chart-line",
            **profile_payload,
        })
    else:
        publish_entity(token, f"{prefix}_profile_data", "disabled", {
            "friendly_name": f"{name} Profile Data",
            "icon": "mdi:chart-line",
            "profile_publishing": False,
            "message": "Profile data publishing is disabled in Load Optimizer configuration.",
        })
    publish_entity(token, f"{prefix}_last_profile", "ready" if profile else "none", {
        "friendly_name": f"{name} Last Power Profile",
        "icon": "mdi:chart-line",
        "program": normalise_program(last.get("program")),
        "start": last.get("start"),
        "finish": last.get("finish"),
        "runtime_minutes": last.get("runtime_minutes"),
        "energy_kwh": last.get("energy_kwh"),
        "energy_source": last.get("energy_source"),
        "electricity_cost_pence": last.get("electricity_cost_pence"),
        "energy_sensor_delta_kwh": last.get("energy_sensor_delta_kwh"),
        "energy_sensor_status": last.get("energy_sensor_status"),
        "sample_count": len(profile),
        "samples": [[sample["offset_seconds"], sample.get("power_w")] for sample in profile],
        "sample_format": ["offset_seconds", "power_w"],
    })
    discarded = instance.get("last_discarded_cycle", {})
    publish_entity(token, f"{prefix}_last_discarded_cycle", "ready" if discarded else "none", {
        "friendly_name": f"{name} Last Discarded Cycle",
        "icon": "mdi:delete-clock",
        "program": normalise_program(discarded.get("program")),
        "start": discarded.get("start"),
        "finish": discarded.get("finish"),
        "runtime_minutes": discarded.get("runtime_minutes"),
        "energy_kwh": discarded.get("energy_kwh"),
        "energy_source": discarded.get("energy_source"),
        "energy_sensor_delta_kwh": discarded.get("energy_sensor_delta_kwh"),
        "energy_sensor_status": discarded.get("energy_sensor_status"),
        "sample_count": discarded.get("sample_count"),
        "peak_power_w": discarded.get("peak_power_w", discarded.get("peak_power")),
        "learning_excluded": discarded.get("learning_excluded", False),
        "exclusion_reason": discarded.get("exclusion_reason"),
        "quality_excluded_cycles": instance.get("quality_excluded_cycles", []),
    })
    for suffix, value, attrs in (
        ("last_program", normalise_program(last.get("program")), {"icon": "mdi:format-list-bulleted"}),
        ("last_runtime", last.get("runtime_minutes", 0), {"unit_of_measurement": "min", "device_class": "duration"}),
        ("last_energy", last.get("energy_kwh", 0) if last.get("energy_kwh") is not None else "unknown", {"unit_of_measurement": "kWh", "device_class": "energy"}),
        ("last_finish", last.get("finish", "unknown"), {"device_class": "timestamp"}),
        ("total_runs", instance.get("runs", 0), {"state_class": "total", "icon": "mdi:counter"}),
    ):
        publish_entity(token, f"{prefix}_{suffix}", value, {"friendly_name": f"{name} {suffix.replace('_', ' ').title()}", **attrs})


def publish_status(
    token: str,
    instance_count: int,
    running: list[dict] | None = None,
    reset_status: dict | None = None,
) -> None:
    global LAST_HEARTBEAT_AT

    running = running or []
    now = datetime.now(timezone.utc)
    if (
        LAST_HEARTBEAT_AT is None
        or (now - LAST_HEARTBEAT_AT).total_seconds() >= HEARTBEAT_INTERVAL_SECONDS
    ):
        LAST_HEARTBEAT_AT = now

    publish_entity(token, STATUS_ENTITY, "running", {
        "friendly_name": "Load Optimizer Status", "icon": "mdi:transmission-tower",
        "version": APP_VERSION, "instances": instance_count,
        "restart_blocked": bool(running),
        "active_capture_instances": running,
        "last_heartbeat": LAST_HEARTBEAT_AT.isoformat(),
        "last_scan_started": LAST_SCAN_STARTED_AT.isoformat() if LAST_SCAN_STARTED_AT else None,
        "last_scan_completed": LAST_SCAN_COMPLETED_AT.isoformat() if LAST_SCAN_COMPLETED_AT else None,
        "full_republish_interval_minutes": FULL_REPUBLISH_INTERVAL_SECONDS // 60,
        **(reset_status or {}),
    })


def publish_logging_diagnostics(token: str) -> None:
    """Expose a bounded, credential-safe support trail in Home Assistant."""
    snapshot = EVENTS.snapshot()
    publish_entity(token, "sensor.load_optimizer_diagnostics", "error" if snapshot.get("last_error") else "ok", {
        "friendly_name": "Load Optimizer Diagnostics",
        "icon": "mdi:text-box-search-outline",
        "version": APP_VERSION,
        **snapshot,
    })
