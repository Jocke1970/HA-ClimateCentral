"""Pure/duck-typed preview adapters. No HA services, files or state are written."""
import datetime as dt
from .history_engine import profile_applies
from .performance_engine import calculate, bounded, number
from .schedule_engine import next_rule

PREFIX = "climatecentral_lyfco_"


def scheduler_preview(snapshot, entity, now, zone):
    data = snapshot["scheduler"]
    result = {"target": entity, "ready": False, "read_only": True, "timer": None,
              "remaining": None, "rules": [], "schedule_enabled": None, "next": None,
              "last": None, "history": [], "time_zone": str(zone)}
    if data is not None:
        timer = data["timer"]
        result.update(timer=timer, remaining=max(0, int(timer["at"] - now)) if timer else None,
                      rules=data["rules"], schedule_enabled=data["schedule_enabled"],
                      next=next_rule(data["rules"], now, zone) if data["schedule_enabled"] else None,
                      last=data.get("last"), history=data.get("history", []))
    return result


def performance_preview(states, config, profile, now):
    """Use the same sample and calibration rules as dev3, but never append a log."""
    if not config.get("legacy_history") or config.get("entity") != "climate.lyfco_12k_duo":
        return "not_selected", None
    telemetry = states.get(config.get("telemetry_entity") or "sensor.climatecentral_lyfco_telemetry")
    if telemetry is None or telemetry.state in ("unknown", "unavailable"):
        return "unavailable", None
    data = telemetry.attributes.get("data")
    raw = data.get("sample") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return "invalid_sample", None
    stamp = number(raw.get("ts"))
    if stamp is None or not -30 <= now.timestamp() - stamp <= 150:
        return "stale", None

    def state(entity):
        value = states.get(entity)
        return value.state if value else None

    def pair(suffix):
        return {fan: number(state("input_number." + PREFIX + suffix + "_" + fan)) for fan in ("low", "high")}

    def humidity(kind):
        entity = state("input_text." + PREFIX + "rh_" + kind + "_entity") or ""
        value = states.get(entity) if entity.startswith("sensor.") else None
        reported = getattr(value, "last_reported", None) or getattr(value, "last_updated", None)
        age = (now - reported).total_seconds() if reported else None
        return bounded(value.state, 0, 100) if value and value.attributes.get("unit_of_measurement") == "%" and age is not None and -30 <= age <= 900 else None

    sample = {key: raw.get(key) for key in ("ts", "mode", "fan", "watts", "inlet", "outlet", "room", "outdoor", "model", "action", "boot", "config_ready", "price", "gas", "internal", "target")}
    climate = states.get(config["entity"])
    sample["source_fresh"] = bool(climate and climate.state == sample["mode"] and climate.attributes.get("fan_mode") == sample["fan"])
    sample["fault"] = state(config["fault_entity"])
    defrost = states.get(config.get("defrost_entity") or "sensor.climatecentral_lyfco_defrost")
    defrost_data = defrost.attributes.get("data", {}) if defrost else {}
    sample["defrost"] = "suspected" if isinstance(defrost_data, dict) and defrost_data.get("event") and sample["mode"] == "heat" else None
    cfg = {"heat_supply": pair("supply"), "heat_exhaust": pair("exhaust"), "cool_supply": pair("cool_supply"), "cool_exhaust": pair("cool_exhaust"), "heat_threshold": 300,
           "cool_threshold": number(state("input_number." + PREFIX + "cool_threshold")), "hose": state("input_select." + PREFIX + "hose_mode"),
           "rh": {kind: humidity(kind) for kind in ("inlet", "outlet", "room", "outdoor")}}
    if sample["mode"] == "heat" and cfg["hose"] == "single_hose" and profile_applies(profile, stamp):
        sample["model"] = "field_calibration_v1"
        cfg.update(heat_supply=profile["heat_supply"], heat_exhaust=profile["heat_exhaust"])
    result = calculate(sample, cfg)
    if sample["model"] == "field_calibration_v1" and profile:
        result.update(quality="estimated", measured=False, installation=profile["installation"])
    return result["reason"], result
