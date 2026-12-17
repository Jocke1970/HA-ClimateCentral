"""HA lifecycle adapter for the observed-availability ledger."""
import asyncio
import datetime as dt
import logging
from zoneinfo import ZoneInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from .connectivity import ConnectivityLedger, classify

_LOG = logging.getLogger(__name__)


class ConnectionMonitor:
    def __init__(self, hass, entry, on_change):
        self.hass, self.on_change = hass, on_change
        self.entity = entry.data["entity"]
        self.store = Store(hass, 1, "climatecentral.connectivity." + entry.entry_id)
        self.ledger = None
        self.lock = asyncio.Lock()
        self.last_save = None
        self.storage_error = False
        self.running = False
        self.closed = False
        self.cancel = []

    async def load(self):
        zone = await self.hass.async_add_executor_job(ZoneInfo, self.hass.config.time_zone)
        try:
            self.ledger = ConnectivityLedger(self.entity, zone, await self.store.async_load())
        except (ValueError, KeyError, TypeError, OSError):
            _LOG.exception("Connectivity storage invalid; original will not be overwritten")
            self.storage_error = True
            self.ledger = ConnectivityLedger(self.entity, zone)
        async def started(_hass):
            if self.closed:
                return
            self.running = True
            await self.sample(force=True)
            self.on_change(self.report())
        async def changed(event):
            if not self.running or self.closed:
                return
            old, new = event.data.get("old_state"), event.data.get("new_state")
            if classify(getattr(old, "state", None)) != classify(getattr(new, "state", None)):
                # Every state transition is recorded, not merely the minute poll.
                await self.sample(state=classify(getattr(new, "state", None)), force=True)
                self.on_change(self.report())
        async def stopping(_event):
            await self.stop()
        self.cancel.append(async_track_state_change_event(self.hass, [self.entity], changed))
        self.cancel.append(self.hass.bus.async_listen_once("homeassistant_stop", stopping))
        self.cancel.append(async_at_started(self.hass, started))

    def report(self):
        result = self.ledger.report(dt.datetime.now(dt.timezone.utc).timestamp())
        result["storage_status"] = "error" if self.storage_error else "ok"
        return result

    async def _save(self, now):
        if self.storage_error:
            return
        try:
            await self.store.async_save(self.ledger.export())
            self.last_save = now
        except (OSError, ValueError, TypeError):
            _LOG.exception("Connectivity persistence failed")
            self.storage_error = True

    async def sample(self, state=None, force=False):
        async with self.lock:
            if not self.running or self.closed:
                return self.report()
            now = dt.datetime.now(dt.timezone.utc).timestamp()
            value = state if state is not None else classify(getattr(self.hass.states.get(self.entity), "state", None))
            changed = self.ledger.observe(now, value)
            if force or changed or self.last_save is None or now-self.last_save >= 300:
                await self._save(now)
            return self.report()

    async def stop(self):
        if self.closed:
            return
        self.closed = True
        self.running = False
        for unsubscribe in self.cancel:
            if callable(unsubscribe):
                unsubscribe()
        self.cancel.clear()
        async with self.lock:
            now = dt.datetime.now(dt.timezone.utc).timestamp()
            self.ledger.suspend(now)
            await self._save(now)
