"""Native dishwasher orchestration for learned Load Optimizer appliances."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
from typing import Any, Awaitable, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.json import load_json_object

from .const import DOMAIN
from .legacy.app_runtime import APP_VERSION, confirmed_capture_program, schedule_constraints
from .legacy.cycle_monitor import model_evidence, options as observed_options
from .legacy.costing import (
    QUOTE_TARIFF_OVERRIDE_SOURCES, QUOTE_TARIFF_PERIOD_LIMIT,
    operational_overnight_window, parse_clock,
)
from .orchestration_migration import LEGACY_AUTOMATION_IDS, OrchestrationMigration

LOGGER = logging.getLogger(__name__)
STORE_VERSION = 1
PROGRAM_PREFIX = "Dishcare.Dishwasher.Program."
RUNNING_OPERATION = "BSH.Common.EnumType.OperationState.Run"
UNKNOWN_STATES = {"", "none", "unknown", "unavailable"}
COOLDOWN_CONFIDENCE_FLOOR = 20
OVERNIGHT_PLAN_FREEZE_MINUTES = 2

CONTROL_DEFAULTS: dict[str, Any] = {
    "active": False,
    "auto_mode_enabled": False,
    "auto_negative_price_enabled": False,
    "door_opened_since_last_cycle": False,
    "door_open_minimum_minutes": 2.0,
    "start_recovery_required": False,
    "overnight_start": None,
    "overnight_end": None,
    "override_program": "engine",
    "special_price_window_enabled": False,
    "special_price_window_start": None,
    "special_price_window_end": None,
    "special_price_window_price": 0.0,
    "special_price_window_label": "Octopus special price",
    "request": None,
    "execution_status": "idle",
    "last_result": None,
    "last_reason": None,
    "last_message": None,
    "last_program": None,
    "last_mode": None,
    "last_attempt": None,
    "last_start_decision_snapshot": None,
    "last_auto_negative_price_request": None,
    "last_auto_normal_request": None,
    "last_completed_capture_start": None,
    "run_history": [],
    "cycle_comparison_history": [],
    "schedule_events": [],
    "shadow_decision": None,
}

LEGACY_CONFIG_HELPERS = {
    "bosch_device_id": "input_text.load_optimizer_1_bosch_device_id",
    "bosch_power_switch": "input_text.load_optimizer_1_bosch_power_switch",
    "bosch_program_select": "input_text.load_optimizer_1_bosch_program_select",
    "bosch_start_button": "input_text.load_optimizer_1_bosch_start_button",
    "bosch_selected_program_sensor": "input_text.load_optimizer_1_bosch_selected_program_sensor",
    "bosch_power_state_sensor": "input_text.load_optimizer_1_bosch_power_state_sensor",
    "bosch_connected_sensor": "input_text.load_optimizer_1_bosch_connected_sensor",
    "bosch_door_sensor": "input_text.load_optimizer_1_bosch_door_sensor",
    "bosch_remote_control_sensor": "input_text.load_optimizer_1_bosch_remote_control_sensor",
    "bosch_remote_start_sensor": "input_text.load_optimizer_1_bosch_remote_start_sensor",
    "bosch_operation_state_sensor": "input_text.load_optimizer_1_bosch_operation_state_sensor",
}


REASON_MESSAGES = {
    "power_source_unavailable": "Automatic starts are paused until valid appliance power readings return.",
    "blocked_window_source_unavailable": "Automatic starts are paused because a configured no-run source cannot be read. Restore the source or explicitly remove it from the configuration.",
    "automatic_overnight_mode_off": "Automatic overnight mode is off.",
    "automatic_negative_price_mode_off": "Automatic free or negative-price mode is off.",
    "start_confirmation_interrupted": "A restart interrupted start confirmation. Check the dishwasher, then use Cancel Schedule to clear the recovery hold.",
    "start_reservation_not_saved": "The start could not be saved safely. Check Home Assistant storage before requesting another wash.",
    "door_not_opened_since_last_cycle": "Waiting for the dishwasher to be loaded: the door has not opened since the last wash.",
    "overnight_recommendation_not_ready": "Waiting for a fully priced, eligible overnight programme.",
    "overnight_tariff_coverage_incomplete": "Waiting for prices covering the whole overnight search and possible cycle finishes before choosing a start time.",
    "overnight_search_horizon_incomplete": "The currently configured search hours do not yet cover the overnight window.",
    "confidence_below_threshold": "The overnight programme's learning confidence is below the allowed threshold.",
    "negative_price_confidence_below_threshold": "The free/negative-price programme's learning confidence is below the allowed threshold.",
    "negative_price_recommendation_not_ready": "Waiting for a fully priced programme explicitly allowed for free/negative-price runs.",
    "no_positive_net_benefit": "No extra run has a positive estimated return after electricity and configured operating costs. Normal requested washing is unaffected.",
    "negative_window_not_started": "A free/negative-price opportunity is available later, but it is not ready to start now.",
    "negative_price_retry_cooldown": "Waiting for the 30-minute automatic request interval before another free/negative-price run.",
    "maximum_runs_per_window_reached": "The allowed programme runs for this free/negative-price window have been used. Waiting for another eligible programme or window.",
    "negative_run_history_incomplete": "A finite run limit cannot be verified from the retained learning history. Automatic free/negative-price runs are paused for this opportunity.",
    "automatic_window_already_used": "No wash is queued. A previous automatic request has already reserved this overnight window.",
    "appliance_not_idle": "A cycle capture is active; no new automatic request will be created.",
    "automatic_request_available": "An automatic recommendation is available; a saved request has not yet been created.",
    "awaiting_plan": "One wash is authorised; waiting for an eligible plan inside its start window.",
    "no_eligible_plan_in_window": "No eligible programme can start inside the authorised window. Review programme permissions and available prices.",
    "normal_wash_outside_schedule_constraints": "The wash cannot finish within its applicable start/finish constraints. Review the travel deadline; the authorised window is retained before any command.",
    "normal_wash_schedule_constraint_unavailable": "A configured start/finish constraint is unavailable. Restore its source before the authorised window closes.",
    "normal_wash_deadline_expired": "The finish deadline attached to this wash has passed. A new wash permission is required.",
    "normal_wash_tariff_unavailable": "Required electricity prices are unavailable. Planning will resume automatically if prices return inside the original window.",
    "normal_wash_tariff_invalid": "Electricity prices could not be verified. Restore valid tariff data before this window closes.",
    "normal_wash_cycle_not_fully_priced": "Prices do not cover the complete wash. The request will resume when full coverage returns inside its window.",
    "automatic_mode_off": "This automatic mode is off. Explicit wash requests remain available.",
    "recommendation_not_ready": "No fully priced, eligible programme is available yet.",
    "optimizer_not_ready": "Appliance learning or source data is not ready for scheduling.",
    "request_already_pending": "A request is already pending; another automatic request will not be added.",
    "door_currently_open": "Close the dishwasher door before a wash can start.",
    "door_open": "Close the dishwasher door before a wash can start.",
    "door_state_unavailable": "The dishwasher door state is unavailable; starting is blocked.",
    "connected": "The dishwasher is disconnected.",
    "dishwasher_not_connected": "The dishwasher is disconnected.",
    "remote_control": "Enable remote control on the dishwasher.",
    "remote_control_disabled": "Enable remote control on the dishwasher.",
    "remote_start": "Enable remote start on the dishwasher.",
    "remote_start_disabled": "Enable remote start on the dishwasher.",
    "free_window_source_unavailable": "The free-electricity calendar could not be verified.",
    "confidence_relaxed_for_cooldown_rotation": "A lower learning-confidence threshold applies during programme cooldown rotation.",
    "outside_authorised_start_window": "The start no longer falls inside the authorised window. Request another wash if needed.",
    "authorised_window_closed": "The authorised start window closed without a confirmed start. Request another wash if needed.",
    "cancelled_by_user": "The pending schedule was cancelled. An active wash is not stopped.",
    "one_normal_wash_requested": "One normal wash was authorised for the selected overnight window.",
    "normal_wash_plan_updated": "A programme and timing were recorded for the pending wash.",
    "normal_wash_estimate_revised": "The estimate changed; the pending wash timings did not.",
    "user_request_queued": "The requested wash was scheduled for a start-time safety check.",
    "automatic_request_queued": "An authorised automatic wash was scheduled.",
    "overnight_recommendation_updated": "The overnight plan was updated after a new recommendation.",
    "door_loading_duration_met": "The observed door opening met the loading-duration threshold.",
    "door_open_too_brief": "The door opening was too brief to authorise another wash.",
    "capture_not_confirmed_as_wash": "A power capture was ignored because a wash was not confirmed.",
    "cycle_state_returned_to_idle": "The recorded wash ended and the appliance returned to idle.",
    "appliance_already_running": "The dishwasher is already washing; another start is blocked.",
    "power_hungry_window_outside_negative_price": "The programme's high-power section no longer fits the free or negative-price period.",
    "automatic_preflight_unavailable": "Fresh source checks could not be completed; starting is blocked.",
    "blocked_window_overlap": "The wash would overlap a configured no-run period.",
    "program_missing": "No eligible programme has been selected.",
    "start_button_attempt": "Start button requested. Running confirmation is still required.",
    "alternative_start_attempt": "Alternative Home Connect start requested after another safety check.",
    "native_start_attempt": "Home Connect start requested after another safety check.",
}


def explain_reason(reason: str | None) -> str:
    """Keep internal reason codes separate from household-facing wording."""
    return REASON_MESSAGES.get(reason, "A scheduling check needs review; inspect the source and programme settings.")


class NativeOrchestrator:
    """Own requests, safety checks, and appliance execution after handover."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        migration: OrchestrationMigration,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.migration = migration
        self.store = Store(
            hass,
            STORE_VERSION,
            f"{DOMAIN}.native_orchestration.{entry.entry_id}",
            atomic_writes=True,
        )
        self.state: dict[str, Any] = dict(CONTROL_DEFAULTS)
        self.config: dict[str, str] = {}
        self.program_options: list[str] = ["engine"]
        self._capture_scan: dict[str, dict] | None = None
        self._loaded = False
        self._remove_listeners: list[Callable[[], None]] = []
        self._execution_task: asyncio.Task | None = None
        self._background_tasks: set[asyncio.Task] = set()
        self._stopping = False
        self._cancelling = False
        self._update_callback: Callable[[dict[str, Any]], None] | None = None
        self._automatic_preflight: Callable[[dict[str, Any]], Awaitable[str | None]] | None = None
        self._door_opened_at: datetime | None = None
        self.schedule_config = {"schedule_overnight_start": "21:00", "schedule_overnight_end": "07:00",
                                "tariff_timezone": hass.config.time_zone}

    def configure_schedule(self, config: dict) -> dict:
        """Apply native time settings to appliance 1, preserving other instances."""
        if str(config.get("instance_id")) != "1":
            return config
        config = dict(config)
        for key in ("start", "end"):
            config[f"schedule_overnight_{key}"] = self.state.get(f"overnight_{key}") or config.get(
                f"schedule_overnight_{key}", "21:00" if key == "start" else "07:00",
            )
        self.schedule_config = dict(config)
        # Copy durable execution evidence on the event loop, before the learner
        # runs in its worker. A selected programme alone is not start evidence.
        config["program_execution_evidence"] = deepcopy({
            "attempt": self.state.get("last_attempt"),
            "snapshot": self.state.get("last_start_decision_snapshot"),
            "history": self.state.get("run_history", []),
            "completed_capture_start": self.state.get("last_completed_capture_start"),
            "completed_at": self.state.get("last_cycle_completed_at"),
        })
        request = self.state.get("request") or {}
        if request.get("normal_wash"):
            config.update(schedule_request_created_at=request.get("created_at"),
                          schedule_request_latest_finish=request.get("latest_finish_utc"),
                          schedule_request_window_start=request["window_start"],
                          schedule_request_window_end=request["window_end"])
            # Editing defaults affects the next request, not existing authority.
            for key in ("start", "end"):
                config[f"schedule_overnight_{key}"] = request[f"window_clock_{key}"]
            config["tariff_timezone"] = request["timezone"]
        return config

    def overnight_time(self, key: str) -> str:
        return self.state.get(f"overnight_{key}") or self.schedule_config[f"schedule_overnight_{key}"]

    def _new_normal_request(self, now: datetime, *, automatic: bool) -> None:
        start_clock, end_clock = self.overnight_time("start"), self.overnight_time("end")
        zone = self.schedule_config["tariff_timezone"]
        start, end = operational_overnight_window(now, start_clock, end_clock, zone)
        self.state["request"] = {
            "mode": "automatic" if automatic else "overnight", "normal_wash": True,
            "automatic": automatic, "explicit_program_override": False,
            "created_at": now.isoformat(), "window_start": start.isoformat(),
            "window_end": end.isoformat(), "window_clock_start": start_clock,
            "window_clock_end": end_clock, "timezone": zone,
            "program": None, "start": None, "finish": None,
        }
        self._capture_request_deadline(self.state["request"], now)
        self.state["execution_status"] = "awaiting_plan"
        self.state["last_message"] = "One wash authorised for the selected overnight window."
        if automatic:
            self.state["last_auto_normal_request"] = now.isoformat()
        self._record_schedule_event("authorised", "one_normal_wash_requested", now=now,
                                    automatic=automatic, window_start=start.isoformat(), window_end=end.isoformat())

    def _capture_request_deadline(self, request: dict, now: datetime) -> datetime | None:
        config = dict(self.schedule_config,
                      schedule_request_created_at=request.get("created_at"),
                      schedule_request_latest_finish=request.get("latest_finish_utc"))
        resolved = schedule_constraints(config, now, lambda entity: {"state": self._state(entity)})
        deadline = resolved["latest_finish_utc"]
        if deadline:
            request["latest_finish_utc"] = deadline.isoformat()
        return deadline

    async def _async_normal_attention(self, request: dict, reason: str, message: str) -> None:
        """Notify once per unresolved reason, retaining the authorised request."""
        request["waiting_reason"] = reason
        if request.get("notified_reason") == reason:
            return
        request["notified_reason"] = reason
        recommendation = self._recommendation("overnight")
        coverage = recommendation.attributes.get("overnight_planning_coverage", {}) if recommendation else {}
        evidence = {}
        if isinstance(coverage, dict):
            for key in ("window_start", "window_end", "required_start", "required_end",
                        "covered_until", "next_priced_start"):
                if value := self._parse_datetime(coverage.get(key)):
                    evidence[key] = value.isoformat()
            for key in ("complete", "search_complete"):
                if type(coverage.get(key)) is bool:
                    evidence[key] = coverage[key]
            issue = coverage.get("coverage_issue")
            if isinstance(issue, str) and issue in {"invalid_interval", "gap", "overlap", "rates_end_before_required_finish"}:
                evidence["coverage_issue"] = issue
            coverage_reason = coverage.get("reason")
            if isinstance(coverage_reason, str) and coverage_reason in {"overnight_search_horizon_incomplete", "overnight_tariff_coverage_incomplete",
                                   "overnight_tariff_coverage_complete"}:
                evidence["reason"] = coverage_reason
        self._record_schedule_event("waiting", reason, message=message,
                                    planning_coverage=evidence)
        await self.hass.services.async_call("persistent_notification", "create", {
            "notification_id": "load_optimizer_1_schedule_attention",
            "title": "Dishwasher scheduling needs attention", "message": message,
        }, blocking=False)

    async def _async_dismiss_normal_attention(self, request: dict) -> None:
        if request.pop("notified_reason", None):
            await self.hass.services.async_call("persistent_notification", "dismiss", {
                "notification_id": "load_optimizer_1_schedule_attention",
            }, blocking=False)

    def _overnight_revision(self) -> str | None:
        recommendation = self._recommendation("overnight")
        if recommendation is None:
            return None
        reported = (getattr(recommendation, "last_reported", None)
                    or getattr(recommendation, "last_updated", None)
                    or getattr(recommendation, "last_changed", None))
        return reported.isoformat() if reported else None

    async def _async_refresh_normal_request(self, now: datetime) -> bool:
        """Resolve a durable wash permission without extending its start window."""
        request = self.state.get("request") or {}
        if not request.get("normal_wash") or self._execution_task and not self._execution_task.done():
            return False
        before = deepcopy(request)
        window_start = self._parse_datetime(request["window_start"])
        window_end = self._parse_datetime(request["window_end"])
        if now >= window_end:
            expiry_evidence = {key: request[key] for key in (
                "window_start", "window_end", "latest_finish_utc", "waiting_reason",
                "start", "finish", "door_blocked_start",
            ) if key in request}
            expiry_evidence["request_state"] = self.state.get("execution_status")
            await self._async_dismiss_normal_attention(request)
            self.state["request"] = None
            self.state["door_opened_since_last_cycle"] = False
            await self._async_outcome("expired", request["mode"], request.get("program"),
                                      "authorised_window_closed", "The dishwasher start window closed without a confirmed start.",
                                      evidence=expiry_evidence)
            return True
        deadline = self._capture_request_deadline(request, now)
        if deadline and deadline <= now:
            await self._async_dismiss_normal_attention(request)
            self.state["request"] = None
            self.state["door_opened_since_last_cycle"] = False
            await self._async_outcome("expired", request["mode"], request.get("program"),
                                      "normal_wash_deadline_expired", explain_reason("normal_wash_deadline_expired"))
            return True
        if request.get("automatic") and not self.state.get("auto_mode_enabled"):
            self.state["execution_status"] = "awaiting_plan"
            request["waiting_reason"] = "automatic_overnight_mode_off"
            return request != before
        door_blocked_start = self._parse_datetime(request.get("door_blocked_start"))
        if door_blocked_start and self._state(self.config.get("bosch_door_sensor")) not in {"off", "closed"}:
            return False
        if ("constraint_failure_revision" in request
                and request["constraint_failure_revision"] == self._overnight_revision()):
            return False
        if ("price_failure_revision" in request
                and request["price_failure_revision"] == self._overnight_revision()):
            # A command-time price failure needs a new planner report. Polling
            # the same cached recommendation cannot resolve the outage.
            return False
        recommendation = self._recommendation("overnight")
        attributes = recommendation.attributes if recommendation else {}
        coverage = attributes.get("overnight_planning_coverage", {})
        next_start = self._parse_datetime(attributes.get("start"))
        finish = self._parse_datetime(attributes.get("finish"))
        if door_blocked_start and (not next_start or next_start <= door_blocked_start or next_start < now):
            return False
        reason = self._overnight_planning_block(recommendation)
        if reason:
            self.state["execution_status"] = "awaiting_plan"
            await self._async_normal_attention(request, reason,
                "No complete overnight price comparison is available. Check tariff data and the search horizon. "
                "Planning will resume automatically if data returns before the authorised window closes.")
        elif (attributes.get("status") != "ready" or not next_start or not finish
              or not window_start <= next_start < window_end or finish <= next_start
              or deadline and finish > deadline
              or self._parse_datetime(coverage.get("window_start")) != window_start
              or self._parse_datetime(coverage.get("window_end")) != window_end):
            self.state["execution_status"] = "awaiting_plan"
            await self._async_normal_attention(request, "no_eligible_plan_in_window",
                "No eligible dishwasher plan is available inside the authorised start window. Review programme policy and readiness.")
        elif not self._recommendation_confident(recommendation):
            self.state["execution_status"] = "awaiting_plan"
            await self._async_normal_attention(request, "confidence_below_threshold",
                "The selected dishwasher programme needs more reliable learning before scheduled control.")
        else:
            old_start = self._parse_datetime(request.get("start"))
            # Freeze an existing valid plan shortly before execution. A recovered
            # missing-price plan is reassessed before it can start.
            frozen = (self.state.get("execution_status") == "queued" and old_start
                      and now >= old_start - timedelta(minutes=OVERNIGHT_PLAN_FREEZE_MINUTES))
            if not frozen:
                plan = {"program": attributes.get("program") or recommendation.state,
                        "start": attributes["start"], "finish": attributes["finish"],
                        "cost_pence": attributes.get("cost_pence"), "planning_coverage": deepcopy(coverage),
                        "late_finish": finish > window_end,
                        "plan_reason": attributes.get("reason"),
                        "net_benefit_pence": attributes.get("net_benefit_pence"),
                        "operating_cost_breakdown": deepcopy(attributes.get("operating_cost_breakdown")),
                        "unconfigured_costs": list(attributes.get("unconfigured_costs", [])),
                        **self._recommendation_evidence(attributes, attributes)}
                quote_keys = ("recommendation_quote", "recommendation_alternatives")
                # Keep coverage from the plan's selection, not the moving live
                # search cursor. Live coverage still gates readiness and starts.
                changed_keys = {key for key, value in plan.items()
                                if key != "planning_coverage" and request.get(key) != value}
                changed_keys.update(key for key in quote_keys if key in request and key not in plan)
                if changed_keys or "planning_coverage" not in request:
                    previous_program, previous_start = request.get("program"), request.get("start")
                    schedule_changed = bool(changed_keys & {"program", "start", "finish"})
                    estimate_changed = bool(changed_keys & {"recommendation_quote", "cost_pence", "net_benefit_pence",
                                                           "operating_cost_breakdown", "unconfigured_costs", "plan_reason"})
                    for key in quote_keys:
                        if key not in plan:
                            request.pop(key, None)
                    request.update(plan)
                    if schedule_changed:
                        request["replanned_at"] = now.isoformat()
                        self._record_schedule_event(
                            "replanned" if previous_start else "queued",
                            "normal_wash_plan_updated", now=now,
                            previous_program=previous_program, previous_start=previous_start,
                            program=plan["program"], start=plan["start"], finish=plan["finish"],
                        )
                    elif estimate_changed:
                        self._record_schedule_event("estimate_updated", "normal_wash_estimate_revised", now=now,
                                                    program=plan["program"], start=plan["start"], finish=plan["finish"])
            request.pop("waiting_reason", None)
            request.pop("price_failure_revision", None)
            request.pop("constraint_failure_revision", None)
            request.pop("door_blocked_start", None)
            await self._async_dismiss_normal_attention(request)
            self.state["execution_status"] = "queued"
        return request != before

    def set_automatic_preflight(self, check: Callable[[dict[str, Any]], Awaitable[str | None]]) -> None:
        """Use the source adapter for fresh automatic command-time checks."""
        self._automatic_preflight = check

    def set_update_callback(
        self,
        update_callback: Callable[[dict[str, Any]], None],
    ) -> None:
        """Set the coordinator data callback."""
        self._update_callback = update_callback

    async def async_load(self) -> None:
        """Load native state and seed it from the captured package once."""
        if self._loaded:
            return
        stored = await self.store.async_load()
        if isinstance(stored, dict):
            self.state.update(stored.get("state", {}))
            self.config.update(stored.get("config", {}))
            self.program_options = stored.get("program_options", ["engine"])
        else:
            self._seed_from_migration()
            await self._async_save()
        configured = {**self.entry.data, **self.entry.options}
        for key in LEGACY_CONFIG_HELPERS:
            if configured.get(key):
                self.config[key] = str(configured[key])
        if self.state.get("execution_status") == "commanding":
            request = self.state.get("request") or {}
            self.state["request"] = None
            self.state["door_opened_since_last_cycle"] = False
            self.state["start_recovery_required"] = True
            reason = "start_confirmation_interrupted"
            await self._async_outcome("blocked", request.get("mode"), request.get("program"),
                                      reason, explain_reason(reason))
        if self._refresh_program_options():
            await self._async_save()
        self._loaded = True

    def _refresh_program_options(self) -> bool:
        """Use the appliance's current capabilities, retaining a last-good fallback."""
        selector = self.hass.states.get(self.config.get("bosch_program_select", ""))
        if not selector or selector.state in UNKNOWN_STATES:
            return False
        programmes = [
            value.removeprefix(PROGRAM_PREFIX)
            for value in selector.attributes.get("options", [])
            if isinstance(value, str) and value.startswith(PROGRAM_PREFIX)
            and value != PROGRAM_PREFIX
        ]
        if not programmes:
            return False
        options = list(dict.fromkeys(["engine", *programmes]))
        if options == self.program_options:
            return False
        self.program_options = options
        return True

    def _seed_from_migration(self) -> None:
        helpers = (self.migration.snapshot or {}).get("helpers", {})

        def helper_state(entity_id: str, default: Any = None) -> Any:
            return helpers.get(entity_id, {}).get("state", default)

        self.state.update(
            {
                "auto_mode_enabled": helper_state(
                    "input_boolean.load_optimizer_1_auto_mode_enabled",
                    "off",
                )
                == STATE_ON,
                "auto_negative_price_enabled": helper_state(
                    "input_boolean.load_optimizer_1_auto_negative_price_enabled",
                    "off",
                )
                == STATE_ON,
                "door_opened_since_last_cycle": helper_state(
                    "input_boolean.load_optimizer_1_door_opened_since_last_cycle",
                    "off",
                )
                == STATE_ON,
                "override_program": helper_state(
                    "input_select.load_optimizer_1_override_program",
                    "engine",
                ),
                "special_price_window_enabled": helper_state(
                    "input_boolean.load_optimizer_special_price_window_enabled",
                    "off",
                )
                == STATE_ON,
                "special_price_window_start": helper_state(
                    "input_datetime.load_optimizer_special_price_window_start"
                ),
                "special_price_window_end": helper_state(
                    "input_datetime.load_optimizer_special_price_window_end"
                ),
                "special_price_window_price": float(
                    helper_state(
                        "input_number.load_optimizer_special_price_window_price",
                        0,
                    )
                    or 0
                ),
                "special_price_window_label": (
                    "Octopus special price"
                    if str(
                        helper_state(
                            "input_text.load_optimizer_special_price_window_label",
                            "Octopus special price",
                        )
                    ).lower()
                    in UNKNOWN_STATES
                    else helper_state(
                        "input_text.load_optimizer_special_price_window_label",
                        "Octopus special price",
                    )
                ),
                "last_auto_negative_price_request": helper_state(
                    "input_datetime.load_optimizer_1_last_auto_negative_price_request"
                ),
                "last_auto_normal_request": helper_state(
                    "input_datetime.load_optimizer_1_last_auto_normal_request"
                ),
            }
        )
        override = helpers.get(
            "input_select.load_optimizer_1_override_program",
            {},
        )
        options = override.get("attributes", {}).get("options") or []
        self.program_options = list(dict.fromkeys(["engine", *options]))
        for key, entity_id in LEGACY_CONFIG_HELPERS.items():
            value = helper_state(entity_id, "")
            if str(value).lower() not in UNKNOWN_STATES:
                self.config[key] = str(value)

    async def async_start(self) -> None:
        """Start shadow evaluation and native event tracking."""
        self._stopping = False
        await self.async_load()
        watched = {
            "sensor.load_optimizer_1_cycle_state",
            "sensor.load_optimizer_1_overnight_recommendation",
            "sensor.load_optimizer_1_negative_price_recommendation",
            "input_datetime.load_optimizer_1_must_finish_by",
        }
        watched.update(
            entity_id
            for key, entity_id in self.config.items()
            if key.endswith("sensor")
        )
        if self.config.get("bosch_program_select"):
            watched.add(self.config["bosch_program_select"])
        self._remove_listeners.append(
            async_track_state_change_event(
                self.hass,
                watched,
                self._async_state_changed,
            )
        )
        self._remove_listeners.append(
            async_track_time_interval(
                self.hass,
                self._async_interval,
                timedelta(minutes=1),
            )
        )
        await self.async_evaluate()

    async def async_stop(self) -> None:
        """Stop listeners and any pending execution task."""
        self._stopping = True
        self._door_opened_at = None
        for remove in self._remove_listeners:
            remove()
        self._remove_listeners.clear()
        await self._async_cancel_execution()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks)

    def _async_schedule_background(self, coroutine) -> None:
        """Keep event-triggered persistence inside this entry's lifecycle."""
        task = self.hass.async_create_task(coroutine)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _async_cancel_execution(self) -> None:
        """Drain a cancelled command sequence before changing its ownership."""
        task = self._execution_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    @callback
    def _async_state_changed(self, event: Event) -> None:
        if self._stopping:
            return
        entity_id = event.data.get("entity_id")
        new_state = event.data.get("new_state")
        old_state = event.data.get("old_state")
        if entity_id == self.config.get("bosch_operation_state_sensor") and new_state:
            if new_state.state == RUNNING_OPERATION and (
                not old_state or old_state.state != RUNNING_OPERATION
            ):
                self.state["capture_had_reported_run"] = True
                self._async_schedule_background(self.async_set(
                    "confirmed_cycle_started_at", new_state.last_changed.isoformat()
                ))
                self._async_schedule_background(self.async_set("door_opened_since_last_cycle", False))
        if entity_id == self.config.get("bosch_door_sensor"):
            previous = old_state.state if old_state else None
            current = new_state.state if new_state else None
            if current in {"on", "open"} and previous in {"off", "closed"}:
                self._door_opened_at = None if self._is_running() else datetime.now(timezone.utc)
            elif current in {"off", "closed"} and previous in {"on", "open"}:
                opened_at, self._door_opened_at = self._door_opened_at, None
                if opened_at is not None:
                    seconds = (datetime.now(timezone.utc) - opened_at).total_seconds()
                    qualifies = seconds >= self.door_open_minimum_minutes * 60
                    self._record_schedule_event(
                        "door_closed", "door_loading_duration_met" if qualifies else "door_open_too_brief",
                        open_seconds=round(seconds, 1),
                    )
                    if qualifies:
                        self.state["door_opened_since_last_cycle"] = True
                    self._async_schedule_background(self._async_save())
            elif current not in {"on", "open"} or previous not in {"on", "open"}:
                self._door_opened_at = None
        if entity_id == "sensor.load_optimizer_1_cycle_state" and new_state:
            if new_state.state == "running" and (not old_state or old_state.state != "running"):
                self.state["capture_had_reported_run"] = (
                    self._state(self.config.get("bosch_operation_state_sensor")) == RUNNING_OPERATION
                )
            if old_state and old_state.state == "running" and new_state.state == "idle":
                started = self._parse_datetime(getattr(old_state, "attributes", {}).get("capture_started_at"))
                self._async_schedule_background(self._async_record_cycle_end(started or old_state.last_changed))
        self._async_schedule_background(self.async_evaluate())

    async def _async_interval(self, now: datetime) -> None:
        await self.async_evaluate(now)

    async def async_set(self, key: str, value: Any) -> None:
        """Update and persist one native orchestration value."""
        if key in {"overnight_start", "overnight_end"}:
            if not isinstance(value, str) or len(value) != 5:
                raise ValueError("Use a local time in HH:MM format")
            parse_clock(value)
            other = self.overnight_time("end" if key == "overnight_start" else "start")
            if value == other:
                raise ValueError("The overnight start and finish must differ")
        if key == "door_open_minimum_minutes":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.5 <= value <= 60:
                raise ValueError("Door-open minimum must be between 0.5 and 60 minutes")
        self.state[key] = value
        await self._async_save()
        self._publish()
        if key in {"overnight_start", "overnight_end"}:
            await self.async_recalculate()
        if key in {"auto_mode_enabled", "auto_negative_price_enabled"}:
            await self.async_evaluate()

    async def async_request(self, mode: str, *, override: bool = False) -> None:
        """Capture a user request from a native button."""
        if self.state.get("start_recovery_required"):
            raise HomeAssistantError(explain_reason("start_confirmation_interrupted"))
        if self._stopping or self._cancelling or self.hass.is_stopping:
            raise HomeAssistantError("Appliance control is stopping; retry after it finishes")
        if self._execution_task and not self._execution_task.done():
            raise HomeAssistantError("Cancel the current start request before replacing it")
        if mode == "overnight" and not override:
            if not self.state.get("active"):
                raise HomeAssistantError("Activate native dishwasher control before scheduling a wash")
            if not (self.state.get("request") or {}).get("normal_wash"):
                self._new_normal_request(datetime.now(timezone.utc), automatic=False)
                await self._async_save()
                await self.async_recalculate()
            elif self.state["request"].get("automatic"):
                # Explicit permission supersedes the optional door rule while
                # preserving the same single wash and original window.
                self.state["request"].update(automatic=False, mode="overnight")
                await self._async_save()
            await self.async_evaluate()
            return
        recommendation = self._recommendation(mode)
        selected_override = (
            override
            and self.state.get("override_program") not in {None, "", "engine"}
        )
        manual_now_override = selected_override and mode == "now"
        attributes = recommendation.attributes if recommendation else {}
        program = (
            self.state.get("override_program")
            if selected_override
            else attributes.get("program") or (recommendation.state if recommendation else None)
        )
        options = attributes.get(
            "display_program_options" if override else "program_options", []
        ) or attributes.get("program_options", [])
        option = next(
            (
                item
                for item in options
                if item.get("program") == program
            ),
            {},
        )
        if not manual_now_override and not (selected_override and option) and (
            recommendation is None or attributes.get("status") != "ready"
        ):
            await self._async_outcome(
                "blocked", mode, program, "recommendation_not_ready",
                f"No ready {mode} recommendation is available.",
            )
            return
        if mode == "now":
            start_time = datetime.now(timezone.utc)
            option_start = self._parse_datetime(option.get("start"))
            option_finish = self._parse_datetime(option.get("finish"))
            start = start_time.isoformat()
            finish = (
                (start_time + (option_finish - option_start)).isoformat()
                if option_start and option_finish and option_finish > option_start else None
            )
        elif selected_override and not option:
            await self._async_outcome(
                "blocked", mode, program, "selected_program_not_available_in_window",
                f"No {mode} plan is available for {program}; choose another window or an explicit start now.",
            )
            return
        else:
            start = option.get("start") or attributes.get("start")
            finish = option.get("finish") or attributes.get("finish")
        self.state["request"] = {
            "mode": mode,
            "program": program,
            "start": start,
            "finish": finish,
            "explicit_program_override": override,
            "automatic": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        quote = option or (attributes if attributes.get("program") == program else {})
        # Start Now can move the actual request outside the quoted interval.
        self.state["request"].update(self._recommendation_evidence(
            attributes, quote, include_selection=not override,
        ))
        self.state["execution_status"] = "queued"
        self.state["last_message"] = f"Queued {program} for {start}."
        self._record_schedule_event("queued", "user_request_queued", program=program, start=start)
        await self._async_save()
        self._publish()
        await self.async_evaluate()

    def _recommendation_quote(self, option: dict[str, Any]) -> dict[str, Any] | None:
        program = option.get("program")
        cost = option.get("cost_pence")
        start = self._parse_datetime(option.get("start"))
        finish = self._parse_datetime(option.get("finish"))
        if (
            isinstance(program, str) and 0 < len(program) <= 100
            and type(cost) in (int, float) and -float("inf") < cost < float("inf")
            and start and finish and finish > start
        ):
            return {"program": program, "start": start.isoformat(),
                    "finish": finish.isoformat(), "estimated_cost_pence": cost}
        return None

    def _recommendation_evidence(self, attributes: dict, quote: dict, *, include_selection: bool = True) -> dict:
        saved = self._recommendation_quote(quote) if attributes.get("status") == "ready" else None
        if saved is None:
            return {}
        reason = attributes.get("reason")
        intent = attributes.get("intent")
        if (include_selection and intent in ("overnight", "negative_price")
                and saved == self._recommendation_quote(attributes)):
            if intent == "overnight" and reason in ("best_overnight", "cheapest_start_in_window_late_finish"):
                saved["overnight_selection_reason"] = reason
            benefit = attributes.get("net_benefit_pence")
            if (intent == "negative_price" and reason == "best_negative_price_net_benefit"
                    and attributes.get("positive_net_benefit") is True
                    and type(benefit) in (int, float) and 0 < benefit < float("inf")):
                saved["estimated_net_benefit_pence"] = benefit
            if rates := self._quote_tariff_evidence(attributes.get("tariff_evidence"), saved):
                saved["tariff_evidence"] = rates
        # The quoted option may differ from the automatic selection. Never borrow its model.
        saved.update(model_evidence(quote))
        if observed := observed_options(attributes.get("observed_options")):
            saved["observed_options"] = observed
        for key in ("energy_kwh", "energy_cost_pence"):
            value = quote.get(key)
            if (type(value) in (int, float) and -float("inf") < value < float("inf")
                    and (key != "energy_kwh" or value > 0)):
                saved[key] = value
        evidence = {"recommendation_quote": saved}
        alternatives = []
        seen = {saved["program"]}
        for candidate in attributes.get("program_options") or ():
            if not isinstance(candidate, dict):
                continue
            alternative = self._recommendation_quote(candidate)
            if alternative is None or alternative["program"] in seen:
                continue
            alternatives.append(alternative)
            seen.add(alternative["program"])
            if len(alternatives) == 3:
                break
        if alternatives:
            evidence["recommendation_alternatives"] = alternatives
        return evidence

    def _quote_tariff_evidence(self, evidence: object, quote: dict) -> dict | None:
        """Keep a bounded, detached breakdown, never provider or event metadata."""
        if not isinstance(evidence, dict):
            return None
        count, periods = evidence.get("period_count"), evidence.get("periods")
        if (type(count) is not int or count < 1 or not isinstance(periods, list)
                or len(periods) != min(count, QUOTE_TARIFF_PERIOD_LIMIT)):
            return None

        def finite(value):
            return type(value) in (int, float) and -float("inf") < value < float("inf")

        cost_keys = ("energy_cost_pence", "non_energy_cost_pence")
        if not all(finite(evidence.get(key)) for key in cost_keys):
            return None
        start, finish = datetime.fromisoformat(quote["start"]), datetime.fromisoformat(quote["finish"])
        rows = []
        previous_end = start
        for period in periods:
            if not isinstance(period, dict):
                return None
            values = {key: period.get(key) for key in ("price_p_per_kwh", "energy_kwh", "energy_cost_pence")}
            source = period.get("rate_source", "contracted")
            if (not all(finite(value) for value in values.values()) or values["energy_kwh"] < 0
                    or source not in ("contracted", *QUOTE_TARIFF_OVERRIDE_SOURCES)):
                return None
            first = self._parse_datetime(period.get("start"))
            last = self._parse_datetime(period.get("end"))
            if not first or not last:
                return None
            first, last = max(start, first), min(finish, last)
            if first < previous_end or last <= first:
                return None
            rows.append({"start": first.isoformat(), "end": last.isoformat(), "rate_source": source, **values})
            previous_end = last
        totals = {key: evidence[key] for key in cost_keys}
        if finite(evidence.get("energy_kwh")) and evidence["energy_kwh"] >= 0:
            totals["energy_kwh"] = evidence["energy_kwh"]
        return {"period_count": count, "periods": rows, **totals}

    async def async_cancel(self) -> None:
        """Cancel a pending native request."""
        request = self.state.get("request") or {}
        self._cancelling = True
        try:
            await self._async_cancel_execution()
            await self._async_dismiss_normal_attention(request)
            self.state["request"] = None
            self.state["door_opened_since_last_cycle"] = False
            self.state["start_recovery_required"] = False
            await self._async_outcome(
                "cancelled",
                request.get("mode"),
                request.get("program"),
                "cancelled_by_user",
                "Pending dishwasher request cancelled. An already running wash is not stopped.",
            )
        finally:
            self._cancelling = False

    async def async_recalculate(self) -> None:
        """Request a fresh optimizer scan."""
        coordinator = getattr(self.hass, "data", {}).get(DOMAIN, {}).get(self.entry.entry_id)
        if coordinator:
            await coordinator.async_request_refresh()

    async def async_activate(self) -> None:
        """Disable package automations and enable native command ownership."""
        missing_config = [key for key in LEGACY_CONFIG_HELPERS if not self.config.get(key)]
        if missing_config:
            raise HomeAssistantError(
                f"Missing captured Bosch configuration: {', '.join(missing_config)}"
            )
        existing_automations = [
            entity_id
            for entity_id in LEGACY_AUTOMATION_IDS
            if self.hass.states.get(entity_id) is not None
        ]
        if (
            self.migration.status.get("status") != "prepared"
            and existing_automations
        ):
            raise HomeAssistantError(
                "Prepare orchestration migration before replacing package automations"
            )
        if existing_automations:
            await self.hass.services.async_call(
                "automation",
                "turn_off",
                {"entity_id": existing_automations, "stop_actions": True},
                blocking=True,
            )
        self.state["active"] = True
        self.state["execution_status"] = "idle"
        self.state["last_message"] = "Native orchestration activated."
        await self._async_save()
        self._publish()
        await self.async_evaluate()

    async def async_deactivate(self) -> None:
        """Return command ownership to the package automations."""
        self.state["active"] = False
        await self._async_cancel_execution()
        await self._async_dismiss_normal_attention(self.state.get("request") or {})
        self.state["request"] = None
        self.state["execution_status"] = "idle"
        await self._async_save()
        self._publish()
        existing_automations = [
            entity_id
            for entity_id in LEGACY_AUTOMATION_IDS
            if self.hass.states.get(entity_id) is not None
        ]
        if existing_automations:
            await self.hass.services.async_call(
                "automation",
                "turn_on",
                {"entity_id": existing_automations},
                blocking=True,
            )

    async def async_evaluate(self, now: datetime | None = None) -> None:
        """Evaluate shadow or active scheduling decisions."""
        if self._stopping or self._cancelling or self.hass.is_stopping:
            return
        now = now or datetime.now(timezone.utc)
        options_changed = self._refresh_program_options()
        normal_created = False
        if (self.state.get("active") and self.state.get("request") is None
                and not self.state.get("start_recovery_required")
                and self.state.get("auto_mode_enabled") and self.state.get("door_opened_since_last_cycle")
                and self._state("sensor.load_optimizer_1_cycle_state") == "idle" and not self._is_running()
                and not self._automatic_source_block() and self._overnight_window_unused(now)):
            self._new_normal_request(now, automatic=True)
            normal_created = True
        normal_changed = await self._async_refresh_normal_request(now) if self.state.get("active") else False
        plan_changed = self._refresh_automatic_overnight_request(now) if self.state.get("active") else False
        decision = self._automatic_decision(now)
        changed = decision != self.state.get("shadow_decision")
        save_required = changed or options_changed or plan_changed or normal_created or normal_changed
        self.state["shadow_decision"] = decision
        if changed:
            self._record_schedule_event(
                "decision", decision.get("reason", "automatic_request_available"),
                now=now, **{key: value for key, value in decision.items() if key != "reason"},
            )
        if not self.state.get("active"):
            if save_required:
                await self._async_save()
            self._publish()
            return
        if self.state.get("request") is None and decision.get("action") == "queue":
            recommendation = self._recommendation(decision["mode"])
            if recommendation:
                self.state["request"] = {
                    "mode": decision["request_mode"],
                    "program": decision["program"],
                    "start": recommendation.attributes.get("start"),
                    "finish": recommendation.attributes.get("finish"),
                    "explicit_program_override": False,
                    "automatic": True,
                    "created_at": now.isoformat(),
                    "cost_pence": recommendation.attributes.get("cost_pence"),
                    "net_benefit_pence": recommendation.attributes.get("net_benefit_pence"),
                    "operating_cost_breakdown": deepcopy(recommendation.attributes.get("operating_cost_breakdown")),
                    "unconfigured_costs": list(recommendation.attributes.get("unconfigured_costs", [])),
                    "planning_coverage": recommendation.attributes.get("overnight_planning_coverage", {}),
                }
                if decision["mode"] == "negative_price":
                    self.state["request"].update(self._recommendation_evidence(
                        recommendation.attributes, recommendation.attributes,
                    ))
                self.state["execution_status"] = "queued"
                self.state[
                    "last_auto_negative_price_request"
                    if decision["request_mode"] == "negative_price"
                    else "last_auto_normal_request"
                ] = now.isoformat()
                self._record_schedule_event(
                    "queued", "automatic_request_queued", now=now,
                    program=decision["program"], start=recommendation.attributes.get("start"),
                )
                save_required = True
        if save_required:
            await self._async_save()
        request = self.state.get("request")
        if (request and not self._stopping and not self._cancelling
                and (not request.get("normal_wash") or self.state.get("execution_status") == "queued")
                and self._request_due(request, now)):
            if not self._execution_task or self._execution_task.done():
                self._execution_task = self.hass.async_create_task(
                    self._async_execute(dict(request)),
                )
        self._publish()

    def _overnight_planning_block(self, recommendation: Any) -> str | None:
        coverage = recommendation.attributes.get("overnight_planning_coverage", {}) if recommendation else {}
        if coverage.get("complete") is not True:
            return ("overnight_search_horizon_incomplete" if coverage.get("search_complete") is False
                    else "overnight_tariff_coverage_incomplete")
        return None

    def _refresh_automatic_overnight_request(self, now: datetime) -> bool:
        """Follow revised plans only before an automatic overnight start is committed."""
        request = self.state.get("request") or {}
        start = self._parse_datetime(request.get("start"))
        if (request.get("normal_wash") or request.get("mode") != "automatic" or request.get("automatic") is False
                or self.state.get("execution_status") != "queued" or not start
                or now >= start - timedelta(minutes=OVERNIGHT_PLAN_FREEZE_MINUTES)
                or self._execution_task and not self._execution_task.done()
                or self._state("sensor.load_optimizer_1_cycle_state") != "idle" or self._is_running()
                or not self.state.get("auto_mode_enabled")
                or not self.state.get("door_opened_since_last_cycle") or self._automatic_source_block()):
            return False
        recommendation = self._recommendation("overnight")
        if (not recommendation or recommendation.attributes.get("status") != "ready"
                or not self._recommendation_confident(recommendation)
                or self._overnight_planning_block(recommendation)):
            return False
        attributes = recommendation.attributes
        coverage = attributes["overnight_planning_coverage"]
        window_start = self._parse_datetime(coverage.get("window_start"))
        window_end = self._parse_datetime(coverage.get("window_end"))
        next_start = self._parse_datetime(attributes.get("start"))
        finish = self._parse_datetime(attributes.get("finish"))
        if (not window_start or not window_end or not next_start or not finish
                or not window_start <= start < window_end
                or not max(now, window_start) <= next_start < window_end or finish <= next_start):
            return False
        plan = {"program": attributes.get("program") or recommendation.state,
                "start": attributes.get("start"), "finish": attributes.get("finish"),
                "cost_pence": attributes.get("cost_pence")}
        if all(request.get(key) == value for key, value in plan.items()):
            return False
        self.state["request"] = {**request, **plan, "planning_coverage": coverage,
                                 "replanned_at": now.isoformat()}
        self.state["last_message"] = f"Updated automatic overnight plan: {plan['program']} at {plan['start']}."
        self._record_schedule_event(
            "replanned", "overnight_recommendation_updated", now=now,
            previous_program=request.get("program"), previous_start=request.get("start"),
            previous_cost_pence=request.get("cost_pence"), **plan,
        )
        return True

    def _automatic_decision(self, now: datetime) -> dict[str, Any]:
        if self.state.get("start_recovery_required"):
            return {"action": "wait", "reason": "start_confirmation_interrupted"}
        if self.state.get("request") is not None:
            return {"action": "wait", "reason": "request_already_pending"}
        if self._state("sensor.load_optimizer_1_cycle_state") != "idle":
            return {"action": "wait", "reason": "appliance_not_idle"}
        if reason := self._automatic_source_block():
            return {"action": "wait", "reason": reason}
        negative = self._recommendation("negative_price")
        negative_wait = None
        if self.state.get("auto_negative_price_enabled"):
            if not negative or negative.attributes.get("status") != "ready":
                reported = negative.attributes.get("reason") if negative else None
                reason = reported if reported in {
                    "maximum_runs_per_window_reached", "negative_run_history_incomplete", "no_positive_net_benefit",
                } else "negative_price_recommendation_not_ready"
            elif negative.attributes.get("positive_net_benefit") is not True:
                reason = "no_positive_net_benefit"
            elif negative.attributes.get("ready_to_start") is not True:
                reason = "negative_window_not_started"
            elif not self._recommendation_confident(negative):
                reason = "negative_price_confidence_below_threshold"
            elif self._negative_retry_after(now):
                # Do not reserve an overnight request during a usable window's retry wait.
                return {"action": "wait", "mode": "negative_price", "reason": "negative_price_retry_cooldown"}
            else:
                return {
                    "action": "queue", "mode": "negative_price", "request_mode": "negative_price",
                    "program": negative.attributes.get("program") or negative.state,
                }
            negative_wait = {"action": "wait", "mode": "negative_price", "reason": reason}
        overnight = self._recommendation("overnight")
        if not self.state.get("auto_mode_enabled"):
            return negative_wait or {"action": "wait", "reason": "automatic_overnight_mode_off"}
        if not self.state.get("door_opened_since_last_cycle"):
            return {"action": "wait", "reason": "door_not_opened_since_last_cycle"}
        if reason := self._overnight_planning_block(overnight):
            return {"action": "wait", "reason": reason}
        if not overnight or overnight.attributes.get("status") != "ready":
            return {"action": "wait", "reason": "overnight_recommendation_not_ready"}
        if not self._recommendation_confident(overnight):
            return {"action": "wait", "reason": "confidence_below_threshold"}
        if not self._overnight_window_unused(now):
            return {"action": "wait", "reason": "automatic_window_already_used"}
        return {
            "action": "queue",
            "mode": "overnight",
            "request_mode": "automatic",
            "program": overnight.attributes.get("program") or overnight.state,
        }

    async def _async_execute(self, request: dict[str, Any]) -> None:
        mode = request.get("mode")
        program = request.get("program")
        if not await self._async_start_allowed(request):
            return
        start = self._parse_datetime(request.get("start"))
        if start and datetime.now(timezone.utc) > start + timedelta(minutes=30):
            self.state["request"] = None
            await self._async_outcome(
                "expired",
                mode,
                program,
                "stale_request",
                "The queued start time is more than 30 minutes old.",
            )
            return
        self.state["execution_status"] = "commanding"
        self.state["last_attempt"] = datetime.now(timezone.utc).isoformat()
        self.state["last_start_decision_snapshot"] = {
            "action": "execute",
            "build_version": APP_VERSION,
            "captured_at": self.state["last_attempt"],
            "request": deepcopy(request),
        }
        self._publish()
        program_key = str(program)
        if not program_key.startswith(PROGRAM_PREFIX):
            program_key = f"{PROGRAM_PREFIX}{program_key}"
        select_entity = self.config["bosch_program_select"]
        options = (self.hass.states.get(select_entity).attributes.get("options", [])
                   if self.hass.states.get(select_entity) else [])
        if program_key not in options:
            self.state["request"] = None
            await self._async_outcome(
                "blocked",
                mode,
                program,
                "program_not_selectable",
                f"{program_key} is not available on the Bosch program selector.",
            )
            return
        snapshot = self.state["last_start_decision_snapshot"]
        try:
            await self._async_save()
            stored_state = await self._async_committed_start_state()
        except (OSError, HomeAssistantError, ValueError):
            stored_state = None
        if self._stopping or self._cancelling or self.hass.is_stopping or not self.state.get("active"):
            return
        if (not isinstance(stored_state, dict) or stored_state.get("execution_status") != "commanding"
                or stored_state.get("last_start_decision_snapshot") != snapshot):
            self.state["request"] = None
            self.state["door_opened_since_last_cycle"] = False
            reason = "start_reservation_not_saved"
            await self._async_outcome("blocked", mode, program, reason, explain_reason(reason))
            return
        # A disk read can yield to door, mode and other source changes.
        if not await self._async_start_allowed(request):
            return
        try:
            await self._async_call(
                "switch",
                "turn_on",
                {"entity_id": self.config["bosch_power_switch"]},
                ignore_error=True,
            )
            await asyncio.sleep(15)
            if not await self._async_start_allowed(request, recheck=True):
                return
            await self._async_call(
                "select",
                "select_option",
                {"entity_id": select_entity, "option": program_key},
            )
            await asyncio.sleep(5)
            if not await self._async_start_allowed(request, recheck=True):
                return
            if self._state(select_entity) != program_key:
                self.state["request"] = None
                await self._async_outcome(
                    "blocked", mode, program, "programme_selection_unconfirmed",
                    "The appliance did not confirm the requested programme. No start command was sent.",
                )
                return
            self._record_schedule_event("attempted", "start_button_attempt")
            await self._async_call(
                "button",
                "press",
                {"entity_id": self.config["bosch_start_button"]},
                ignore_error=True,
            )
            await asyncio.sleep(20)
            if not self._is_running():
                if not await self._async_start_allowed(request, recheck=True):
                    return
                self._record_schedule_event("attempted", "alternative_start_attempt")
                await self._async_call(
                    "home_connect_alt",
                    "start_program",
                    {
                        "validate": True,
                        "device_id": self.config["bosch_device_id"],
                        "program_key": program_key,
                    },
                    ignore_error=True,
                )
            await asyncio.sleep(20)
            if not self._is_running():
                if not await self._async_start_allowed(request, recheck=True):
                    return
                self._record_schedule_event("attempted", "native_start_attempt")
                await self._async_call(
                    "home_connect",
                    "start_program",
                    {
                        "validate": True,
                        "device_id": self.config["bosch_device_id"],
                        "program_key": program_key,
                    },
                    ignore_error=True,
                )
            await asyncio.sleep(120)
        except (HomeAssistantError, ValueError) as error:
            self.state["request"] = None
            await self._async_outcome(
                "failed",
                mode,
                program,
                "command_error",
                f"Dishwasher start command failed ({type(error).__name__}).",
            )
            return
        self.state["request"] = None
        if self._is_running():
            self.state["door_opened_since_last_cycle"] = False
            await self._async_outcome(
                "confirmed",
                mode,
                program,
                "start_confirmed",
                f"Dishwasher program {program} started successfully.",
            )
        else:
            await self._async_outcome(
                "failed",
                mode,
                program,
                "not_running_after_start",
                f"Dishwasher program {program} did not enter a running state.",
            )

    async def _async_start_allowed(self, request: dict[str, Any], *, recheck: bool = False) -> bool:
        if (self._stopping or self._cancelling or self.hass.is_stopping or not self.state.get("active")
                or self.state.get("start_recovery_required")):
            return False
        if request.get("normal_wash"):
            self._capture_request_deadline(request, datetime.now(timezone.utc))
        mode, program = request.get("mode"), request.get("program")
        automatic = request.get("automatic")
        if not isinstance(automatic, bool):
            # Persisted pre-upgrade negative-price requests did not record origin.
            automatic = mode in {"automatic", "negative_price"}
        def paused_reason() -> str | None:
            if not automatic:
                return None
            if mode == "negative_price":
                return None if self.state.get("auto_negative_price_enabled") else "automatic_negative_price_mode_off"
            return None if self.state.get("auto_mode_enabled") else "automatic_overnight_mode_off"

        # Automatic preflight prices this request; a published fit may describe another programme.
        reason = paused_reason() or self._safety_block(
            mode, program, explicit_override=bool(request.get("explicit_program_override")),
            check_negative_fit=not automatic, require_door_permission=bool(automatic),
        )
        if request.get("normal_wash"):
            now = datetime.now(timezone.utc)
            if not self._request_due(request, now):
                reason = "outside_authorised_start_window"
            elif not reason and self._overnight_planning_block(self._recommendation("overnight")):
                reason = "overnight_tariff_coverage_incomplete"
        if not reason and (automatic or request.get("normal_wash")):
            reason = self._automatic_source_block()
            if not reason:
                if self._automatic_preflight is None:
                    reason = "automatic_preflight_unavailable"
                else:
                    try:
                        reason = await self._automatic_preflight(request)
                    except Exception as error:
                        LOGGER.warning("Automatic source preflight failed (%s)", type(error).__name__)
                        reason = "automatic_preflight_unavailable"
            if self._stopping or self._cancelling or self.hass.is_stopping or not self.state.get("active"):
                return False
            if not reason:
                reason = paused_reason() or self._safety_block(mode, program, explicit_override=False, check_negative_fit=False,
                                            require_door_permission=bool(automatic))
            if not reason and request.get("normal_wash") and not self._request_due(request, datetime.now(timezone.utc)):
                reason = "outside_authorised_start_window"
        if reason:
            if request.get("normal_wash") and not recheck and reason in {"door_open", "door_state_unavailable"}:
                saved = self.state.get("request")
                if saved and saved.get("created_at") == request.get("created_at"):
                    self.state["execution_status"] = "awaiting_plan"
                    saved["door_blocked_start"] = request.get("start")
                    await self._async_normal_attention(saved, reason,
                        f"{explain_reason(reason)} Planning can resume inside the original start window.")
                    await self._async_save()
                    self._publish()
                    return False
            if (request.get("normal_wash") and not recheck
                    and reason == "automatic_overnight_mode_off"):
                saved = self.state.get("request")
                if saved and saved.get("created_at") == request.get("created_at"):
                    self.state["execution_status"] = "awaiting_plan"
                    saved["waiting_reason"] = reason
                    await self._async_save()
                    self._publish()
                    return False
            if (request.get("normal_wash") and not recheck
                    and ("tariff" in reason or "fully_priced" in reason)):
                saved = self.state.get("request")
                if saved and saved.get("created_at") == request.get("created_at"):
                    self.state["execution_status"] = "awaiting_plan"
                    saved["price_failure_revision"] = self._overnight_revision()
                    await self._async_normal_attention(saved, reason,
                        "Dishwasher prices could not be verified before starting. The request will resume inside its original window when prices return.")
                    await self._async_save()
                    self._publish()
                    return False
            if (request.get("normal_wash") and not recheck and reason in {
                    "normal_wash_outside_schedule_constraints", "normal_wash_schedule_constraint_unavailable"}):
                saved = self.state.get("request")
                if saved and saved.get("created_at") == request.get("created_at"):
                    self.state["execution_status"] = "awaiting_plan"
                    saved["constraint_failure_revision"] = self._overnight_revision()
                    deadline = saved.get("latest_finish_utc") or "not recorded"
                    await self._async_normal_attention(saved, reason,
                        f"{explain_reason(reason)} Applicable finish deadline: {deadline}.")
                    await self._async_save()
                    self._publish()
                    return False
            self.state["request"] = None
            await self._async_outcome("blocked", mode, program, reason, explain_reason(reason))
            return False
        return True

    def _automatic_source_block(self) -> str | None:
        status = self.hass.states.get("sensor.load_optimizer_1_status")
        if status and status.state == "source_unavailable":
            return "power_source_unavailable"
        cost = self.hass.states.get("sensor.load_optimizer_1_cost_status")
        attributes = cost.attributes if cost else {}
        if attributes.get("blocked_window_source_ready") is False:
            return "blocked_window_source_unavailable"
        for entity in str(attributes.get("blocked_window_entity") or "").split(","):
            if entity.strip() and self._state(entity.strip()).strip().casefold() in UNKNOWN_STATES:
                return "blocked_window_source_unavailable"
        return None

    def _safety_block(
        self,
        mode: str | None,
        program: str | None,
        *,
        explicit_override: bool = False,
        check_negative_fit: bool = True,
        require_door_permission: bool = True,
    ) -> str | None:
        if not program or str(program).lower() in UNKNOWN_STATES:
            return "program_missing"
        if self._state(self.config.get("bosch_operation_state_sensor")) == "BSH.Common.EnumType.OperationState.DelayedStart":
            return "appliance_delayed_start_pending"
        if self._is_running():
            return "appliance_already_running"
        checks = {
            "dishwasher_not_connected": self.config.get("bosch_connected_sensor"),
            "remote_control_disabled": self.config.get("bosch_remote_control_sensor"),
            "remote_start_disabled": self.config.get("bosch_remote_start_sensor"),
        }
        for reason, entity_id in checks.items():
            if self._state(entity_id) != STATE_ON:
                return reason
        door_state = self._state(self.config.get("bosch_door_sensor"))
        if door_state in {"on", "open"}:
            return "door_open"
        if door_state not in {"off", "closed"}:
            return "door_state_unavailable"
        if mode == "negative_price" and check_negative_fit:
            recommendation = self._recommendation("negative_price")
            if not recommendation or recommendation.attributes.get("positive_net_benefit") is not True:
                return "no_positive_net_benefit"
            if (
                recommendation
                and recommendation.attributes.get(
                    "power_hungry_window_fits_negative_price"
                )
                is not True
            ):
                return "power_hungry_window_outside_negative_price"
        if (
            require_door_permission and mode != "negative_price"
            and not (mode == "now" and explicit_override)
            and not self.state.get("door_opened_since_last_cycle")
        ):
            return "door_not_opened_since_last_cycle"
        return None

    async def async_accept_capture_scan(self, entities: dict) -> None:
        """Read measurements from one completed scan before HA publishes individual sensors."""
        self._capture_scan = {}
        for suffix in ("last_profile", "last_discarded_cycle"):
            payload = entities.get(f"sensor.load_optimizer_1_{suffix}") or {}
            if payload.get("state") == "ready":
                self._capture_scan[suffix] = payload.get("attributes") or {}

        # Repair only the latest unmatched completion, never an unrelated older forecast.
        history = self.state.get("cycle_comparison_history") or []
        if not history or not isinstance(history[0], dict) or history[0].get("measurement") is not None:
            return
        row = history[0]
        forecast = row.get("forecast")
        reported = self._parse_datetime(row.get("capture_started_at"))
        recorded = self._parse_datetime(row.get("completion_recorded_at"))
        if (not reported or not recorded or not isinstance(forecast, dict)
                or reported != self._parse_datetime(self.state.get("last_completed_capture_start"))):
            return
        started, measurement = self._capture_measurement(reported, recorded)
        if (not measurement or not measurement["program"] or measurement["program"] != forecast.get("program")
                or measurement["exclusion_reason"] or measurement["energy_kwh"] is None):
            return
        repaired = {**row, "capture_started_at": started.isoformat(), "measurement": measurement}
        self.state["cycle_comparison_history"] = [repaired, *history[1:]]
        await self._async_save()

    def _capture_measurement(self, capture_started_at: datetime, now: datetime) -> tuple[datetime, dict | None]:
        for suffix in ("last_profile", "last_discarded_cycle"):
            if self._capture_scan is None:
                sensor = self.hass.states.get(f"sensor.load_optimizer_1_{suffix}")
                attrs = sensor.attributes if sensor and sensor.state == "ready" else {}
            else:
                attrs = self._capture_scan.get(suffix, {})
            start = self._parse_datetime(attrs.get("start"))
            finish = self._parse_datetime(attrs.get("finish"))
            if not start or not finish or not start <= capture_started_at <= finish <= now:
                continue
            if capture_started_at - start > timedelta(seconds=30):
                continue
            return start, {key: attrs.get(key) for key in (
                "program", "finish", "runtime_minutes", "energy_kwh", "energy_source",
                "energy_sensor_delta_kwh", "energy_sensor_status", "exclusion_reason", "electricity_cost_pence",
            )}
        return capture_started_at, None

    def _record_cycle_comparison(self, capture_started_at: datetime, now: datetime) -> None:
        measured_start, measurement = self._capture_measurement(capture_started_at, now)
        snapshot = self.state.get("last_start_decision_snapshot") or {}
        identity = confirmed_capture_program({
            "instance_id": "1",
            "program_execution_evidence": {
                "attempt": self.state.get("last_attempt"),
                "snapshot": snapshot,
                "history": self.state.get("run_history") or [],
            },
        }, measured_start, now)
        forecast = None
        if identity and (not measurement or measurement["program"] in (identity["program"], "unknown", None)):
            request = snapshot["request"]
            quote = request.get("recommendation_quote") or {}
            tariff = quote.get("tariff_evidence") or {}
            periods = tariff.get("periods") or []
            forecast_energy = tariff.get("energy_kwh", quote.get("energy_kwh"))
            if forecast_energy is None and periods and len(periods) == tariff.get("period_count"):
                forecast_energy = round(sum(row["energy_kwh"] for row in periods), 6)
            forecast = {
                "program": identity["program"], "mode": request.get("mode"),
                "start": request.get("start"), "finish": request.get("finish"),
                "quoted_cost_pence": quote.get("estimated_cost_pence"),
                **model_evidence(quote),
                "electricity_cost_pence": tariff.get("energy_cost_pence", quote.get("energy_cost_pence")),
                "energy_kwh": forecast_energy,
                "attempt": identity["attempt"], "build_version": snapshot.get("build_version"),
            }
        history = self.state.get("cycle_comparison_history") or []
        self.state["cycle_comparison_history"] = [{
            "capture_started_at": measured_start.isoformat(),
            "completion_recorded_at": now.isoformat(),
            "forecast": forecast,
            "measurement": measurement,
        }, *history[:19]]

    async def _async_record_cycle_end(self, capture_started_at: datetime) -> None:
        last_capture = self._parse_datetime(self.state.get("last_completed_capture_start"))
        if last_capture is not None and capture_started_at <= last_capture:
            return
        operation = self._state(self.config.get("bosch_operation_state_sensor"))
        now = datetime.now(timezone.utc)
        learned_finish = self._parse_datetime(self._state("sensor.load_optimizer_1_last_finish"))
        if self._capture_scan is not None:
            learned_finish = self._parse_datetime(self._capture_scan.get("last_profile", {}).get("finish"))
        confirmed_start = self._parse_datetime(self.state.get("confirmed_cycle_started_at"))
        observed_run = self.state.pop("capture_had_reported_run", False)
        # A rejected power capture is not proof that the queued wash happened.
        if not (
            observed_run
            or learned_finish and learned_finish >= capture_started_at
            or confirmed_start and confirmed_start >= capture_started_at
        ):
            discarded = self.hass.states.get("sensor.load_optimizer_1_last_discarded_cycle")
            self._record_schedule_event(
                "capture_ignored", "capture_not_confirmed_as_wash",
                capture_started_at=capture_started_at.isoformat(),
                exclusion_reason=discarded.attributes.get("exclusion_reason") if discarded else None,
                pending_request_preserved=self.state.get("request") is not None,
            )
            await self._async_save()
            self._publish()
            return
        self._record_cycle_comparison(capture_started_at, now)
        self.state.update(
            {
                "request": None,
                "execution_status": "idle",
                "last_result": "completed",
                "last_reason": "cycle_state_returned_to_idle",
                "last_message": (
                    "Cycle completion confirmed by the running-to-idle transition; "
                    f"operation={operation}."
                ),
                "last_cycle_completed_at": now.isoformat(),
                "last_completed_capture_start": capture_started_at.isoformat(),
                "last_cycle_operation_state": operation,
                "last_outcome_at": now.isoformat(),
                "door_opened_since_last_cycle": False,
            }
        )
        self._record_schedule_event("completed", "cycle_state_returned_to_idle")
        await self._async_save()
        self._publish()

    async def _async_outcome(
        self,
        result: str,
        mode: str | None,
        program: str | None,
        reason: str,
        message: str,
        *,
        evidence: dict | None = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        self.state.update(
            {
                "execution_status": result,
                "last_result": result,
                "last_reason": reason,
                "last_message": message[:255],
                "last_program": program,
                "last_mode": mode,
                "last_outcome_at": now.isoformat(),
            }
        )
        history = list(self.state.get("run_history") or [])
        history.insert(
            0,
            {
                "timestamp": now.isoformat(),
                "mode": mode,
                "program": program,
                "result": result,
                "reason": reason,
                **({"evidence": evidence} if evidence else {}),
            },
        )
        self.state["run_history"] = history[:10]
        self._record_schedule_event(result, reason, program=program, message=message[:255])
        await self._async_save()
        self._publish()
        if result in {"blocked", "expired", "failed"}:
            await self.hass.services.async_call(
                "persistent_notification",
                "create",
                {
                    "notification_id": "load_optimizer_1_native_start",
                    "title": f"Dishwasher start {result}",
                    "message": message,
                },
                blocking=False,
            )

    async def _async_call(
        self,
        domain: str,
        service: str,
        data: dict[str, Any],
        *,
        ignore_error: bool = False,
    ) -> None:
        try:
            await self.hass.services.async_call(
                domain,
                service,
                data,
                blocking=True,
            )
        except (HomeAssistantError, ValueError):
            if not ignore_error:
                raise
            LOGGER.warning("Optional dishwasher command failed: %s.%s", domain, service)

    def _is_running(self) -> bool:
        return (
            self._state("sensor.load_optimizer_1_cycle_state") == "running"
            or self._state(self.config.get("bosch_operation_state_sensor"))
            == RUNNING_OPERATION
        )

    def _recommendation(self, mode: str):
        return self.hass.states.get(f"sensor.load_optimizer_1_{mode}_recommendation")

    def _recommendation_confident(self, recommendation) -> bool:
        threshold = self._confidence_threshold()
        confidence = float(recommendation.attributes.get("confidence", 0) or 0)
        if confidence >= float(threshold):
            return True
        decision_policy = recommendation.attributes.get("decision_policy") or {}
        selection_factors = decision_policy.get("selection_factors") or []
        return (
            "cooldown_rotation_active" in selection_factors
            and confidence >= min(float(threshold), COOLDOWN_CONFIDENCE_FLOOR)
        )

    def _confidence_threshold(self) -> float:
        threshold_state = self.hass.states.get("sensor.load_optimizer_1_schedule_status")
        value = threshold_state.attributes.get("confidence_threshold") if threshold_state else None
        try:
            threshold = float(value)
        except (TypeError, ValueError):
            return 20.0
        return threshold if 0 <= threshold <= 100 else 20.0

    def _negative_retry_after(self, now: datetime) -> datetime | None:
        previous = self._parse_datetime(self.state.get("last_auto_negative_price_request"))
        eligible = previous + timedelta(minutes=30) if previous else None
        return eligible if eligible and now < eligible else None

    def _overnight_eligible_after(self) -> datetime | None:
        previous = self._parse_datetime(self.state.get("last_auto_normal_request"))
        if previous is None:
            return None
        local_previous = dt_util.as_local(previous)
        cutoff = local_previous.replace(hour=16, minute=0, second=0, microsecond=0)
        if local_previous >= cutoff:
            cutoff += timedelta(days=1)
        return max(cutoff.astimezone(timezone.utc), previous + timedelta(hours=12))

    def _overnight_window_unused(self, now: datetime) -> bool:
        eligible = self._overnight_eligible_after()
        return eligible is None or now >= eligible

    def _request_due(self, request: dict[str, Any], now: datetime) -> bool:
        start = self._parse_datetime(request.get("start"))
        if request.get("normal_wash"):
            first = self._parse_datetime(request.get("window_start"))
            last = self._parse_datetime(request.get("window_end"))
            return bool(start and first and last and first <= now < last and start <= now)
        return start is None or start <= now + timedelta(minutes=1)

    @property
    def door_open_minimum_minutes(self) -> float:
        """Use a safe default for old or malformed stored settings."""
        value = self.state.get("door_open_minimum_minutes", 2.0)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0.5 <= value <= 60 else 2.0

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if not value or str(value).lower() in UNKNOWN_STATES:
            return None
        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _state(self, entity_id: str | None) -> str:
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.state if state else "unavailable"

    async def _async_save(self) -> None:
        await self.store.async_save(
            {
                "state": deepcopy(self.state),
                "config": dict(self.config),
                "program_options": list(self.program_options),
            }
        )

    async def _async_committed_start_state(self) -> dict | None:
        # Store.async_load can return a pending write before it reaches disk.
        stored = await self.hass.async_add_executor_job(load_json_object, self.store.path)
        if stored.get("version") != STORE_VERSION or stored.get("key") != self.store.key:
            return None
        data = stored.get("data")
        return data.get("state") if isinstance(data, dict) else None

    def _record_schedule_event(self, event: str, reason: str, *, now=None, **detail) -> None:
        item = {"timestamp": (now or datetime.now(timezone.utc)).isoformat(),
                **detail, "event": event, "reason": reason,
                "description": detail.get("message") or explain_reason(reason)}
        self.state["schedule_events"] = [item, *self.state.get("schedule_events", [])][:20]
        LOGGER.info("Dishwasher scheduling: %s (%s)", event, reason)

    def commissioning(self) -> dict[str, bool | None]:
        """Separate optional control from the latest per-appliance setup checks."""
        sensor = self.hass.states.get("sensor.load_optimizer_1_cost_status")
        checks = (sensor.attributes.get("commissioning") if sensor and
                  sensor.state not in UNKNOWN_STATES else None)
        result = {}
        for key in ("power", "learned", "policy", "prices", "recommendation"):
            value = checks.get(key) if isinstance(checks, dict) else None
            result[key] = value if isinstance(value, bool) else None
        result["control"] = bool(self.state.get("active"))
        return result

    def _publish(self) -> None:
        if self._update_callback:
            self._update_callback(self.status)

    @property
    def status(self) -> dict[str, Any]:
        """Return public native orchestration status."""
        return {
            **self.state,
            "configured": len(self.config) == len(LEGACY_CONFIG_HELPERS),
            "missing_config": sorted(
                key for key in LEGACY_CONFIG_HELPERS if not self.config.get(key)
            ),
            "program_options": self.program_options,
            "legacy_automations_enabled": sorted(
                entity_id
                for entity_id in LEGACY_AUTOMATION_IDS
                if self.hass.states.get(entity_id)
                and self.hass.states.get(entity_id).state == STATE_ON
            ),
            "remote_activation": self.remote_activation_status,
            "overnight_readiness": self.readiness("overnight"),
            "negative_price_readiness": self.readiness("negative_price"),
            "data_freshness": self.data_freshness,
            "automatic_plan_resilience": self.automatic_plan_resilience,
            "commissioning": self.commissioning(),
            "automation_explanation": self.automation_explanation,
        }

    @property
    def remote_activation_status(self) -> dict[str, Any]:
        required = {
            "connected": self.config.get("bosch_connected_sensor"),
            "remote_control": self.config.get("bosch_remote_control_sensor"),
            "remote_start": self.config.get("bosch_remote_start_sensor"),
        }
        values = {key: self._state(entity_id) for key, entity_id in required.items()}
        blockers = [key for key, value in values.items() if value != STATE_ON]
        power = self._state(self.config.get("bosch_power_switch"))
        status = "blocked" if blockers else (
            "ready" if power == STATE_ON else "ready_power_on_required"
        )
        return {"state": status, "blockers": blockers, "power": power, **values}

    def readiness(self, mode: str) -> dict[str, Any]:
        recommendation = self._recommendation(mode)
        request = self.state.get("request") or {}
        explicit_permission = mode == "overnight" and request.get("normal_wash") and request.get("automatic") is False
        blockers: list[str] = []
        warnings: list[str] = []
        if self.state.get("start_recovery_required"):
            blockers.append("start_confirmation_interrupted")
        if reason := self._automatic_source_block():
            blockers.append(reason)
        if self._state("sensor.load_optimizer_1_status") != "ready":
            blockers.append("optimizer_not_ready")
        if mode == "overnight" and (reason := self._overnight_planning_block(recommendation)):
            blockers.append(reason)
        if recommendation is None or recommendation.attributes.get("status") != "ready":
            blockers.append("recommendation_not_ready")
        elif not self._recommendation_confident(recommendation):
            blockers.append("confidence_below_threshold")
        elif (
            float(recommendation.attributes.get("confidence", 0) or 0)
            < self._confidence_threshold()
        ):
            warnings.append("confidence_relaxed_for_cooldown_rotation")
        if mode == "negative_price" and recommendation and recommendation.attributes.get("status") == "ready" and recommendation.attributes.get("positive_net_benefit") is not True:
            blockers.append("no_positive_net_benefit")
        blockers.extend(self.remote_activation_status["blockers"])
        if mode == "overnight" and not explicit_permission and not self.state.get("door_opened_since_last_cycle"):
            blockers.append("door_not_opened_since_last_cycle")
        if (
            mode == "negative_price"
            and recommendation
            and recommendation.attributes.get("reason")
            in {"maximum_runs_per_window_reached", "negative_run_history_incomplete", "no_positive_net_benefit"}
        ):
            blockers.append(recommendation.attributes["reason"])
        enabled_key = (
            "auto_mode_enabled"
            if mode == "overnight"
            else "auto_negative_price_enabled"
        )
        if not explicit_permission and not self.state.get(enabled_key):
            warnings.append("automatic_mode_off")
        if mode == "overnight" and request.get("normal_wash") and self.state.get("execution_status") == "awaiting_plan" and request.get("waiting_reason"):
            blockers.append(request["waiting_reason"])
        delayed_start = self._state(self.config.get("bosch_operation_state_sensor")) == "BSH.Common.EnumType.OperationState.DelayedStart"
        if delayed_start:
            blockers.append("appliance_delayed_start_pending")
        elif self._state("sensor.load_optimizer_1_cycle_state") != "idle":
            warnings.append("appliance_not_idle")
        if self.state.get("request"):
            warnings.append("request_already_pending")
        elif mode == "overnight" and self.state.get("auto_mode_enabled") and not self._overnight_window_unused(datetime.now(timezone.utc)):
            warnings.append("automatic_window_already_used")
        door = self._state(self.config.get("bosch_door_sensor"))
        if door in {"on", "open"}:
            blockers.append("door_open")
            warnings.append("door_currently_open")
        elif door not in {"off", "closed"}:
            blockers.append("door_state_unavailable")
        if (
            mode == "negative_price"
            and recommendation
            and recommendation.attributes.get("ready_to_start") is not True
        ):
            warnings.append("negative_window_not_started")
        retry_after = self._negative_retry_after(datetime.now(timezone.utc)) if mode == "negative_price" else None
        if retry_after and self.state.get("auto_negative_price_enabled"):
            warnings.append("negative_price_retry_cooldown")
        status = "red" if blockers else ("amber" if warnings else "green")
        return {
            "state": status,
            "blockers": sorted(set(blockers)),
            "warnings": sorted(set(warnings)),
            "blocker_messages": [explain_reason(code) for code in sorted(set(blockers))],
            "warning_messages": [explain_reason(code) for code in sorted(set(warnings))],
            "program": recommendation.attributes.get("program") if recommendation else None,
            "start": recommendation.attributes.get("start") if recommendation else None,
            "confidence": recommendation.attributes.get("confidence") if recommendation else None,
            "retry_eligible_after": retry_after.isoformat() if retry_after else None,
        }

    @property
    def automation_explanation(self) -> dict[str, Any]:
        """Explain the actual queue separately from a possible recommendation."""
        now = datetime.now(timezone.utc)
        request = self.state.get("request") or {}
        decision = self._automatic_decision(now)
        reason = decision.get("reason", "automatic_request_available")
        if request:
            mode = "negative_price" if request.get("mode") == "negative_price" else "overnight"
        else:
            mode = decision.get("mode") or (
                "negative_price" if self.state.get("auto_negative_price_enabled")
                and not self.state.get("auto_mode_enabled") else "overnight"
            )
        messages = REASON_MESSAGES
        state = "waiting"
        summary = messages.get(reason, "Waiting for the next scheduling evaluation.")
        action_required = None
        if not self.state.get("active"):
            state, reason = "inactive", "native_orchestration_inactive"
            summary = "Native automatic control is inactive; recommendations will not start the dishwasher."
        elif self._state(self.config.get("bosch_operation_state_sensor")) == "BSH.Common.EnumType.OperationState.DelayedStart":
            state, reason = "appliance_scheduled", "appliance_delayed_start_pending"
            summary = "The dishwasher's own delayed-start timer is set. It is waiting, not washing."
            action_required = "Use the dishwasher controls to change its timer. Load Optimizer will not replace it with a new start command."
            if request:
                action_required += " A separate optimizer request is still queued and remains subject to start-time safety checks."
        elif self._state(self.config.get("bosch_operation_state_sensor")) == RUNNING_OPERATION:
            state, reason = "running", "appliance_already_running"
            summary = "The dishwasher has confirmed it is washing. Cancelling a pending schedule will not stop this wash."
            if request:
                summary += " A separate wash request is still waiting."
        elif self.state.get("start_recovery_required"):
            state, reason = "attention_required", "start_confirmation_interrupted"
            summary = messages[reason]
            action_required = "Check the dishwasher, then press Cancel Schedule to clear the recovery hold."
        elif request and request.get("normal_wash") and self.state.get("execution_status") == "awaiting_plan":
            state, reason = "waiting", request.get("waiting_reason", "awaiting_plan")
            summary = messages.get(reason, "One wash is authorised; waiting for an eligible plan inside its start window.")
            action_required = summary if request.get("notified_reason") else None
        elif request:
            state, reason = "scheduled", "request_queued"
            summary = f"{request.get('program', 'Programme')} is queued for a start-time safety check."
            if request.get("normal_wash") or request.get("mode") == "automatic" and request.get("automatic") is not False:
                summary += " The plan can follow revised recommendations until two minutes before its saved start."
            if request.get("late_finish"):
                summary += " No eligible cycle fits completely; this plan starts inside the window and finishes afterwards."
            if self._request_due(request, now):
                state = "starting"
                summary = "The queued start is due; check the execution result for confirmation."
        elif self.state.get("last_result") in {"cancelled", "expired", "blocked", "failed"}:
            result = self.state["last_result"]
            state = result if result in {"cancelled", "expired"} else "attention_required"
            reason = self.state.get("last_reason") or result
            summary = self.state.get("last_message") or explain_reason(reason)
            if result in {"expired", "blocked", "failed"}:
                action_required = "Review the last request and readiness checks. Schedule one wash again if it is still needed."
        elif reason == "automatic_window_already_used":
            state = "attention_required"
            action_required = "Review the last request and result. Request a new overnight run explicitly if a wash is still needed."
        elif reason == "automatic_overnight_mode_off":
            state = "paused"
        elif reason == "appliance_not_idle":
            state = "capturing"
            summary = "An appliance cycle is being monitored; no new automatic request will be created."
        readiness = self.readiness(mode)
        recommendation = self._recommendation(mode)
        attributes = recommendation.attributes if recommendation else {}
        last_request_key = "last_auto_negative_price_request" if mode == "negative_price" else "last_auto_normal_request"
        previous = self._parse_datetime(self.state.get(last_request_key))
        eligible_after = readiness.get("retry_eligible_after")
        if mode == "overnight" and (eligible := self._overnight_eligible_after()) and now < eligible:
            eligible_after = eligible.isoformat()
        overnight = self._recommendation("overnight")
        coverage = overnight.attributes.get("overnight_planning_coverage") if overnight else None
        if not isinstance(coverage, dict):
            coverage = {}
        horizon_reason = "overnight_search_horizon_incomplete"
        if mode == "overnight" and horizon_reason in readiness["blockers"]:
            horizon_message = messages[horizon_reason]
            ready_at = self._parse_datetime(coverage.get("search_ready_at"))
            eligible_at = self._parse_datetime(eligible_after)
            if (not request and self.state.get("auto_mode_enabled")
                    and ready_at and eligible_at and now < eligible_at and ready_at <= eligible_at):
                planning_time = dt_util.as_local(eligible_at).strftime("%d %b at %H:%M %Z")
                horizon_message = f"The search window will reach the overnight period by the next automatic planning time, {planning_time}."
            elif coverage.get("search_shortfall_minutes") and "search_hours" in coverage:
                horizon_message = (
                    f"The {coverage['search_hours']}-hour search is "
                    f"{coverage['search_shortfall_minutes']} minutes short of covering the overnight window."
                )
            if reason == horizon_reason:
                summary = horizon_message
            blocker_messages = [horizon_message if code == horizon_reason else explain_reason(code)
                                for code in readiness["blockers"]]
        else:
            blocker_messages = readiness["blocker_messages"]
        return {
            "state": state, "mode": mode, "reason_code": reason, "summary": summary,
            "action_required": action_required,
            "permission_active": bool(request.get("normal_wash")),
            "request_state": self.state.get("execution_status") if request else None,
            "window_timezone": request.get("timezone") or self.schedule_config["tariff_timezone"],
            "settings_timezone": self.schedule_config["tariff_timezone"],
            "default_window_start": self.overnight_time("start"),
            "default_window_end": self.overnight_time("end"),
            "door_authorisation_enabled": bool(self.state.get("auto_mode_enabled")),
            "running_confirmed": self._state(self.config.get("bosch_operation_state_sensor")) == RUNNING_OPERATION,
            "queued_program": request.get("program"), "queued_start": request.get("start"),
            "queued_finish": request.get("finish"),
            "authorised_window_start": request.get("window_start"),
            "authorised_window_end": request.get("window_end"),
            "late_finish": request.get("late_finish", False),
            "plan_reason": request.get("plan_reason"),
            "queued_cost_pence": request.get("cost_pence"),
            "overnight_planning_coverage": coverage,
            "plan_freeze_minutes": OVERNIGHT_PLAN_FREEZE_MINUTES,
            "last_replanned_at": request.get("replanned_at"),
            "recommended_program": attributes.get("program"),
            "recommended_start": attributes.get("start"),
            "confidence": attributes.get("confidence"),
            "confidence_threshold": self._confidence_threshold(),
            "blockers": readiness["blockers"], "warnings": readiness["warnings"],
            "blocker_messages": blocker_messages,
            "warning_messages": readiness["warning_messages"],
            "automatic_eligible_after": eligible_after,
            "last_automatic_request": self.state.get(last_request_key),
            "last_start_attempt": self.state.get("last_attempt"),
            "last_result": self.state.get("last_result"),
            "last_result_message": self.state.get("last_message"),
            "last_result_at": self.state.get("last_outcome_at") or self.state.get("last_cycle_completed_at"),
            "recent_events": self.state.get("schedule_events", []),
            "timezone": self.hass.config.time_zone,
        }

    @property
    def data_freshness(self) -> dict[str, Any]:
        runtime = self.hass.states.get("sensor.load_optimizer_status")
        completed = runtime.attributes.get("last_scan_completed") if runtime else None
        parsed = self._parse_datetime(completed)
        age = (
            (datetime.now(timezone.utc) - parsed).total_seconds() / 60
            if parsed
            else None
        )
        return {
            "state": "unknown" if age is None else ("stale" if age > 7 else "fresh"),
            "last_scan_completed": completed,
            "age_minutes": round(age, 1) if age is not None else None,
            "stale_after_minutes": 7,
        }

    @property
    def automatic_plan_resilience(self) -> dict[str, Any]:
        request = self.state.get("request") or {}
        if request.get("mode") != "automatic":
            status = "idle"
        elif self.data_freshness["state"] != "fresh":
            status = "protected_attention_required"
        elif self._request_due(request, datetime.now(timezone.utc)):
            status = "executing_or_verifying"
        else:
            start = self._parse_datetime(request.get("start"))
            status = ("committed" if start and datetime.now(timezone.utc) >= start - timedelta(minutes=OVERNIGHT_PLAN_FREEZE_MINUTES)
                      else "replanning_enabled")
        return {
            "state": status,
            "plan_mode": request.get("mode", "none"),
            "planned_start": request.get("start"),
            "planned_finish": request.get("finish"),
            "optimizer_freshness": self.data_freshness["state"],
        }

    def legacy_state(self, entity_id: str) -> dict[str, Any] | None:
        """Expose native controls through old helper IDs during transition."""
        request = self.state.get("request") or {}
        program = self.state.get("last_program")
        program_key = (
            f"{PROGRAM_PREFIX}{program}"
            if program and not str(program).startswith(PROGRAM_PREFIX)
            else program
        )
        mapping = {
            "input_boolean.load_optimizer_1_auto_mode_enabled": (
                "on" if self.state.get("auto_mode_enabled") else "off"
            ),
            "input_boolean.load_optimizer_1_auto_negative_price_enabled": (
                "on" if self.state.get("auto_negative_price_enabled") else "off"
            ),
            "input_boolean.load_optimizer_1_door_opened_since_last_cycle": (
                "on" if self.state.get("door_opened_since_last_cycle") else "off"
            ),
            "input_boolean.load_optimizer_special_price_window_enabled": (
                "on" if self.state.get("special_price_window_enabled") else "off"
            ),
            "input_datetime.load_optimizer_special_price_window_start": self.state.get(
                "special_price_window_start"
            ),
            "input_datetime.load_optimizer_special_price_window_end": self.state.get(
                "special_price_window_end"
            ),
            "input_number.load_optimizer_special_price_window_price": self.state.get(
                "special_price_window_price"
            ),
            "input_text.load_optimizer_special_price_window_label": self.state.get(
                "special_price_window_label"
            ),
            "input_select.load_optimizer_1_override_program": self.state.get(
                "override_program"
            ),
            "input_select.load_optimizer_1_requested_mode": request.get("mode", "none"),
            "input_boolean.load_optimizer_1_explicit_program_override": (
                "on" if request.get("explicit_program_override") else "off"
            ),
            "input_text.load_optimizer_1_requested_program": request.get(
                "program", "none"
            ),
            "input_datetime.load_optimizer_1_requested_start": request.get("start"),
            "input_datetime.load_optimizer_1_requested_finish": request.get("finish"),
            "input_text.load_optimizer_1_scheduler_message": self.state.get(
                "last_message"
            ),
            "input_text.load_optimizer_1_start_attempt_status": self.state.get(
                "execution_status"
            ),
            "input_text.load_optimizer_1_start_attempt_message": self.state.get(
                "last_message"
            ),
            "input_text.load_optimizer_1_last_start_result": self.state.get(
                "last_result"
            ),
            "input_text.load_optimizer_1_last_start_failure_reason": self.state.get(
                "last_reason"
            ),
            "input_text.load_optimizer_1_last_start_reason_code": self.state.get(
                "last_reason"
            ),
            "input_text.load_optimizer_1_last_start_reason_detail": self.state.get(
                "last_message"
            ),
            "input_text.load_optimizer_1_last_start_program": program,
            "input_datetime.load_optimizer_1_last_start_attempt": self.state.get(
                "last_attempt"
            ),
            "input_text.load_optimizer_1_last_start_mode": self.state.get("last_mode"),
            "input_text.load_optimizer_1_last_start_program_key": program_key,
            "input_text.load_optimizer_1_last_start_selected_program": self._state(
                self.config.get("bosch_selected_program_sensor")
            ),
            "input_text.load_optimizer_1_last_start_operation_state": self._state(
                self.config.get("bosch_operation_state_sensor")
            ),
            "input_text.load_optimizer_1_last_start_readiness": self.remote_activation_status[
                "state"
            ],
            "input_text.load_optimizer_1_last_execution_event": self.state.get(
                "last_message"
            ),
            "input_text.load_optimizer_1_last_start_decision_snapshot": str(
                self.state.get("last_start_decision_snapshot") or {}
            )[:255],
            "input_text.load_optimizer_1_remote_start_blocked_programs": "",
        }
        mapping.update(
            {
                entity_id: self.config.get(key)
                for key, entity_id in LEGACY_CONFIG_HELPERS.items()
            }
        )
        if entity_id not in mapping:
            return None
        return {"state": mapping[entity_id], "attributes": {}}
