"""Pure/duck-typed preview adapters. No HA services, files or state are written."""
import datetime as dt
from .history_engine import profile_applies
from .connectivity import classify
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


def performance_preview(states, config, profile, now, not_before=None):
    """Use the same sample and calibration rules as dev3, but never append a log."""
    if not config.get("legacy_history") or config.get("entity") != "climate.lyfco_12k_duo":
        return "not_selected", None
    climate_state = states.get(config["entity"])
    if classify(getattr(climate_state, "state", None)) != "connected":
        return "communication_unavailable", None
    telemetry = states.get(config.get("telemetry_entity") or "sensor.climatecentral_lyfco_telemetry")
    if telemetry is None or telemetry.state in ("unknown", "unavailable"):
        return "unavailable", None
    data = telemetry.attributes.get("data")
    raw = data.get("sample") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return "invalid_sample", None
    stamp = number(raw.get("ts"))
    if stamp is None or not -30 <= now.timestamp() - stamp <= 150 or (not_before is not None and stamp < not_before - 1):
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


def operation_preview(states, config, now):
    """External measured power is independent of the climate connection."""
    climate = states.get(config["entity"])
    connection = classify(getattr(climate, "state", None))
    fault = states.get(config["fault_entity"])
    legacy = config.get("legacy_history") and config["entity"] == "climate.lyfco_12k_duo"
    meter_id = config.get("power_entity") or ("sensor.lyfco_12k_duo_power" if legacy else None)
    meter = states.get(meter_id) if meter_id else None
    watts = None
    last_watts = None
    age = None
    meter_status = "missing" if meter is None else meter.state if meter.state in ("unknown", "unavailable") else "invalid"
    if meter and meter.state not in ("unknown", "unavailable"):
        value = bounded(meter.state, 0, 100000)
        stamp = getattr(meter, "last_reported", None) or getattr(meter, "last_updated", None)
        unit = meter.attributes.get("unit_of_measurement")
        age = (now-stamp).total_seconds() if stamp else None
        if value is not None and unit in ("W", "kW"):
            last_watts = value * (1000 if unit == "kW" else 1)
            meter_status = "fresh" if age is not None and -30 <= age <= 180 else "stale"
            if meter_status == "fresh":
                watts = last_watts
    threshold = bounded(config.get("compressor_threshold"), 100, 2000) or 300
    code = fault.attributes.get("fault_code") if fault else None
    if connection != "connected":
        fault_status = "unverified"
    elif fault and fault.state == "on":
        fault_status = "reported" if number(code) is not None and number(code)>0 else "unknown_problem"
    elif fault and fault.state == "off":
        fault_status = "clear"
    else:
        fault_status = "unverified"
    active = watts >= threshold if watts is not None else None
    activity = "unknown" if active is None else "above_threshold" if active else "below_threshold"
    def energy(key, fallback):
        entity = config.get(key) or (fallback if legacy else None)
        st = states.get(entity) if entity else None
        val = bounded(st.state, 0, 1e12) if st else None
        unit = st.attributes.get("unit_of_measurement") if st else None
        if key=="energy_monthly_entity" and st:
            # Do not multiply a previous-month counter by a new-month price.
            stamp=getattr(st,"last_updated",None) or getattr(st,"last_reported",None)
            if not stamp or stamp.tzinfo is None or stamp.astimezone(now.tzinfo).strftime("%Y-%m")!=now.strftime("%Y-%m"):
                return None
            if st.attributes.get("month",now.strftime("%Y-%m"))!=now.strftime("%Y-%m"):
                return None
        return val * (0.001 if unit == "Wh" else 1) if val is not None and unit in ("Wh", "kWh") else None
    return activity, {"target": config["entity"], "connectivity": connection,
        "mode": climate.state if connection == "connected" else None,
        "fault_status": fault_status, "fault_code": code if connection == "connected" else None,
        "power_entity": meter_id, "watts": watts, "meter_diagnostics": {"status": meter_status, "age_seconds": age, "last_watts": last_watts}, "compressor_est": active,
        "threshold_w": threshold, "energy_today_kwh": energy("energy_daily_entity", "sensor.lyfco_12k_duo_energy_daily"),
        "energy_month_kwh": energy("energy_monthly_entity", "sensor.lyfco_12k_duo_energy_monthly"),
        "basis": "external_meter", "read_only": True}
