"""Opt-in, conservative mains recovery and deduplicated diagnostics."""
import logging
import math
from datetime import datetime, timezone
from .native import reading
from .connectivity import classify

_LOG = logging.getLogger(__name__)
ACTIVE = ("await_off", "off_wait", "await_on", "reconnect")


def settings(entry):
    o = getattr(entry, "options", {})
    return dict(enabled=o.get("recovery_enabled") is True,
                verified=o.get("recovery_hardware_verified") is True,
                switch=o.get("recovery_switch") or entry.data.get("main_power_entity"),
                power=o.get("recovery_power") or entry.data.get("power_entity"),
                off_seconds=o.get("recovery_off_seconds", 180),
                notify=o.get("notify_enabled") is True,
                service=o.get("notify_service") or "",
                resolved=o.get("notify_resolved") is True)


class RecoveryMonitor:
    def __init__(self, hass, entry):
        self.hass, self.entry = hass, entry
        from homeassistant.helpers.storage import Store
        self.store = Store(hass, 1, "climatecentral.recovery." + entry.entry_id)
        self.data = {"phase": "idle", "attempts": [], "incidents": [], "reason": None}
        self.safe = True
        self.last = self.idle_since = self.lost_since = None
        self.last_mode = None
        self.previous_active = None
        self.last_clear = False
        self.attempted = False

    async def load(self):
        try:
            saved = await self.store.async_load()
            if saved is not None:
                if not isinstance(saved, dict) or saved.get("phase") not in (*ACTIVE, "idle", "failed", "done") or not isinstance(saved.get("attempts"), list) or not isinstance(saved.get("incidents"), list):
                    raise ValueError("Invalid recovery storage")
                if any(not isinstance(a, dict) or type(a.get("ts")) not in (int,float) or not math.isfinite(a["ts"]) or not isinstance(a.get("day"),str) for a in saved["attempts"]) or any(not isinstance(i,str) for i in saved["incidents"]):
                    raise ValueError("Invalid recovery attempt/incident storage")
                self.data = saved
            if self.data["phase"] in ACTIVE:
                await self.finish("failed", "interrupted_restart_manual_check")
        except Exception:
            self.safe = False
            _LOG.exception("Recovery storage unavailable; automatic switching disabled")

    async def save(self):
        if not self.safe:
            return False
        try:
            await self.store.async_save(self.data)
            return True
        except Exception:
            self.safe = False
            _LOG.exception("Recovery persistence failed; automatic switching disabled")
            return False

    async def finish(self, phase, reason):
        self.data.update(phase=phase, reason=reason)
        if phase in ("done", "failed"):
            self.data["last_outcome"] = {"phase":phase,"reason":reason,"ts":datetime.now(timezone.utc).timestamp()}
        await self.save()

    async def command(self, service, switch):
        try:
            await self.hass.services.async_call("switch", service, {"entity_id": switch}, blocking=True)
            return True
        except Exception:
            await self.finish("failed", "switch_command_failed_manual_check")
            return False

    async def notify(self, incident, resolved=False):
        cfg = settings(self.entry)
        message = f"ClimateCentral: {self.entry.data['entity']} — {incident.replace('_', ' ')}"
        message += f" | {datetime.now(timezone.utc).isoformat(timespec='seconds')} | last known mode: {self.last_mode or 'unknown'} | recovery: {self.data['phase']}"
        if incident == "device_fault_4":
            message += " (FT / full water tank)"
        if resolved:
            message += " (resolved)"
        try:
            await self.hass.services.async_call("persistent_notification", "create",
                {"title": "ClimateCentral", "message": message,
                 "notification_id": f"climatecentral_{self.entry.entry_id}_{incident}"}, blocking=True)
        except Exception:
            _LOG.warning("ClimateCentral persistent notification failed", exc_info=True)
        service = cfg["service"]
        if service.startswith("notify.") and self.hass.services.has_service("notify", service[7:]):
            try:
                await self.hass.services.async_call("notify", service[7:], {"message": message, "title": "ClimateCentral"}, blocking=True)
            except Exception:
                _LOG.warning("ClimateCentral notification failed", exc_info=True)

    async def incidents(self, cfg, active):
        if not cfg["notify"]:
            return
        old = set(self.data["incidents"])
        if old == active:
            return
        self.data["incidents"] = sorted(active)
        # Reserve notification before delivery; no notification storm on restart.
        if await self.save():
            for incident in sorted(active - old):
                await self.notify(incident)
            if cfg["resolved"]:
                for incident in sorted(old - active):
                    await self.notify(incident, True)

    async def sample(self, now, zone, running, scheduler_blocked):
        cfg = settings(self.entry)
        blocked = scheduler_blocked if callable(scheduler_blocked) else lambda: scheduler_blocked
        t = now.timestamp()
        climate = self.hass.states.get(self.entry.data["entity"])
        fault = self.hass.states.get(self.entry.data["fault_entity"])
        mode = getattr(climate, "state", None)
        connected = classify(mode) == "connected"
        disconnected = mode == "unavailable"
        code = fault.attributes.get("fault_code") if fault else None
        confirmed_fault = bool(fault and fault.state == "on" and code not in (None, 0, "0", ""))
        relay = self.hass.states.get(cfg["switch"]) if cfg["switch"] else None
        relay_state = getattr(relay, "state", None)
        watts = reading(self.hass.states, cfg["power"], "power", now, 90)
        valid_gap = self.last is not None and 0 <= t-self.last <= 90
        self.last = t
        if not valid_gap:
            self.idle_since = self.lost_since = None
            self.previous_active = None
        threshold = self.entry.data.get("compressor_threshold", 300)
        if type(threshold) not in (int,float) or not 100 <= threshold <= 2000:
            threshold = 300
        active_now = watts >= threshold if watts is not None and relay_state == "on" else None
        if running and self.previous_active is not None and active_now is not None and self.previous_active != active_now:
            self.data["last_compressor_start" if active_now else "last_compressor_stop"] = t
            await self.save()
        self.previous_active = active_now
        if watts is not None and watts <= 20 and relay_state == "on":
            if self.idle_since is None:
                self.idle_since = t
        else:
            self.idle_since = None
        if connected:
            self.last_mode = mode
            self.last_clear = bool(fault and fault.state == "off" and not confirmed_fault)
            self.lost_since = None
            self.attempted = False
        elif disconnected:
            if self.lost_since is None:
                self.lost_since = t
        else:
            self.lost_since = None
        lost = self.lost_since is not None and t-self.lost_since >= 300
        phase = self.data["phase"]
        # Always finish an already-owned attempt conservatively, never initiate during startup.
        reason = None
        if not running:
            return self.report(cfg, watts, "ha_not_started")
        if not self.safe:
            reason = "storage_error"
        elif not cfg["enabled"] or not cfg["verified"]:
            reason = "disabled_or_unverified"
        elif not cfg["switch"] or not cfg["switch"].startswith("switch.") or not cfg["power"] or not cfg["power"].startswith("sensor."):
            reason = "missing_independent_sources"
        elif not isinstance(cfg["off_seconds"], int) or not 60 <= cfg["off_seconds"] <= 900:
            reason = "invalid_off_time"
        elif blocked():
            reason = "scheduler_active"
        if phase in ACTIVE:
            if reason or confirmed_fault or cfg["switch"] != self.data.get("switch") or cfg["power"] != self.data.get("power") or cfg["off_seconds"] != self.data.get("off_seconds"):
                await self.finish("failed", reason or "configuration_or_fault_changed_manual_check")
            elif phase == "await_off":
                if relay_state == "off":
                    changed = getattr(relay, "last_changed", None)
                    if changed is None or changed.timestamp() < self.data["command_at"]:
                        await self.finish("failed", "unverified_off_manual_check")
                    else:
                        self.data.update(phase="off_wait", off_changed=changed.timestamp(), deadline=t+cfg["off_seconds"])
                        await self.save()
                elif relay_state != "on" or t >= self.data["deadline"]:
                    await self.finish("failed", "off_not_confirmed_manual_check")
            elif phase == "off_wait":
                changed = getattr(relay, "last_changed", None)
                if relay_state != "off" or changed is None or changed.timestamp() != self.data["off_changed"] or connected:
                    await self.finish("failed", "manual_override_or_switch_lost")
                elif t >= self.data["deadline"]:
                    # Verify the same observed off state immediately before reserving ON.
                    self.data.update(phase="await_on", command_at=t, deadline=t+120)
                    if await self.save():
                        latest = self.hass.states.get(cfg["switch"])
                        if latest and latest.state == "off" and latest.last_changed.timestamp() == self.data["off_changed"] and not blocked() and settings(self.entry) == cfg:
                            await self.command("turn_on", cfg["switch"])
                        else:
                            await self.finish("failed", "manual_override_or_switch_lost")
            elif phase == "await_on":
                if relay_state == "on":
                    changed = getattr(relay, "last_changed", None)
                    if changed is None or changed.timestamp() < self.data["command_at"]:
                        await self.finish("failed", "unverified_on_manual_check")
                    else:
                        self.data.update(phase="reconnect", deadline=t+300)
                        await self.save()
                elif relay_state != "off" or t >= self.data["deadline"]:
                    await self.finish("failed", "on_not_confirmed_manual_check")
            elif phase == "reconnect":
                if relay_state != "on":
                    await self.finish("failed", "manual_override_or_switch_lost")
                elif connected:
                    await self.finish("done", "reconnected")
                elif t >= self.data["deadline"]:
                    await self.finish("failed", "reconnect_timeout")
        elif phase == "failed" and connected and relay_state == "on" and not confirmed_fault:
            # A verified normal state after manual intervention clears the failure latch.
            await self.finish("done", "connection_restored")
        elif lost and cfg["enabled"] and not reason and not self.attempted:
            if phase == "failed":
                reason = "previous_failure_manual_check"
            elif confirmed_fault or not self.last_clear:
                reason = "fault_or_no_verified_prior_state"
            elif self.last_mode not in ("heat", "cool"):
                reason = "prior_mode_off_or_unknown"
            elif relay_state != "on":
                reason = "switch_unavailable_or_off"
            elif self.idle_since is None or t-self.idle_since < 180:
                reason = "waiting_for_fresh_standby"
            else:
                attempts = [a for a in self.data["attempts"] if a["ts"] > t-172800]
                day = now.astimezone(zone).date().isoformat()
                if sum(a["day"] == day for a in attempts) >= 3 or any(t-a["ts"] < 3600 for a in attempts):
                    reason = "attempt_limit"
                else:
                    self.attempted = True
                    self.data.update(phase="await_off", reason=None, switch=cfg["switch"], power=cfg["power"],
                                     attempts=attempts+[{"ts":t,"day":day}], off_seconds=cfg["off_seconds"], command_at=t, deadline=t+120)
                    if await self.save():
                        latest = self.hass.states.get(cfg["switch"])
                        current = self.hass.states.get(self.entry.data["entity"])
                        fresh = reading(self.hass.states, cfg["power"], "power", now, 90)
                        current_fault = self.hass.states.get(self.entry.data["fault_entity"])
                        current_code = current_fault.attributes.get("fault_code") if current_fault else None
                        fault_now = current_fault and current_fault.state == "on" and current_code not in (None,0,"0","")
                        if latest and latest.state == "on" and latest.last_changed == relay.last_changed and current and current.state == "unavailable" and fresh is not None and fresh <= 20 and not fault_now and not blocked() and settings(self.entry) == cfg:
                            await self.command("turn_off", cfg["switch"])
                        else:
                            await self.finish("failed", "precondition_changed")
        active = set()
        if confirmed_fault and connected:
            active.add("device_fault_" + str(code))
        if lost or (not connected and "connection_lost" in self.data["incidents"]):
            active.add("connection_lost")
        if lost:
            if cfg["enabled"] and relay_state not in ("on", "off"):
                active.add("recovery_switch_unavailable")
            if cfg["enabled"] and reason and reason != "waiting_for_fresh_standby":
                active.add("recovery_blocked_" + reason)
        if self.data["phase"] == "failed":
            active.add("recovery_failed_" + str(self.data["reason"]))
        await self.incidents(cfg, active)
        return self.report(cfg, watts, reason)

    def report(self, cfg, watts, reason):
        return {"enabled": cfg["enabled"], "verified": cfg["verified"], "phase": self.data["phase"],
                "reason": reason or self.data.get("reason"), "switch": cfg["switch"], "power": cfg["power"],
                "watts": watts, "last_mode": self.last_mode, "off_seconds": cfg["off_seconds"],
                "idle_seconds": max(0,self.last-self.idle_since) if self.last is not None and self.idle_since is not None else None,
                "last_compressor_start": self.data.get("last_compressor_start"), "last_compressor_stop": self.data.get("last_compressor_stop"),
                "attempts": self.data["attempts"], "notification_enabled": cfg["notify"], "last_outcome": self.data.get("last_outcome"),
                "incidents": self.data["incidents"], "storage_ok": self.safe}
