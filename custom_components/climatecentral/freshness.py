"""One telemetry freshness policy; never used to set recovery's safety limit."""
from .performance_engine import bounded

AGE_OPTIONS = {"power": "power_max_age_seconds", "inlet": "inlet_max_age_seconds",
               "outlet": "outlet_max_age_seconds"}
MIN_AGE = 60
MAX_AGE = 1800
DEFAULT_AGE = 600


def age_limits(options=None):
    """Defaults for existing entries; malformed stored options fall back to 180 s."""
    options = options or {}
    limits = {"room": 900, "outdoor": 900}
    for role, key in AGE_OPTIONS.items():
        value = options.get(key, DEFAULT_AGE)
        limits[role] = value if type(value) is int and MIN_AGE <= value <= MAX_AGE else 180
    return limits


def state_age(state, now):
    stamp = getattr(state, "last_reported", None) or getattr(state, "last_updated", None)
    if stamp is None or getattr(stamp, "tzinfo", None) is None:
        return None
    return (now - stamp).total_seconds()


def is_fresh(age, limit):
    return age is not None and -30 <= age <= limit


def telemetry_reading(state, kind, now, limit):
    """Validated W/°C and diagnostics, including last valid numeric value."""
    age = state_age(state, now)
    status = "missing" if state is None else "invalid"
    value = None
    if state is not None:
        if state.state in ("unknown", "unavailable"):
            status = state.state
        else:
            unit = state.attributes.get("unit_of_measurement")
            if kind == "power":
                raw = bounded(state.state, 0, 100000)
                value = bounded(raw * (1000 if unit == "kW" else 1), 0, 100000) if raw is not None and unit in ("W", "kW") else None
            else:
                raw = bounded(state.state, -100, 200)
                value = bounded((raw-32)*5/9 if unit == "°F" else raw if unit == "°C" else None, -40, 60) if raw is not None else None
            status = "stale" if not is_fresh(age, limit) else "invalid" if value is None else "fresh"
    return (value if status == "fresh" else None,
            {"status": status, "age_seconds": age, "max_age_seconds": limit}, value)
