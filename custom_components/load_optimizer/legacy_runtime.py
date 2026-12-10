"""Home Assistant adapter for the legacy Load Optimizer add-on engine."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import math
import re
from threading import Lock, get_ident
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BLOCKED_WINDOW_ENTITY,
    CONF_COST_CANDIDATE_INTERVAL,
    CONF_COST_FORECAST_HOURS,
    CONF_COST_FORECAST_INTERVAL,
    CONF_COST_SEARCH_HOURS,
    CONF_GREEN_WINDOW_ENTITY,
    CONF_INSTANCES_YAML,
    CONF_PUBLISH_COST_FORECAST,
    CONF_PUBLISH_DIAGNOSTICS,
    CONF_PUBLISH_PROFILE_DATA,
    CONF_SCAN_INTERVAL,
    CONF_SCHEDULE_PREFERENCE_WEIGHT_PENCE,
    CONF_TARIFF_ENTITIES,
    CONF_TARIFF_ENTITY,
    CONF_TARIFF_PRICE_UNIT,
    CONF_TARIFF_TIMEZONE,
    DOMAIN,
)
from .legacy import app_runtime
from .legacy.costing import estimate_cycle_cost
from .legacy.config_validation import ConfigurationError, appliance_document
from .optimizer.state_import import validate_import

LOGGER = logging.getLogger(__name__)
LEGACY_STORE_VERSION = 1
LEGACY_STORE_KEY = f"{DOMAIN}_legacy_state"
ADAPTER_MARKER = "__hass_adapter__"
_ENGINE_LOCK = Lock()


@dataclass
class LegacyScanResult:
    """Summary of a legacy compatibility scan."""

    status: str
    instance_count: int
    entity_count: int
    last_scan: str
    entities: dict[str, dict[str, Any]]
    instances: dict[str, dict[str, str]]
    message: str | None = None


class LegacyRuntime:
    """Run the old add-on scan loop inside a Home Assistant integration."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, LEGACY_STORE_VERSION, LEGACY_STORE_KEY)
        self.state: dict[str, Any] | None = None
        self.last_signature: str | None = None
        self.entity_count = 0
        self.published_entities: dict[str, dict[str, Any]] = {}
        self.calendar_events: dict[str, list[dict[str, Any]]] = {}
        self.started = False
        self._timezones = {}
        self._loop_thread = get_ident()
        self._state_lock = asyncio.Lock()
        self.schedule_config_provider: Callable[[dict], dict] | None = None
        self.external_state_provider: Callable[[str], dict[str, Any] | None] | None = None

    async def async_load(self) -> None:
        """Load persisted legacy state from Home Assistant storage."""
        if self.state is not None:
            return
        stored = await self.store.async_load()
        if stored is None:
            self.state = {"schema_version": 1, "instances": {}}
        else:
            self.state = await self.hass.async_add_executor_job(validate_import, stored)
        self.last_signature = app_runtime.state_signature(self.state)

    async def async_import_state(self, payload: str | dict[str, Any]) -> dict[str, Any]:
        """Import legacy add-on JSON into integration storage."""
        data = await self.hass.async_add_executor_job(validate_import, payload)
        async with self._state_lock:
            await self.async_load()
            if any(instance.get("cycle_start") for instance in self.state.get("instances", {}).values()):
                raise ValueError("Finish active appliance captures before importing memory")
            signature = app_runtime.state_signature(data)
            await self.store.async_save(data)
            self.state = data
            self.last_signature = signature
        return {
            "status": "imported",
            "instances": sorted(str(key) for key in data.get("instances", {})),
        }

    async def async_scan(self, options: dict[str, Any]) -> LegacyScanResult:
        """Run one legacy compatibility scan."""
        async with self._state_lock:
            task = asyncio.create_task(self._async_scan(options))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # An executor job cannot be cancelled. Finish saving its learning
                # before releasing the import/scan lock during a reload.
                await task
                raise

    async def _async_scan(self, options: dict[str, Any]) -> LegacyScanResult:
        """Serialize scans with imports so persisted learning cannot race."""
        await self.async_load()
        if self.state is None:
            raise RuntimeError("Appliance memory was not loaded")
        options = self._normalise_options(options)
        now = datetime.now(timezone.utc)
        configs = [self.schedule_config_provider(config) if getattr(self, "schedule_config_provider", None) else config
                   for config in app_runtime.instance_configs(options)]
        # Retain resolved zones so synchronous legacy helpers only hit ZoneInfo's
        # object cache, never a cold timezone-database read on the event loop.
        names = {"UTC", "Europe/London", *(str(config.get(CONF_TARIFF_TIMEZONE, "Europe/London")) for config in configs)}
        for name in names:
            if name not in self._timezones:
                zone = await dt_util.async_get_time_zone(name)
                if zone is None:
                    raise ValueError("Unknown appliance tariff timezone")
                self._timezones[name] = zone
        for config in configs:
            config["window_timezone"] = self.hass.config.time_zone
            config["observed_options"] = self._observed_options(config.get("program_sensor"))
        await self.hass.async_add_executor_job(self._prepare_instances, options, configs, now)
        await self._async_prefetch_calendar_events(configs, now)
        signature = await self.hass.async_add_executor_job(self._scan_instances, options, configs, now)
        if signature != self.last_signature:
            await self.store.async_save(self.state)
            self.last_signature = signature
        return LegacyScanResult(
            status="ready" if configs else "configuration_required",
            instance_count=len(configs),
            entity_count=len(self.published_entities),
            last_scan=now.isoformat(),
            entities=dict(self.published_entities),
            instances={
                str(config.get("instance_id")): {
                    "instance_id": str(config.get("instance_id")),
                    "name": str(config.get("name") or f"Load {config.get('instance_id')}"),
                }
                for config in configs
            },
            message=None if configs else "Configure learned appliance instances to enable compatibility publishing.",
        )

    def _observed_options(self, program_sensor: str | None) -> dict[str, bool]:
        """Read binary feedback on the programme device only, never command switches."""
        if not program_sensor:
            return {}
        registry = er.async_get(self.hass)
        source = registry.async_get(program_sensor)
        if source is None or not source.device_id:
            return {}
        values = {}
        for entry in er.async_entries_for_device(registry, source.device_id):
            if entry.domain != "binary_sensor" or entry.disabled or entry.platform != source.platform:
                continue
            key = entry.entity_id.rpartition("_dishcare_dishwasher_option_")[2]
            if key not in app_runtime.cycle_monitor.OPTION_KEYS:
                continue
            state = self.hass.states.get(entry.entity_id)
            if key in values or not state or state.state not in ("on", "off"):
                values[key] = None
            else:
                values[key] = state.state == "on"
        return app_runtime.cycle_monitor.options(values)

    def _scan_instances(self, options: dict, configs: list[dict], now: datetime) -> str:
        """Keep the legacy engine's module-level adapters isolated per worker."""
        with _ENGINE_LOCK:
            self._patch_legacy_runtime()
            return self._scan_instances_locked(options, configs, now)

    def _scan_instances_locked(self, options: dict, configs: list[dict], now: datetime) -> str:
        """Calculate and buffer publications without accessing HA from a worker."""
        reset_status = app_runtime.reset_request_status(self.state, options)
        app_runtime.LAST_SCAN_STARTED_AT = now
        for config in configs:
            try:
                app_runtime.update_instance(ADAPTER_MARKER, self.state, config, now=now)
            except Exception as error:  # pragma: no cover - defensive integration isolation
                LOGGER.error("Legacy Load Optimizer scan failed for instance %s (%s)", config.get("instance_id"), type(error).__name__)
                app_runtime.publish_entity(
                    ADAPTER_MARKER,
                    f"sensor.load_optimizer_{config.get('instance_id')}_status",
                    "error",
                    {"friendly_name": f"{config.get('name', 'Load Optimizer')} Optimizer Status",
                     "icon": "mdi:alert-circle", "reason": type(error).__name__},
                )
        running = app_runtime.running_instances(self.state, configs)
        app_runtime.publish_restart_safety(ADAPTER_MARKER, running)
        app_runtime.LAST_SCAN_COMPLETED_AT = datetime.now(timezone.utc)
        app_runtime.publish_status(ADAPTER_MARKER, len(configs), running=running, reset_status=reset_status)
        app_runtime.publish_logging_diagnostics(ADAPTER_MARKER)
        return app_runtime.state_signature(self.state)

    def _prepare_instances(self, options: dict, configs: list[dict], now: datetime) -> None:
        """Restore startup models in a worker before sizing calendar coverage."""
        with _ENGINE_LOCK:
            self._patch_legacy_runtime()
            self._prepare_instances_locked(options, configs, now)

    def _prepare_instances_locked(self, options: dict, configs: list[dict], now: datetime) -> None:
        if not self.started:
            app_runtime.PUBLISHED_ENTITY_CACHE.clear()
            app_runtime.LAST_FULL_REPUBLISH_AT = None
        app_runtime.refresh_publish_cache()
        if not self.started:
            app_runtime.RUNTIME_STARTED_AT = now
            app_runtime.SCAN_HEALTH_TIMEOUT_SECONDS = max(180, (int(options.get("scan_interval", 60)) * 3) + 30)
            app_runtime.reset_configured_instances(self.state, options)
            app_runtime.bootstrap_program_models(self.state)
            app_runtime.repair_learning_quality(self.state, configs)
            startup_running = app_runtime.running_instances(self.state, configs)
            app_runtime.mark_interrupted_captures(self.state, startup_running)
            app_runtime.publish_restart_warning(ADAPTER_MARKER, startup_running)
            self.started = True

    def _normalise_options(self, options: dict[str, Any]) -> dict[str, Any]:
        """Accept either split config-flow fields or a full pasted add-on options block."""
        normalised = dict(options)
        wrapped = self._parse_wrapped_options(normalised.get(CONF_INSTANCES_YAML, ""))
        for key, value in wrapped.items():
            if key == CONF_INSTANCES_YAML or self._option_is_blank(normalised.get(key)):
                normalised[key] = value
        return normalised

    def _parse_wrapped_options(self, raw: object) -> dict[str, Any]:
        if raw in (None, ""):
            return {}
        try:
            _, wrapped = appliance_document(raw)
            return wrapped
        except ConfigurationError:
            return {}

    @staticmethod
    def _option_is_blank(value: object) -> bool:
        return value in (None, "") or str(value).strip() in {"", "unknown", "unavailable", "none", "None"}

    def _patch_legacy_runtime(self) -> None:
        app_runtime.source_state = self._source_state
        app_runtime.publish_entity = self._publish_entity
        app_runtime.render_template = self._render_template
        app_runtime.api_request = self._api_request
        app_runtime.save_state = self._save_state_ignored
        app_runtime.load_state = self._load_state_ignored
        app_runtime.save_state_if_changed = self._save_state_if_changed_ignored

    def _source_state(self, token: str, entity_id: str) -> dict[str, Any] | None:
        if get_ident() != self._loop_thread:
            return asyncio.run_coroutine_threadsafe(
                self._async_source_state(token, entity_id), self.hass.loop
            ).result()
        return self._source_state_on_loop(token, entity_id)

    async def _async_source_state(self, token: str, entity_id: str) -> dict[str, Any] | None:
        return self._source_state_on_loop(token, entity_id)

    def _source_state_on_loop(self, token: str, entity_id: str) -> dict[str, Any] | None:
        if not entity_id:
            return None
        published = self.published_entities.get(entity_id)
        if published is not None:
            now = datetime.now(timezone.utc).isoformat()
            return {
                "entity_id": entity_id,
                "state": published["state"],
                "attributes": dict(published["attributes"]),
                "last_changed": now,
                "last_updated": now,
            }
        if self.external_state_provider:
            external = self.external_state_provider(entity_id)
            if external is not None:
                now = datetime.now(timezone.utc).isoformat()
                return {
                    "entity_id": entity_id,
                    "state": external.get("state"),
                    "attributes": dict(external.get("attributes", {})),
                    "last_changed": now,
                    "last_updated": now,
                }
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        return {
            "entity_id": entity_id,
            "state": state.state,
            "attributes": dict(state.attributes),
            "last_changed": state.last_changed.isoformat(),
            "last_updated": state.last_updated.isoformat(),
        }

    def _publish_entity(self, token: str, entity_id: str, state: object, attributes: dict) -> None:
        self.published_entities[entity_id] = {
            "state": state,
            "attributes": dict(attributes),
        }

    def _api_request(self, token: str, path: str, payload: dict | None = None) -> object | None:
        if path == "/services/persistent_notification/create" and payload:
            self.hass.create_task(
                self.hass.services.async_call(
                    "persistent_notification",
                    "create",
                    payload,
                    blocking=False,
                )
            )
            return {"status": "queued"}
        if path.startswith("/states/") and payload is not None:
            entity_id = path.removeprefix("/states/")
            self._publish_entity(token, entity_id, payload.get("state"), payload.get("attributes", {}))
            return {"entity_id": entity_id}
        if path.startswith("/calendars/"):
            parsed = urlparse(path)
            entity_id = unquote(parsed.path.removeprefix("/calendars/"))
            return self.calendar_events.get(entity_id)
        return None

    async def _async_prefetch_calendar_events(self, configs: list[dict[str, Any]], now: datetime) -> None:
        calendar_ids: set[str] = set()
        chart_ranges: dict[str, tuple[datetime, datetime]] = {}
        end = now + timedelta(hours=24)
        instances = (self.state or {}).get("instances", {})
        for config in configs:
            instance = instances.get(str(config.get("instance_id")), {})
            end = max(end, app_runtime.planning_window_end(config, instance, now))
            for key in ("green_window_entity", "blocked_window_entity", "free_window_entity"):
                for entity_id in app_runtime.entity_list(config.get(key, "")):
                    if entity_id.startswith("calendar."):
                        calendar_ids.add(entity_id)
                        if key == "free_window_entity":
                            a, b = app_runtime.price_chart_bounds(now, config.get("tariff_timezone", "Europe/London"))
                            previous = chart_ranges.get(entity_id, (a, b))
                            chart_ranges[entity_id] = (min(a, previous[0]), max(b, previous[1]))
        self.calendar_events = {}
        if not calendar_ids:
            return
        for entity_id in sorted(calendar_ids):
            a, b = chart_ranges.get(entity_id, (now, end))
            events = await self._async_calendar_events(entity_id, min(now, a), max(end, b))
            if events is not None:
                self.calendar_events[entity_id] = events

    async def _async_calendar_events(self, entity_id: str, start: datetime, end: datetime) -> list | None:
        """Keep a failed/unsupported response distinct from a successful empty list."""
        try:
            async with asyncio.timeout(10):
                response = await self.hass.services.async_call(
                    "calendar",
                    "get_events",
                    {
                        "entity_id": entity_id,
                        "start_date_time": start.isoformat(),
                        "end_date_time": end.isoformat(),
                    },
                    blocking=True,
                    return_response=True,
                )
        except Exception as error:  # Calendar failures must not permit automatic starts.
            LOGGER.debug("Could not read calendar events for %s (%s)", entity_id, type(error).__name__)
            return None
        if isinstance(response, dict):
            payload = response.get(entity_id, response)
            if isinstance(payload, dict) and isinstance(payload.get("events"), list):
                return payload["events"]
            if isinstance(payload, list):
                return payload
        return None

    async def async_automatic_start_block(self, options: dict[str, Any], request: dict[str, Any]) -> str | None:
        """Re-read mandatory sources for appliance 1 immediately before a command."""
        options = self._normalise_options(options)
        configs = [self.schedule_config_provider(config) if getattr(self, "schedule_config_provider", None) else config
                   for config in app_runtime.instance_configs(options)]
        config = next((item for item in configs if str(item.get("instance_id")) == "1"), None)
        if config is None:
            return "automatic_configuration_unavailable"
        entity_ids = app_runtime.entity_list(config.get("blocked_window_entity", ""))
        negative = request.get("mode") == "negative_price"
        normal = bool(request.get("normal_wash"))
        free_ids = app_runtime.entity_list(config.get("free_window_entity", "")) if negative or normal else []
        summary = self._negative_program_summary(request) if negative or normal else None
        if (negative or normal) and summary is None:
            return "negative_price_program_unavailable"
        duration = None
        calendars = {}
        if entity_ids or free_ids:
            start = datetime.now(timezone.utc)
            planned_start = app_runtime.datetime_from_value(request.get("start"))
            planned_finish = app_runtime.datetime_from_value(request.get("finish"))
            if not planned_start or not planned_finish or planned_finish <= planned_start:
                return "blocked_window_duration_unavailable"
            duration = planned_finish - planned_start
            if summary is not None:
                duration = max(duration, timedelta(minutes=summary["expected_runtime_minutes"]))
            # Cover the bounded fetch latency as well as the whole cycle.
            fetch_end = start + duration + timedelta(seconds=10 * sum(
                entity.startswith("calendar.") for entity in set(entity_ids + free_ids)
            ))
            for entity_id in sorted(set(entity_ids + free_ids)):
                if entity_id.startswith("calendar."):
                    calendars[entity_id] = await self._async_calendar_events(entity_id, start, fetch_end)
            start = datetime.now(timezone.utc)
            end = start + duration
            if calendars and end > fetch_end:
                return "blocked_window_source_unavailable"
            windows, diagnostic = app_runtime.blocked_windows_from_entity(
                ADAPTER_MARKER, ",".join(entity_ids), start=start, end=end,
                state_reader=lambda entity: self._source_state(ADAPTER_MARKER, entity),
                calendar_reader=calendars.get,
                naive_timezone=self.hass.config.time_zone,
            )
            if entity_ids and (not diagnostic or not diagnostic.get("readable")):
                return "blocked_window_source_unavailable"
            if windows:
                return "blocked_window_overlap"
        # Do this after any awaited calendar fetch, not against the last scan's mirror.
        power = app_runtime.numeric_state(self._source_state(ADAPTER_MARKER, config["power_sensor"]))
        if power is None or power < 0:
            return "power_source_unavailable"
        if negative or normal:
            reason = self._negative_price_start_block(config, request, datetime.now(timezone.utc), duration, calendars)
            return reason.replace("negative_price_", "normal_wash_") if reason and normal else reason
        return None

    def _negative_program_summary(self, request: dict[str, Any]) -> dict | None:
        program = app_runtime.normalise_program(request.get("program"))
        models = (self.state or {}).get("instances", {}).get("1", {}).get("program_models", {})
        model = models.get(program)
        if not isinstance(model, dict):
            return None
        summary = app_runtime.program_summary(program, model)
        runtime = summary.get("expected_runtime_minutes")
        if runtime is None or not math.isfinite(runtime) or not 0 < runtime <= 7 * 24 * 60:
            return None
        return summary

    def _negative_price_start_block(
        self, config: dict[str, Any], request: dict[str, Any], now: datetime,
        checked_duration: timedelta | None,
        free_calendars: dict | None = None,
    ) -> str | None:
        """Reprice only the requested programme, after the last awaited source read."""
        summary = self._negative_program_summary(request)
        if summary is None:
            return "negative_price_program_unavailable"
        if checked_duration is not None and timedelta(minutes=summary["expected_runtime_minutes"]) > checked_duration:
            return "negative_price_model_changed"
        program = summary["program"]
        policies = app_runtime.resolve_program_policies({program: {}}, config.get("program_policies", []))
        policy = next(item for item in policies if item["program"] == program)
        blocked_programs = app_runtime.remote_start_blocked_programs(
            ADAPTER_MARKER, "1", state_reader=lambda entity: self._source_state(ADAPTER_MARKER, entity),
        )
        normal = bool(request.get("normal_wash"))
        allowed = policy["allow_normal_recommendation"] if normal else policy["allow_negative_price_run"]
        if not policy["enabled"] or not allowed or program in blocked_programs:
            return "negative_price_program_not_permitted"

        periods = []
        tariff_entities = config.get("tariff_entities", [])
        if not tariff_entities:
            return "negative_price_tariff_unavailable"
        for entity_id in tariff_entities:
            source = self._source_state(ADAPTER_MARKER, entity_id)
            if source is None or str(source.get("state", "")).strip().lower() in {"", "unknown", "unavailable", "none"}:
                return "negative_price_tariff_unavailable"
            try:
                periods.extend(app_runtime.tariff_periods_from_entity(
                    source, reference_utc=now, timezone_name=config["tariff_timezone"],
                    price_unit=config["tariff_price_unit"],
                ))
            except app_runtime.TariffDataUnavailable:
                # Tomorrow can legitimately be unpublished; full-cycle coverage is checked below.
                continue
            except (TypeError, ValueError):
                return "negative_price_tariff_invalid"
        if not periods:
            return "negative_price_tariff_invalid"
        periods = sorted({(item["start"], item["end"], item["price_p_per_kwh"]): item
                          for item in periods}.values(), key=lambda item: item["start"])
        if any(first["end"] > second["start"] for first, second in zip(periods, periods[1:])):
            return "negative_price_tariff_invalid"
        if config.get("free_window_entity"):
            windows, diagnostic = app_runtime.free_windows_from_entity(
                ADAPTER_MARKER, config["free_window_entity"], start=now,
                end=now + timedelta(minutes=summary["expected_runtime_minutes"]),
                state_reader=lambda entity: self._source_state(ADAPTER_MARKER, entity),
                calendar_reader=(free_calendars or {}).get,
            )
            if not diagnostic["readable"]:
                return "free_window_source_unavailable"
            periods = app_runtime.overlay_free_windows(periods, windows)
        manual = app_runtime.special_price_window(
            ADAPTER_MARKER, timezone_name=config["tariff_timezone"], reference_utc=now,
            state_reader=lambda entity: self._source_state(ADAPTER_MARKER, entity), publish=False,
        )
        if manual["applied"]:
            periods = app_runtime.overlay_price_window(
                periods, start=manual["start_datetime"], end=manual["end_datetime"],
                price_p_per_kwh=manual["price_p_per_kwh"], label=manual["label"],
            )

        constraint_config = dict(config)
        if normal:
            constraint_config.update(schedule_request_created_at=request.get("created_at"),
                                     schedule_request_latest_finish=request.get("latest_finish_utc"))
        resolved = app_runtime.schedule_constraints(
            constraint_config, now, lambda entity: self._source_state(ADAPTER_MARKER, entity))
        if resolved["unreadable"]:
            return "negative_price_schedule_constraint_unavailable"
        constraints = {key: resolved[key] for key in ("earliest_start_utc", "latest_finish_utc")
                       if resolved[key] is not None}
        if normal:
            finish = now + timedelta(minutes=summary["expected_runtime_minutes"])
            if (constraints.get("earliest_start_utc", now) > now
                    or constraints.get("latest_finish_utc", finish) < finish):
                return "negative_price_outside_schedule_constraints"
            try:
                estimate_cycle_cost(now, summary, periods)
            except ValueError:
                return "negative_price_cycle_not_fully_priced"
            return None
        result = app_runtime.recommend_cycle(
            [summary], [policy], periods, reference_utc=now, search_hours=0,
            candidate_interval_minutes=1, forecast_hours=0,
            schedule_timezone=config["tariff_timezone"], **constraints,
        )
        recommendation = result.get("negative_price_recommendation", {})
        if recommendation.get("ready_to_start") is True and recommendation.get("program") == program:
            return None
        reason = recommendation.get("reason")
        if reason in {"maximum_runs_per_window_reached", "negative_run_history_incomplete", "no_positive_net_benefit"}:
            return reason
        diagnostic = next(iter(result.get("program_diagnostics", [])), {})
        if result.get("rejected_constraints") or constraints.get("earliest_start_utc", now) > now:
            return "negative_price_outside_schedule_constraints"
        if diagnostic.get("rejected_unpriced_points"):
            return "negative_price_cycle_not_fully_priced"
        return "power_hungry_window_outside_negative_price"

    def _render_template(self, token: str, template: str) -> object | None:
        state_attr_match = re.search(r"state_attr\('([^']+)',\s*'([^']+)'\)", template)
        if state_attr_match:
            state = self._source_state(token, state_attr_match.group(1))
            return state["attributes"].get(state_attr_match.group(2)) if state else None
        helper_prefix_match = re.search(r"helper_prefix = '([^']+)'", template)
        if helper_prefix_match:
            return self._execution_snapshot(helper_prefix_match.group(1))
        return None

    def _execution_snapshot(self, helper_prefix: str) -> dict[str, Any]:
        def state(entity_id: str) -> str:
            item = self._source_state(ADAPTER_MARKER, entity_id)
            return item["state"] if item else "unknown"

        def helper(domain: str, suffix: str) -> str:
            return state(f"{domain}.{helper_prefix}_{suffix}")

        connected_entity = helper("input_text", "bosch_connected_sensor")
        door_entity = helper("input_text", "bosch_door_sensor")
        remote_control_entity = helper("input_text", "bosch_remote_control_sensor")
        remote_start_entity = helper("input_text", "bosch_remote_start_sensor")
        operation_entity = helper("input_text", "bosch_operation_state_sensor")
        selected_program_entity = helper("input_text", "bosch_selected_program_sensor")
        power_state_entity = helper("input_text", "bosch_power_state_sensor")
        return {
            "status": helper("input_text", "start_attempt_status"),
            "message": helper("input_text", "start_attempt_message"),
            "result": helper("input_text", "last_start_result"),
            "failure_reason": helper("input_text", "last_start_failure_reason"),
            "reason_code": helper("input_text", "last_start_reason_code"),
            "reason_detail": helper("input_text", "last_start_reason_detail"),
            "decision_snapshot": helper("input_text", "last_start_decision_snapshot"),
            "execution_event": helper("input_text", "last_execution_event"),
            "program": helper("input_text", "last_start_program"),
            "attempt": helper("input_datetime", "last_start_attempt"),
            "mode": helper("input_text", "last_start_mode"),
            "program_key": helper("input_text", "last_start_program_key"),
            "selected_program_state": helper("input_text", "last_start_selected_program"),
            "operation_state": helper("input_text", "last_start_operation_state"),
            "readiness": helper("input_text", "last_start_readiness"),
            "remote_blocked_programs": helper("input_text", "remote_start_blocked_programs"),
            "bosch_connected_entity": connected_entity,
            "bosch_connected_state": state(connected_entity),
            "bosch_door_entity": door_entity,
            "bosch_door_state": state(door_entity),
            "bosch_remote_control_entity": remote_control_entity,
            "bosch_remote_control_state": state(remote_control_entity),
            "bosch_remote_start_entity": remote_start_entity,
            "bosch_remote_start_state": state(remote_start_entity),
            "bosch_operation_entity": operation_entity,
            "bosch_operation_state": state(operation_entity),
            "bosch_selected_program_entity": selected_program_entity,
            "bosch_selected_program_state_current": state(selected_program_entity),
            "bosch_power_state_entity": power_state_entity,
            "bosch_power_state": state(power_state_entity),
            "cycle_state": state(f"sensor.{helper_prefix}_cycle_state"),
        }

    def _load_state_ignored(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.state or dict(app_runtime.EMPTY_STATE)

    def _save_state_ignored(self, *args: Any, **kwargs: Any) -> None:
        return None

    def _save_state_if_changed_ignored(self, data: dict, previous_signature: str | None, *args: Any, **kwargs: Any) -> str:
        return app_runtime.state_signature(data)
