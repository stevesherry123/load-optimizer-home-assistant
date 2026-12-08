"""Data coordinator for Load Optimizer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from functools import partial
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_BATTERY_CAPACITY_ENTITY,
    CONF_BATTERY_ENTITY,
    CONF_CHARGE_POWER_KW,
    CONF_CHARGING_MODE,
    CONF_MAXIMUM_PRICE,
    DEFAULT_CHARGING_MODE,
    DEFAULT_MAXIMUM_PRICE,
    CONF_CHARGER_EFFICIENCY,
    CONF_CONNECTION_STATUS_ENTITY,
    CONF_LOAD_TYPE,
    CONF_PRICE_CAP_PAYMENT_METHOD,
    CONF_PRICE_CAP_REGION,
    CONF_READY_BY,
    CONF_SCAN_INTERVAL,
    CONF_SLOT_MINUTES,
    CONF_TARGET_PERCENT,
    CONF_TARGET_PERCENT_ENTITY,
    CONF_TARIFF_ENTITY,
    CONF_TARIFF_PRICE_UNIT,
    CONF_TARIFF_TIMEZONE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_PRICE_CAP_PAYMENT_METHOD,
    DEFAULT_TARIFF_TIMEZONE,
    DEFAULT_TARGET_PERCENT,
    DOMAIN,
    LOAD_TYPE_LEARNED_APPLIANCE,
)
from .legacy_runtime import LegacyRuntime
from .orchestration import NativeOrchestrator
from .orchestration_migration import OrchestrationMigration
from .optimizer.ev_charging import connection_is_available, deadline_from_ready_by, plan_ev_charge, state_float
from .optimizer.tariffs import tariff_periods_from_entity
from .price_cap import PriceCapManager
from .tariff_intelligence import get_service
from .narrative import OptionalNarrative

LOGGER = logging.getLogger(__name__)


class LoadOptimizerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinate one configured Load Optimizer load."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, *, local_timezone: tzinfo) -> None:
        data = {**entry.data, **entry.options}
        update_interval = DEFAULT_SCAN_INTERVAL
        if data.get(CONF_LOAD_TYPE) == LOAD_TYPE_LEARNED_APPLIANCE:
            update_interval = timedelta(seconds=int(data.get(CONF_SCAN_INTERVAL, 60)))
        super().__init__(
            hass,
            LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=update_interval,
        )
        self.config_entry = entry
        self.local_timezone = local_timezone
        self.price_cap_manager = PriceCapManager(hass, entry)
        self.tariff_intelligence = get_service(hass, data)
        self.narrative = OptionalNarrative(hass, self.async_publish_narrative)
        self.legacy_runtime = LegacyRuntime(hass) if data.get(CONF_LOAD_TYPE) == LOAD_TYPE_LEARNED_APPLIANCE else None
        self.orchestration_migration = (
            OrchestrationMigration(hass, entry)
            if data.get(CONF_LOAD_TYPE) == LOAD_TYPE_LEARNED_APPLIANCE
            else None
        )
        self.orchestrator = (
            NativeOrchestrator(hass, entry, self.orchestration_migration)
            if self.orchestration_migration is not None
            else None
        )
        if self.legacy_runtime and self.orchestrator:
            self.legacy_runtime.external_state_provider = self._orchestration_legacy_state
            self.orchestrator.set_automatic_preflight(self._async_automatic_start_block)
            self.legacy_runtime.schedule_config_provider = self.orchestrator.configure_schedule

    async def _async_automatic_start_block(self, request: dict[str, Any]) -> str | None:
        if self.legacy_runtime is None:
            return "automatic_configuration_unavailable"
        options = {**self.config_entry.data, **self.config_entry.options}
        return await self.legacy_runtime.async_automatic_start_block(options, request)

    async def _async_update_data(self) -> dict[str, Any]:
        data = {**self.config_entry.data, **self.config_entry.options}
        now = datetime.now(timezone.utc)
        price_cap = await self.price_cap_manager.async_status(
            region=data.get(CONF_PRICE_CAP_REGION),
            payment_method=data.get(
                CONF_PRICE_CAP_PAYMENT_METHOD,
                DEFAULT_PRICE_CAP_PAYMENT_METHOD,
            ),
            local_timezone=self.local_timezone,
            now_utc=now,
        )
        intelligence = await self.tariff_intelligence.async_status(price_cap, now)
        intelligence["narrative"] = self.narrative.snapshot(intelligence)
        if data.get(CONF_LOAD_TYPE) == LOAD_TYPE_LEARNED_APPLIANCE:
            if self.legacy_runtime is None or self.orchestration_migration is None or self.orchestrator is None:
                raise RuntimeError("Learned-appliance runtime was not initialized")
            await self.orchestration_migration.async_load()
            await self.orchestrator.async_load()
            result = await self.legacy_runtime.async_scan(data)
            await self.orchestrator.async_accept_capture_scan(result.entities)
            return {
                "mode": LOAD_TYPE_LEARNED_APPLIANCE,
                "status": result.status,
                "instance_count": result.instance_count,
                "published_entity_count": result.entity_count,
                "legacy_entities": result.entities,
                "legacy_instances": result.instances,
                "last_scan": result.last_scan,
                "message": result.message,
                "orchestration_migration": self.orchestration_migration.status,
                "orchestration": self.orchestrator.status,
                "price_cap": price_cap,
                "tariff_intelligence": intelligence,
            }

        tariff_entity = self._state_payload(data.get(CONF_TARIFF_ENTITY))
        try:
            if not tariff_entity or str(tariff_entity.get("state", "")).lower() in {"", "unknown", "unavailable", "none"}:
                raise ValueError("Tariff source unavailable")
            periods = await self.hass.async_add_executor_job(partial(tariff_periods_from_entity,
                tariff_entity or {},
                reference_utc=now,
                timezone_name=data.get(CONF_TARIFF_TIMEZONE),
                price_unit=data.get(CONF_TARIFF_PRICE_UNIT),
            ))
            tariff_error = None
        except (TypeError, ValueError) as error:
            periods = []
            tariff_error = str(error)

        battery_entity = self._state_payload(data.get(CONF_BATTERY_ENTITY))
        capacity_entity = self._state_payload(data.get(CONF_BATTERY_CAPACITY_ENTITY))
        target_entity = self._state_payload(data.get(CONF_TARGET_PERCENT_ENTITY))
        connection_entity = self._state_payload(data.get(CONF_CONNECTION_STATUS_ENTITY))

        target_percent = state_float(target_entity)
        if target_percent is None:
            target_percent = float(data.get(CONF_TARGET_PERCENT, DEFAULT_TARGET_PERCENT))

        try:
            deadline = await self.hass.async_add_executor_job(partial(deadline_from_ready_by,
                data.get(CONF_READY_BY), reference_utc=now,
                timezone_name=data.get(CONF_TARIFF_TIMEZONE),
            ))
        except (TypeError, ValueError):
            plan = {"status": "not_ready", "reason": "invalid_ready_by",
                    "summary": "The local charging deadline could not be resolved. Review Ready by and tariff timezone.",
                    "charging_mode": data.get(CONF_CHARGING_MODE, DEFAULT_CHARGING_MODE),
                    "target_reachable": False, "advisory_only": True, "cost_basis": "electricity_only",
                    "ready_to_charge": False, "charge_now": False, "selected_slots": []}
        else:
            plan = plan_ev_charge(
                periods=periods,
                battery_percent=state_float(battery_entity),
                battery_capacity_kwh=state_float(capacity_entity),
                charge_power_kw=float(data.get(CONF_CHARGE_POWER_KW)),
                target_percent=target_percent,
                charger_efficiency=float(data.get(CONF_CHARGER_EFFICIENCY)),
                slot_minutes=int(data.get(CONF_SLOT_MINUTES)),
                reference_utc=now,
                deadline_utc=deadline,
                connected=connection_is_available(connection_entity) and (
                    not data.get(CONF_CONNECTION_STATUS_ENTITY) or connection_entity is not None),
                charging_mode=data.get(CONF_CHARGING_MODE, DEFAULT_CHARGING_MODE),
                maximum_price_p_per_kwh=data.get(CONF_MAXIMUM_PRICE, DEFAULT_MAXIMUM_PRICE),
            )
        if tariff_error and plan.get("reason") == "no_tariff_periods":
            plan["reason"] = "tariff_error"
            plan["tariff_error"] = tariff_error
        return {
            "plan": plan,
            "tariff_period_count": len(periods),
            "last_updated": now.isoformat(),
            "price_cap": price_cap,
            "tariff_intelligence": intelligence,
            "entities": {
                "tariff": data.get(CONF_TARIFF_ENTITY),
                "battery": data.get(CONF_BATTERY_ENTITY),
                "battery_capacity": data.get(CONF_BATTERY_CAPACITY_ENTITY),
                "target_percent": data.get(CONF_TARGET_PERCENT_ENTITY),
                "connection_status": data.get(CONF_CONNECTION_STATUS_ENTITY),
            },
        }

    def _state_payload(self, entity_id: str | None) -> dict[str, Any] | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        return {
            "state": state.state,
            "attributes": dict(state.attributes),
            "entity_id": entity_id,
        }

    def _orchestration_legacy_state(self, entity_id: str) -> dict[str, Any] | None:
        if not self.orchestrator or not self.orchestrator.state.get("active"):
            return None
        return self.orchestrator.legacy_state(entity_id)

    def async_update_orchestration_data(self, status: dict[str, Any]) -> None:
        """Publish orchestration changes between optimizer scans."""
        if self.data is None:
            return
        self.data["orchestration"] = status
        self.async_update_listeners()

    def async_publish_narrative(self):
        """Publish AI lifecycle changes independently of scheduled analysis."""
        if self.data:
            analysis = self.data.get("tariff_intelligence", {})
            analysis["narrative"] = self.narrative.snapshot(analysis)
            self.async_update_listeners()
