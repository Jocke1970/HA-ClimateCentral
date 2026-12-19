"""Refresh independent projections without taking ownership of any legacy engine."""
import datetime as dt
import logging
from zoneinfo import ZoneInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from .const import DOMAIN, LEGACY_DOMAINS, CARD_URL, VERSION
from .history_engine import calculate as calculate_history
from .cooling_history import aggregate as aggregate_cooling
from .migration import scan
from .preview import performance_preview, scheduler_preview, operation_preview
from .connection_monitor import ConnectionMonitor
from .native_monitor import NativeMonitor
from .handover import preflight

_LOGGER = logging.getLogger(__name__)


def legacy_active(hass):
    checks = {"climatecentral_scheduler": "set_timer", "climatecentral_history": "load_period"}
    return [domain for domain in LEGACY_DOMAINS if domain in hass.config.components or domain in hass.data or (domain in checks and hass.services.has_service(domain, checks[domain]))]


def read_sources(root, cfg, zone, now, refresh_calendar):
    snapshot = scan(root, cfg["entity"], cfg.get("legacy_history", False))
    calendar_status, calendar, cooling = "not_selected", None, None
    if cfg.get("legacy_history") and cfg["entity"] == "climate.lyfco_12k_duo":
        if snapshot["profile_status"] == "invalid":
            calendar_status = "invalid_source"
        elif refresh_calendar:
            try:
                calendar = calculate_history(root + "/packages/lyfco_12k_duo", now.astimezone(zone).date(), "month", zone, now=now)
                calendar_status = "ready" if calendar["total"]["observed_seconds"] else "no_data"
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
                calendar_status = "invalid_source"
                _LOGGER.warning("ClimateCentral could not read historical sources", exc_info=True)
            try:
                cooling = aggregate_cooling(root + "/packages/lyfco_12k_duo", now.astimezone(zone).date(), "month", zone, now=now)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
                _LOGGER.warning("ClimateCentral could not read cooling sources", exc_info=True)
        else:
            calendar_status = "cached"
    return snapshot, calendar_status, calendar, cooling


class PreviewCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=dt.timedelta(seconds=60))
        self.cfg = dict(entry.data)
        self._calendar = None
        self._cooling = None
        self._calendar_status = "not_selected"
        self._calendar_stamp = None
        self.staged = None
        self.scheduler = None
        self.card_resource = {"status": "pending"}
        self.connection = ConnectionMonitor(hass, entry, self.connection_changed)
        self.native = NativeMonitor(hass, entry)

    def scheduler_changed(self, report):
        if self.data is None:
            return
        data=dict(self.data)
        state, attrs=data["scheduler"]
        attrs=dict(attrs, native=report)
        data["scheduler"]=(state,attrs)
        self.async_set_updated_data(data)

    def connection_changed(self, report):
        if self.data is None:
            return
        data = dict(self.data)
        now = dt.datetime.now(dt.timezone.utc)
        data["operation"] = operation_preview(self.hass.states, self.cfg, now)
        # Never publish a pre-disconnection result as a fresh post-reconnect sample.
        data["performance"] = (("communication_unavailable" if report["status"] != "connected" else "awaiting_fresh_sample"), {"data": None, "raw_logging": "disabled", "read_only": True})
        if "native" in data:
            status, details = data["native"]
            data["native"] = (status, dict(details, data=None, sample=None, diagnostics=None))
        self.async_set_updated_data(data)

    async def _async_update_data(self):
        now = dt.datetime.now(dt.timezone.utc)
        zone = await self.hass.async_add_executor_job(ZoneInfo, self.hass.config.time_zone)
        month = now.astimezone(zone).strftime("%Y-%m")
        refresh = self._calendar_stamp is None or self._calendar_stamp[0] != month or (now - self._calendar_stamp[1]).total_seconds() >= 300
        snapshot, status, report, cooling = await self.hass.async_add_executor_job(read_sources, self.hass.config.path(), self.cfg, zone, now, refresh)
        if status != "cached":
            self._calendar_status, self._calendar, self._cooling = status, report, cooling
            self._calendar_stamp = (month, now) if status in ("ready", "no_data") else None
        connection = await self.connection.sample()
        native = await self.native.sample(dt.datetime.now(dt.timezone.utc), zone, connection, self.connection.running)
        perf_status, perf = performance_preview(self.hass.states, self.cfg, snapshot["profile"], now, connection.get("connected_since"))
        if connection["status"] != "connected" and self.cfg.get("legacy_history"):
            perf_status, perf = "communication_unavailable", None
        scheduler = scheduler_preview(snapshot, self.cfg["entity"], now.timestamp(), zone)
        legacy = legacy_active(self.hass)
        scheduler["handover"] = preflight(snapshot,self.staged,legacy,now.timestamp(),zone)
        if self.scheduler:
            scheduler["native"]=self.scheduler.report()
        invalid = any(snapshot[key] == "invalid" for key in ("scheduler_status", "milestones_status", "profile_status"))
        migration = {key: snapshot[key] for key in ("scheduler_status", "milestones_status", "profile_status", "telemetry_files", "archive_files")}
        migration.update(version=VERSION, target=self.cfg["entity"], read_only=True, legacy_active=legacy,
                         card_url=CARD_URL, card_resource=self.card_resource, staged=self.staged, control_enabled=False, timer_present=scheduler["timer"] is not None,
                         rule_count=len(scheduler["rules"]), milestone_count=len(snapshot["milestones"]))
        return {"operation": operation_preview(self.hass.states, self.cfg, now),
                "migration": ("attention" if invalid else "preview", migration),
                "native": native,
                "scheduler": (snapshot["scheduler_status"], scheduler),
                "calendar": (self._calendar_status, {"data": self._calendar, "cooling": self._cooling, "target": self.cfg["entity"], "milestones": [m for m in snapshot["milestones"] if self._calendar and self._calendar["start"] <= m["date"] < self._calendar["end"]], "read_only": True}),
                "performance": (perf_status, {"data": perf, "raw_logging": "disabled", "read_only": True})}
