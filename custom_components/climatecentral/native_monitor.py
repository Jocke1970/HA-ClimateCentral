"""Opt-in shadow recording. Separate settings and logs; legacy remains authoritative."""
import asyncio
import datetime as dt
import logging
import uuid
from homeassistant.helpers.storage import Store
from .native import validate_settings, import_settings, observe, native_directory, append, aggregate, filter_report
from .native_diagnostics import Diagnostics
from .performance_engine import calculate, bounded
from .migration import _safe_existing

_LOG = logging.getLogger(__name__)


class NativeMonitor:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.store = Store(hass, 1, "climatecentral.native_settings." + entry.entry_id)
        self.settings = None
        self.enabled = False
        self.storage_error = False
        self.recording_error = False
        self.generation = None
        self.session = uuid.uuid4().hex
        self.seq = 0
        self.last_stamp = None
        self.last_result = None
        self.last_sample = None
        self.periods = None
        self.period_stamp = None
        self.lock = asyncio.Lock()
        self.closed = False
        self.diagnostics = Diagnostics()
        self.last_diagnostics = None
        self.filter_reset_at = None
        self.filter = None

    async def load(self):
        try:
            stored = await self.store.async_load()
            if stored is not None:
                if stored["target"] != self.entry.data["entity"] or type(stored["enabled"]) is not bool:
                    raise ValueError("Invalid native settings identity")
                self.settings = validate_settings(stored["settings"])
                self.enabled = stored["enabled"]
                self.generation = stored.get("generation")
                self.filter_reset_at = stored.get("filter_reset_at")
                if self.filter_reset_at is not None:
                    self.filter_reset_at=bounded(self.filter_reset_at,0,1e11)
                    if self.filter_reset_at is None: raise ValueError("Invalid native filter reset")
        except (OSError,ValueError,TypeError,KeyError):
            self.storage_error = True
            self.enabled = False
            _LOG.exception("Native settings invalid; original settings untouched")

    async def configure(self, enabled, settings=None, generation=None):
        """Persist validated native settings before changing runtime. No device commands."""
        async with self.lock:
            if self.closed or self.storage_error:
                raise ValueError("Native storage is not writable")
            if type(enabled) is not bool:
                raise ValueError("Explicit enabled boolean required")
            old = self.settings
            if generation is not None:
                from pathlib import Path
                import re
                if settings is not None or not re.fullmatch(r"[0-9a-f]{64}",generation):
                    raise ValueError("Specify a verified generation OR manual settings")
                root = Path(self.hass.config.path()).resolve()
                directory = _safe_existing(root, root / ".storage/climatecentral_migration" / self.entry.entry_id / generation)
                settings = await self.hass.async_add_executor_job(import_settings,directory,self.entry.data["entity"],
                                                                  self.entry.data,dt.datetime.now(dt.timezone.utc).timestamp())
            elif settings is None:
                settings = old
                generation = self.generation
            else:
                settings = validate_settings(settings)
            if settings is None:
                if enabled:
                    raise ValueError("Configure sensor mapping before enabling recording")
                settings = validate_settings({})
            if enabled and "power" not in settings["sources"]:
                raise ValueError("An external power sensor is required")
            await self.store.async_save({"target": self.entry.data["entity"],"enabled": enabled,"settings":settings,"generation":generation,"filter_reset_at":self.filter_reset_at})
            self.settings,self.enabled,self.generation = settings,enabled,generation
            # Explicit setting change/re-enable breaks the integration interval.
            self.session,self.seq,self.last_stamp = uuid.uuid4().hex,0,None
            self.last_sample=self.last_result=None
            self.diagnostics=Diagnostics()
            self.last_diagnostics=None
            self.recording_error=False
            self.period_stamp=None

    async def reset_filter(self, stamp):
        """Mark a native maintenance reset; never delete telemetry or touch legacy filter."""
        async with self.lock:
            if self.closed or self.storage_error or self.settings is None:
                raise ValueError("Native settings must exist and be writable")
            await self.store.async_save({"target":self.entry.data["entity"],"enabled":self.enabled,"settings":self.settings,
                                         "generation":self.generation,"filter_reset_at":stamp})
            self.filter_reset_at=stamp
            self.period_stamp=None

    def report(self, connection=None):
        status = "storage_error" if self.storage_error or self.recording_error else "recording" if self.enabled and self.seq else "awaiting_sample" if self.enabled else "disabled"
        current = connection is None or (self.last_sample is not None and connection.get("status")=="connected" and self.last_sample.get("connection_epoch")==connection.get("connected_since"))
        return status, {"target":self.entry.data["entity"],"enabled":self.enabled,"settings":self.settings,"generation":self.generation,
                        "sample":self.last_sample,"data":self.last_result if current and not self.recording_error and self.enabled else None,"periods":self.periods,
                        "raw_logging":"error" if self.recording_error else status,
                        "diagnostics":self.last_diagnostics if current and self.enabled else None,"filter":self.filter,
                        "read_only":True,"shadow":True,"control_enabled":False}

    async def sample(self, now, zone, connection, started, price=None):
        async with self.lock:
            if self.closed or self.settings is None or self.storage_error or self.recording_error:
                return self.report(connection)
            try:
                local=now.astimezone(zone)
                day=local.date()
                refresh=self.period_stamp is None or self.period_stamp[0]!=day or now.timestamp()-self.period_stamp[1]>=300
                if self.last_stamp is not None and now.timestamp()<self.last_stamp:
                    # Clock corrected backwards: never connect out-of-order observations.
                    self.session,self.seq,self.last_stamp=uuid.uuid4().hex,0,None
                    self.diagnostics=Diagnostics()
                    self.last_diagnostics=None
                    self.period_stamp=None
                    refresh=True
                write=started and self.enabled and (self.last_stamp is None or now.timestamp()-self.last_stamp>=45)
                if not write and not refresh:
                    return self.report(connection)
                directory = await self.hass.async_add_executor_job(native_directory,self.hass.config.path(),self.entry.entry_id)
                if write:
                    sample,config,result = observe(self.hass.states,self.entry.data["entity"],self.entry.data["fault_entity"],self.settings,now,connection,getattr(getattr(self.hass.config,"units",None),"temperature_unit",None),price=price,freshness=getattr(self.entry,"options",{}))
                    # Estimated meter activity is independent of known HVAC mode.
                    threshold=config["heat_threshold"]
                    record={"schema":1,"target":self.entry.data["entity"],"session":self.session,"seq":self.seq+1,
                            "timestamp":local.isoformat(),"sample":sample,"config":config,"result":result,"activity_threshold":threshold}
                    diagnostic=self.diagnostics.observe(record)
                    if diagnostic["exclude_thermal"]:
                        result=calculate(dict(sample,defrost="suspected"),config)
                        if sample.get("model")=="field_calibration_v1" and sample.get("mode")=="heat":
                            result.update(quality="estimated",measured=False)
                    record["result"]=result
                    record["diagnostics"]=diagnostic
                    await self.hass.async_add_executor_job(append,directory,record,local)
                    self.last_diagnostics=diagnostic
                    self.seq+=1
                    self.last_stamp=now.timestamp()
                    self.last_sample,self.last_result=sample,result
                if refresh:
                    reports={}
                    for view in ("week","month"):
                        reports[view]=await self.hass.async_add_executor_job(aggregate,directory,self.entry.data["entity"],day,view,zone,now)
                    reports["today"]=reports["month"]["days"][day.isoformat()]
                    self.filter=await self.hass.async_add_executor_job(filter_report,directory,self.entry.data["entity"],self.filter_reset_at,self.settings["filter_limit_hours"],now)
                    self.periods=reports
                    self.period_stamp=(day,now.timestamp())
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                self.recording_error=True
                _LOG.exception("Native recording paused; existing native and legacy files retained")
            return self.report(connection)

    async def stop(self):
        async with self.lock:
            self.closed=True
