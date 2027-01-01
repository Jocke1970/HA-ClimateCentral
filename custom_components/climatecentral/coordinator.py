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
from .pricing import select_prices, live_costs, matched_month
from .economy_history import linked_report
from .price_archive import PriceArchive
from .native import reading
from .recovery import RecoveryMonitor
from .performance_engine import bounded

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
        self.entry = entry
        self.prices = PriceArchive(hass, entry)
        self._calendar = None
        self._cooling = None
        self._calendar_status = "not_selected"
        self._calendar_stamp = None
        self._linked_history = {"status":"not_linked"}
        self._linked_key = None
        self._linked_stamp = None
        self.staged = None
        self.scheduler = None
        self.card_resource = {"status": "pending"}
        self.connection = ConnectionMonitor(hass, entry, self.connection_changed)
        self.native = NativeMonitor(hass, entry)
        self.recovery = RecoveryMonitor(hass, entry)

    def scheduler_changed(self, report):
        if self.data is None:
            return
        data=dict(self.data)
        state, attrs=data["scheduler"]
        attrs=dict(attrs, native=report)
        data["scheduler"]=(state,attrs)
        self.async_set_updated_data(data)

    def notification_changed(self):
        # A test is a notification-only action; do not sample or evaluate switching.
        if self.data is None:
            return
        data=dict(self.data)
        state,attrs=data["operation"]
        recovery=dict(attrs.get("recovery",{}),**self.recovery.notification_report())
        data["operation"]=(state,dict(attrs,recovery=recovery))
        self.async_set_updated_data(data)

    def operation_config(self, native):
        config=dict(self.cfg)
        settings=native.get("settings") or {}
        if native.get("enabled") and settings.get("sources",{}).get("power"):
            config["power_entity"]=settings["sources"]["power"]
            mode=getattr(self.hass.states.get(self.cfg["entity"]),"state",None)
            config["compressor_threshold"]=settings.get("cool_threshold" if mode=="cool" else "heat_threshold",300)
        return config

    def connection_changed(self, report):
        if self.data is None:
            return
        data = dict(self.data)
        now = dt.datetime.now(dt.timezone.utc)
        previous = data["operation"][1].get("recovery")
        data["operation"] = operation_preview(self.hass.states, self.operation_config(data.get("native",("",{}))[1]), now, getattr(self.entry,"options",{}))
        if previous is not None:
            data["operation"][1]["recovery"] = previous
        # Never publish a pre-disconnection result as a fresh post-reconnect sample.
        data["performance"] = (("communication_unavailable" if report["status"] != "connected" else "awaiting_fresh_sample"), {"data": None, "raw_logging": "disabled", "read_only": True})
        if "native" in data:
            status, details = data["native"]
            data["native"] = (status, dict(details, data=None, sample=None, diagnostics=None))
        if "economics" in data:
            state, attrs = data["economics"]
            costs = attrs["data"]
            data["economics"] = (state, dict(attrs, data=dict(costs, mode=None,
                thermal_sek_kwh={k:None for k in costs["thermal_sek_kwh"]},
                efficiency_ratios={})))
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
        sample_now=dt.datetime.now(dt.timezone.utc)
        price_cfg, current_price, monthly_price = select_prices(self.hass.states, getattr(self.entry,"options",{}), sample_now.astimezone(zone))
        native = await self.native.sample(sample_now, zone, connection, self.connection.running, price=current_price)
        settings=native[1].get("settings") or {}
        live_now=dt.datetime.now(dt.timezone.utc).astimezone(zone)
        # Re-read prices for the live result (including a possible month rollover
        # during disk IO); recorded samples retain their observation-time price.
        price_cfg,current_price,monthly_price=select_prices(self.hass.states,getattr(self.entry,"options",{}),live_now)
        operation=operation_preview(self.hass.states,self.operation_config(native[1]),live_now,getattr(self.entry,"options",{}))
        gas_settings=settings.get("economy",{})
        gas_source=settings.get("sources",{}).get("gas_price")
        gas_price=gas_settings.get("gas_price_sek_kg")
        if not gas_source and self.cfg.get("legacy_history"):
            gas_source="input_number.wecamp_gasolpris"
        if gas_source and gas_source.startswith("input_number."):
            st=self.hass.states.get(gas_source)
            unit=str(st.attributes.get("unit_of_measurement") or "").lower().replace(" ","") if st else None
            gas_price=bounded(st.state,0,10000) if st and unit in ("","sek/kg","kr/kg") else None
        elif gas_source:
            gas_price=reading(self.hass.states,gas_source,"gas",live_now,86400)
        costs=live_costs(price_cfg,current_price,monthly_price,operation[1],native[1].get("data"),gas_price,gas_settings,live_now)
        costs["monthly_matched"]=matched_month(native[1].get("periods"),costs["month"],costs["contract"])
        costs["preferred_month_basis"]="matched_observed_estimate" if costs["contract"]=="spot" else "monthly_price_estimate"
        archive=await self.prices.update(costs)
        options=getattr(self.entry,"options",{})
        key=(month,options.get("history_generation"),options.get("history_cutover"))
        if self._linked_key!=key or self._linked_stamp is None or (now-self._linked_stamp).total_seconds()>=300:
            try:
                self._linked_history=await self.hass.async_add_executor_job(linked_report,self.hass.config.path(),self.entry.entry_id,self.cfg["entity"],options,zone,now)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                self._linked_history={"status":"invalid_source"}
                _LOGGER.warning("ClimateCentral history link could not be verified",exc_info=True)
            self._linked_key,self._linked_stamp=key,now
        economics=("ready" if current_price["value"] is not None else "no_price", {"target":self.cfg["entity"],"data":costs,"archive":archive,"history":self._linked_history})
        perf_status, perf = performance_preview(self.hass.states, self.cfg, snapshot["profile"], now, connection.get("connected_since"))
        if connection["status"] != "connected" and self.cfg.get("legacy_history"):
            perf_status, perf = "communication_unavailable", None
        scheduler = scheduler_preview(snapshot, self.cfg["entity"], now.timestamp(), zone)
        legacy = legacy_active(self.hass)
        scheduler["handover"] = preflight(snapshot,self.staged,legacy,now.timestamp(),zone)
        if self.scheduler:
            scheduler["native"]=self.scheduler.report()
        operation[1]["recovery"] = await self.recovery.sample(dt.datetime.now(dt.timezone.utc), zone, self.connection.running,
            lambda: not self.connection.running or self.scheduler is None or "climatecentral_scheduler" in legacy_active(self.hass) or bool(self.scheduler.report().get("enabled")))
        invalid = any(snapshot[key] == "invalid" for key in ("scheduler_status", "milestones_status", "profile_status"))
        migration = {key: snapshot[key] for key in ("scheduler_status", "milestones_status", "profile_status", "telemetry_files", "archive_files")}
        migration.update(version=VERSION, target=self.cfg["entity"], read_only=True, legacy_active=legacy,
                         card_url=CARD_URL, card_resource=self.card_resource, staged=self.staged, control_enabled=False, timer_present=scheduler["timer"] is not None,
                         rule_count=len(scheduler["rules"]), milestone_count=len(snapshot["milestones"]))
        return {"operation": operation,
                "economics": economics,
                "migration": ("attention" if invalid else "preview", migration),
                "native": native,
                "scheduler": (snapshot["scheduler_status"], scheduler),
                "calendar": (self._calendar_status, {"data": self._calendar, "cooling": self._cooling, "target": self.cfg["entity"], "milestones": [m for m in snapshot["milestones"] if self._calendar and self._calendar["start"] <= m["date"] < self._calendar["end"]], "read_only": True}),
                "performance": (perf_status, {"data": perf, "raw_logging": "disabled", "read_only": True})}
