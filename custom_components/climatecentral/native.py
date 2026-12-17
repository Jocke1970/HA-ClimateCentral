"""Native telemetry, settings validation and isolated period replay (no HA writes)."""
import datetime as dt
import json
import os
import re
from pathlib import Path
from .connectivity import classify
from .history_engine import bounds, read_profile, profile_applies
from .migration import _safe_existing
from .performance_engine import bounded, calculate, number, pair_ready

TEMP_KEYS = ("inlet", "outlet", "room", "outdoor")
PAIR_KEYS = ("heat_supply", "heat_exhaust", "cool_supply", "cool_exhaust")
BASES = ("gross_sensible", "net_sensible", "gross_total", "net_total")
ENTITY_RE = re.compile(r"sensor\.[a-z0-9_]+")
SESSION_RE = re.compile(r"[0-9a-f]{32}")
DEFAULT_SOURCES = {"power": "sensor.lyfco_12k_duo_power", "inlet": "sensor.lyfco_12k_insugsluft",
                   "outlet": "sensor.lyfco_12k_utblas", "room": "sensor.tvoc_temperatur"}


def _mapping(value):
    if not isinstance(value, dict):
        raise ValueError("Expected settings object")
    return value


def validate_settings(value):
    """Unknown settings are rejected. Zero/absent airflow means not calibrated."""
    value = _mapping(value)
    keys = {"sources", "model", "hose", "heat_threshold", "cool_threshold", *PAIR_KEYS}
    if set(value) - keys:
        raise ValueError("Unknown native settings")
    sources = _mapping(value.get("sources", {}))
    if set(sources) - {"power", *TEMP_KEYS, *("rh_"+k for k in TEMP_KEYS)}:
        raise ValueError("Unknown sensor role")
    if any(not isinstance(v, str) or not ENTITY_RE.fullmatch(v) for v in sources.values()):
        raise ValueError("Use exact sensor entity IDs")
    if len(set(sources.values())) != len(sources):
        raise ValueError("Sensor roles must use distinct entities")
    model = value.get("model", "measured")
    hose = value.get("hose", "unknown")
    if model not in ("assumed", "reference", "measured", "field_calibration_v1"):
        raise ValueError("Unknown airflow model")
    if hose not in ("single_hose", "dual_hose", "unknown"):
        raise ValueError("Unknown hose configuration")
    out = {"sources": dict(sources), "model": model, "hose": hose}
    for key in PAIR_KEYS:
        pair = _mapping(value.get(key, {}))
        if set(pair) - {"low", "high"}:
            raise ValueError("Only LOW and HIGH airflow are supported")
        out[key] = {}
        for speed in ("low", "high"):
            v = pair.get(speed)
            if v is not None and bounded(v, 0, 1500) is None:
                raise ValueError("Airflow must be between 0 and 1500 m³/h")
            out[key][speed] = number(v) or None
    for key in ("heat_threshold", "cool_threshold"):
        v = bounded(value.get(key, 300), 100, 2000)
        if v is None:
            raise ValueError("Compressor threshold must be between 100 and 2000 W")
        out[key] = v
    return out


def import_settings(generation, entity, entry_data, stamp):
    """Read only a fully verified generation; migration never activates a writer."""
    from .staging import _verify
    import hashlib
    generation = Path(generation)
    manifest_path = _safe_existing(generation, generation / "manifest.json")
    payload = manifest_path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != generation.name:
        raise ValueError("Migration manifest checksum mismatch")
    manifest = json.loads(payload)
    if manifest.get("schema") != 1 or manifest.get("entity") != entity or not manifest.get("legacy_history"):
        raise ValueError("Migration generation belongs to another device")
    if entity != "climate.lyfco_12k_duo":
        raise ValueError("Legacy settings are Lyfco-specific")
    _verify(generation, manifest)
    if "legacy_state_snapshot.json" not in manifest["files"]:
        raise ValueError("Snapshot has no captured helper settings")
    raw = json.loads((generation / "legacy_state_snapshot.json").read_text(encoding="utf-8"))
    def helper(domain, key):
        data = raw.get(domain+".climatecentral_lyfco_"+key, {})
        return data.get("state")
    def pair(key):
        return {speed: number(helper("input_number", key+"_"+speed)) for speed in ("low", "high")}
    sources = dict(DEFAULT_SOURCES)
    if entry_data.get("power_entity"):
        sources["power"] = entry_data["power_entity"]
    for role, key in [("outdoor", "outdoor_entity"), *(("rh_"+k,"rh_"+k+"_entity") for k in TEMP_KEYS)]:
        v = helper("input_text", key)
        if isinstance(v, str) and ENTITY_RE.fullmatch(v):
            sources[role] = v
    value = {"sources": sources, "model": helper("input_select", "airflow_model") or "measured",
             "hose": helper("input_select", "hose_mode") or "unknown",
             "heat_supply": pair("supply"), "heat_exhaust": pair("exhaust"),
             "cool_supply": pair("cool_supply"), "cool_exhaust": pair("cool_exhaust"),
             "heat_threshold": entry_data.get("compressor_threshold", 300),
             "cool_threshold": number(helper("input_number", "cool_threshold")) or 300}
    if value["model"] not in ("assumed", "reference", "measured"):
        value["model"] = "measured"
    if value["hose"] not in ("single_hose", "dual_hose"):
        value["hose"] = "unknown"
    if "packages/lyfco_12k_duo/lyfco_field_profile.json" in manifest["files"]:
        profile = read_profile(generation / "packages/lyfco_12k_duo")
        if value["hose"] == "single_hose" and profile_applies(profile, stamp):
            value.update(model="field_calibration_v1", heat_supply=profile["heat_supply"], heat_exhaust=profile["heat_exhaust"])
    return validate_settings(value)


def reading(states, entity, kind, now, max_age):
    state = states.get(entity) if entity else None
    if state is None:
        return None
    stamp = getattr(state, "last_reported", None) or getattr(state, "last_updated", None)
    if stamp is None or not -30 <= (now-stamp).total_seconds() <= max_age:
        return None
    v = number(state.state)
    unit = state.attributes.get("unit_of_measurement")
    if v is None:
        return None
    if kind == "temperature":
        return bounded((v-32)*5/9 if unit == "°F" else v if unit == "°C" else None, -40, 60)
    if kind == "power":
        return bounded(v*1000 if unit == "kW" else v if unit == "W" else None, 0, 100000)
    return bounded(v, 0, 100) if unit == "%" else None


def observe(states, target, fault_entity, settings, now, connection):
    """Raw current inputs and model config, no legacy telemetry sensor required."""
    climate = states.get(target)
    connected = classify(getattr(climate, "state", None)) == "connected"
    attrs = climate.attributes if connected else {}
    fault = states.get(fault_entity)
    sources = settings["sources"]
    config = {k: settings[k] for k in (*PAIR_KEYS, "heat_threshold", "cool_threshold", "hose")}
    config["rh"] = {k: reading(states,sources.get("rh_"+k),"rh",now,900) for k in TEMP_KEYS}
    mode = climate.state if connected else None
    watts = reading(states, sources.get("power"), "power", now, 180)
    sample = {"ts": now.timestamp(), "mode": mode, "fan": attrs.get("fan_mode"), "action": attrs.get("hvac_action"),
              "model": settings["model"], "watts": watts, "fault": fault.state if connected and fault else None,
              "source_fresh": connected and connection.get("status") == "connected",
              "boot": False, "config_ready": settings["model"] in ("assumed", "reference") or pair_ready(settings["heat_supply"]),
              "connection_epoch": connection.get("connected_since") if connected else None}
    sample.update({k: reading(states,sources.get(k),"temperature",now,180 if k in ("inlet","outlet") else 900) for k in TEMP_KEYS})
    result = calculate(sample, config)
    if settings["model"] == "field_calibration_v1" and mode == "heat":
        result.update(quality="estimated", measured=False)
    return sample, config, result


def native_directory(root, entry_id):
    root = Path(root).resolve()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",entry_id):
        raise ValueError("Invalid entry ID")
    return _safe_existing(root, root / ".storage/climatecentral_native" / entry_id)


def append(directory, record, stamp):
    directory = Path(directory)
    if not SESSION_RE.fullmatch(record["session"]):
        raise ValueError("Invalid recording session")
    directory.mkdir(parents=True, exist_ok=True)
    file = _safe_existing(directory, directory / f"samples_{stamp:%Y-%m}_{record['session']}.jsonl")
    payload = json.dumps(record,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n"
    with file.open("a",encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())


def bucket():
    return {"observed_seconds": 0.0, "meter_seconds": 0.0, "estimated_active_seconds": 0.0, "electricity_kwh": 0.0,
            "heat": {b: {"seconds": 0.0, "thermal_kwh": 0.0, "electricity_kwh": 0.0} for b in BASES[:2]},
            "cool": {b: {"seconds": 0.0, "thermal_kwh": 0.0, "electricity_kwh": 0.0} for b in BASES}}


def _summarize(row):
    for mode in ("heat","cool"):
        for basin in row[mode].values():
            basin["ratio"] = basin["thermal_kwh"]/basin["electricity_kwh"] if basin["electricity_kwh"]>0 else None
    return row


def aggregate(directory, target, anchor, view, zone, now):
    """Raw original inputs remain unchanged. No interpolation across sessions, gaps,
    disconnected/reconnected climate or model changes; independent meter coverage."""
    start,end = bounds(anchor,view)
    lo,hi = (dt.datetime.combine(d,dt.time(),zone).timestamp() for d in (start,end))
    months = {(start-dt.timedelta(days=1)).strftime("%Y-%m"),start.strftime("%Y-%m"),end.strftime("%Y-%m")}
    days = {(start+dt.timedelta(days=i)).isoformat(): bucket() for i in range((end-start).days)}
    rows, conflicts = {}, set()
    invalid = 0
    for path in sorted(Path(directory).glob("samples_*.jsonl")):
        if path.name[8:15] not in months:
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError("Unsafe native telemetry source")
        with path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    record=json.loads(line)
                    stamp=dt.datetime.fromisoformat(record["timestamp"])
                    if stamp.tzinfo is None or record["schema"]!=1 or record["target"]!=target or not SESSION_RE.fullmatch(record["session"]):
                        raise ValueError("Invalid record identity")
                    ts=stamp.timestamp()
                    raw_ts=number(record["sample"]["ts"])
                    if raw_ts is None or abs(ts-raw_ts)>1 or type(record["seq"]) is not int or record["seq"]<1 or bounded(record.get("activity_threshold"),100,2000) is None:
                        raise ValueError("Invalid sequence or timestamp")
                    if not lo-90<=ts<=min(hi+90,now.timestamp()):
                        continue
                    result=calculate(record["sample"],record["config"])
                    value=(record,result)
                    if ts in rows and rows[ts]!=value:
                        conflicts.add(ts)
                    else:
                        rows[ts]=value
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                    invalid+=1
    timeline=sorted(rows)
    total=bucket()
    for ta,tb in zip(timeline,timeline[1:]):
        a,ap=rows[ta]; b,bp=rows[tb]
        if ta in conflicts or tb in conflicts or a["session"]!=b["session"] or a["seq"]+1!=b["seq"] or not 0<tb-ta<=90:
            continue
        sa,sb=a["sample"],b["sample"]
        cursor,limit=max(ta,lo),min(tb,hi)
        while cursor<limit:
            day=dt.datetime.fromtimestamp(cursor,zone).date()
            stop=min(limit,dt.datetime.combine(day+dt.timedelta(days=1),dt.time(),zone).timestamp())
            seconds=stop-cursor
            if seconds<=0: break
            def integrate(x,y):
                left=x+(y-x)*(cursor-ta)/(tb-ta)
                right=x+(y-x)*(stop-ta)/(tb-ta)
                return (left+right)*seconds/7200000
            wa,wb=(bounded(s.get("watts"),0,100000) for s in (sa,sb))
            mode=sa.get("mode")
            identity=lambda r: {k:v for k,v in r["config"].items() if k!="rh"}
            eligible=(mode in ("heat","cool") and mode==sb.get("mode") and ap["reason"]==bp["reason"]=="ready"
                      and sa.get("connection_epoch") is not None and sa["connection_epoch"]==sb.get("connection_epoch")
                      and sa.get("fan")==sb.get("fan") and sa.get("model")==sb.get("model") and identity(a)==identity(b))
            for row in (days[day.isoformat()],total):
                row["observed_seconds"]+=seconds
                if wa is not None and wb is not None:
                    row["meter_seconds"]+=seconds
                    row["electricity_kwh"]+=integrate(wa,wb)
                    if wa>=number(a["activity_threshold"]) and wb>=number(b["activity_threshold"]) and number(a["activity_threshold"])==number(b["activity_threshold"]):
                        row["estimated_active_seconds"]+=seconds
                if eligible:
                    for basis, values in row[mode].items():
                        x,y=ap[basis+"_w"],bp[basis+"_w"]
                        if x is None or y is None: continue
                        values["seconds"]+=seconds
                        values["thermal_kwh"]+=integrate(x,y)
                        values["electricity_kwh"]+=integrate(ap["watts"],bp["watts"])
            cursor=stop
    return {"start":start.isoformat(),"end":end.isoformat(),"view":view,"basis":"native_observed_only",
            "days":{day:_summarize(row) for day,row in days.items()},"total":_summarize(total),
            "invalid_rows":invalid,"conflicts":len(conflicts)}
