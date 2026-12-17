"""Observed HA availability, not a Wi-Fi probe. No control commands."""
from copy import deepcopy
from datetime import datetime, time, timedelta
from math import isfinite

CONNECTED = frozenset(("off", "heat", "cool", "dry", "fan_only", "auto", "heat_cool"))
STATES = ("connected", "disconnected", "unknown")
MAX_GAP = 180
RETENTION_DAYS = 400


def classify(state):
    if state in CONNECTED:
        return "connected"
    if state == "unavailable":
        return "disconnected"
    return "unknown"


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def blank():
    return {"connected_seconds": 0.0, "disconnected_seconds": 0.0,
            "unknown_seconds": 0.0, "outages": 0, "partial_outages": 0}


class ConnectivityLedger:
    def __init__(self, entity, zone, saved=None):
        self.entity, self.zone = entity, zone
        self.days, self.events, self.open = {}, [], None
        self.cursor, self.state = None, "unknown"
        self.connected_since = None
        if saved is not None:
            self._restore(saved)

    def _restore(self, saved):
        if not isinstance(saved, dict) or saved.get("entity") != self.entity or saved.get("zone") != str(self.zone):
            raise ValueError("Connectivity storage identity mismatch")
        days, events = saved["days"], saved["events"]
        if not isinstance(days, dict) or not isinstance(events, list):
            raise ValueError("Invalid connectivity storage")
        for day, counters in days.items():
            datetime.strptime(day, "%Y-%m-%d")
            if not isinstance(counters, dict) or set(counters) != set(blank()) or any(not _number(v) for v in counters.values()):
                raise ValueError("Invalid connectivity day")
        def valid_event(event):
            if (not isinstance(event, dict) or event.get("confirmed") not in (True, False)
                or not _number(event.get("start")) or not _number(event.get("last_seen"))
                or event["last_seen"] < event["start"]
                or not _number(event.get("seconds"))):
                raise ValueError("Invalid connectivity event")
        for event in events:
            valid_event(event)
        active = saved.get("open")
        if active is not None:
            valid_event(active)
        self.days, self.events = deepcopy(days), deepcopy(events)
        if active is not None:
            # Never credit the unobserved span while HA was stopped.
            self.events.append(dict(active, end=active["last_seen"], end_reason="ha_restart"))
        self.events = self.events[-100:]

    def _day(self, stamp):
        return datetime.fromtimestamp(stamp, self.zone).date().isoformat()

    def _add_interval(self, start, end):
        while start < end:
            day = datetime.fromtimestamp(start, self.zone).date()
            midnight = datetime.combine(day + timedelta(days=1), time(), self.zone).timestamp()
            stop = min(end, midnight)
            if stop <= start:
                break
            self.days.setdefault(day.isoformat(), blank())[self.state + "_seconds"] += stop - start
            if self.open is not None and self.state == "disconnected":
                self.open["seconds"] += stop - start
                self.open["last_seen"] = stop
            start = stop

    def _end(self, reason):
        if self.open is not None:
            self.events.append(dict(self.open, end=self.open["last_seen"], end_reason=reason))
            self.events = self.events[-100:]
            self.open = None

    def observe(self, stamp, state):
        """One observed state; gaps/clock rollback are never counted as downtime."""
        if state not in STATES or not _number(stamp):
            raise ValueError("Invalid observation")
        previous = self.state
        continuous = self.cursor is not None and 0 <= stamp - self.cursor <= MAX_GAP
        if continuous:
            self._add_interval(self.cursor, stamp)
        elif self.cursor is not None:
            self._end("observation_gap")
            previous = "unknown"
        changed = not continuous or state != previous
        if changed:
            self.connected_since = stamp if state == "connected" else None
            if self.open is not None:
                self._end("reconnected" if state == "connected" else "state_unknown")
            if state == "disconnected":
                confirmed = continuous and previous == "connected"
                self.open = {"start": stamp, "last_seen": stamp, "seconds": 0.0, "confirmed": confirmed}
                self.days.setdefault(self._day(stamp), blank())["outages" if confirmed else "partial_outages"] += 1
        self.cursor, self.state = stamp, state
        cutoff = (datetime.fromtimestamp(stamp, self.zone).date() - timedelta(days=RETENTION_DAYS-1)).isoformat()
        self.days = {k: v for k, v in self.days.items() if k >= cutoff}
        return changed

    def suspend(self, stamp):
        if self.cursor is not None and 0 <= stamp - self.cursor <= MAX_GAP:
            self._add_interval(self.cursor, stamp)
        self._end("ha_stopped")
        self.cursor, self.state = None, "unknown"
        self.connected_since = None

    def report(self, stamp):
        day = self._day(stamp)
        def totals(rows):
            result = blank()
            for row in rows:
                for key in result:
                    result[key] += row[key]
            known = result["connected_seconds"] + result["disconnected_seconds"]
            result["availability_pct"] = 100 * result["connected_seconds"] / known if known else None
            result["observed_seconds"] = known
            return result
        return {"target": self.entity, "status": self.state, "connected_since": self.connected_since, "today": totals([self.days.get(day, blank())]),
                "month": totals(v for k, v in self.days.items() if k.startswith(day[:7])),
                "active_outage": deepcopy(self.open), "last_outage": deepcopy(self.events[-1]) if self.events else None,
                "time_zone": str(self.zone), "retention_days": RETENTION_DAYS, "basis": "observed_ha_availability"}

    def export(self):
        return deepcopy({"entity": self.entity, "zone": str(self.zone), "days": self.days,
                         "events": self.events, "open": self.open})
