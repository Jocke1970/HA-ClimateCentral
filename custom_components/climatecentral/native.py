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
from . import native_economy as economy
from .pricing import price_for_interval
from .native_diagnostics import Diagnostics, contiguous, known_pair, fan_running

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
    keys = {"sources", "model", "hose", "heat_threshold", "cool_threshold", "filter_limit_hours", "economy", *PAIR_KEYS}
    if set(value) - keys:
        raise ValueError("Unknown native settings")
    sources = _mapping(value.get("sources", {}))
    if set(sources) - {"power", "electricity_price", "gas_price", *TEMP_KEYS, *("rh_"+k for k in TEMP_KEYS)}:
        raise ValueError("Unknown sensor role")
    if any(not isinstance(v, str) or not (ENTITY_RE.fullmatch(v) or role=="gas_price" and re.fullmatch(r"input_number\.[a-z0-9_]+",v)) for role,v in sources.items()):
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
    limit=bounded(value.get("filter_limit_hours",100),10,500)
    if limit is None: raise ValueError("Filter interval must be 10–500 hours")
    out["filter_limit_hours"]=limit
    out["economy"]=economy.economy_settings(value.get("economy",{}))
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
    sources.update(electricity_price="sensor.nordpool_kwh_se3_sek_2_10_025",gas_price="input_number.wecamp_gasolpris")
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
             "cool_threshold": number(helper("input_number", "cool_threshold")) or 300,
             "filter_limit_hours": number(helper("input_number","filter_limit")) or 100,
             "economy":{"gas_efficiency_pct":number(helper("input_number","gas_efficiency")) or 100,
                        "gas_vent_loss_w":number(helper("input_number","gas_vent_loss")) or 0}}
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
    if kind=="price":
        factor={"sek/kwh":1,"kr/kwh":1,"öre/kwh":.01,"sek/mwh":.001,"kr/mwh":.001}.get((unit or "").lower().replace(" ",""))
        return bounded(v*factor,-100,10000) if factor is not None else None
    if kind=="gas":
        return bounded(v,0,10000) if (unit or "").lower().replace(" ","") in ("sek/kg","kr/kg") or (not unit and entity.startswith("input_number.")) else None
    return bounded(v, 0, 100) if unit == "%" else None


def observe(states, target, fault_entity, settings, now, connection, temperature_unit=None, price=None):
    """Raw current inputs and model config, no legacy telemetry sensor required."""
    climate = states.get(target)
    connected = classify(getattr(climate, "state", None)) == "connected"
    attrs = climate.attributes if connected else {}
    fault = states.get(fault_entity)
    sources = settings["sources"]
    config = {k: settings[k] for k in (*PAIR_KEYS, "heat_threshold", "cool_threshold", "hose")}
    config["economy"] = settings["economy"]
    config["rh"] = {k: reading(states,sources.get("rh_"+k),"rh",now,900) for k in TEMP_KEYS}
    mode = climate.state if connected else None
    watts = reading(states, sources.get("power"), "power", now, 180)
    sample = {"ts": now.timestamp(), "mode": mode, "fan": attrs.get("fan_mode"), "action": attrs.get("hvac_action"),
              "model": settings["model"], "watts": watts, "fault": fault.state if connected and fault else None,
              "source_fresh": connected and connection.get("status") == "connected",
              "boot": False, "config_ready": settings["model"] in ("assumed", "reference") or pair_ready(settings["heat_supply"]),
              "connection_epoch": connection.get("connected_since") if connected else None}
    sample.update({k: reading(states,sources.get(k),"temperature",now,180 if k in ("inlet","outlet") else 900) for k in TEMP_KEYS})
    sample["source_diagnostics"] = {}
    for key in ("power", *TEMP_KEYS):
        source = sources.get(key)
        st = states.get(source) if source else None
        stamp = (getattr(st,"last_reported",None) or getattr(st,"last_updated",None)) if st else None
        age = (now-stamp).total_seconds() if stamp else None
        limit = 180 if key in ("power","inlet","outlet") else 900
        val = sample["watts" if key == "power" else key]
        status = "missing" if st is None else st.state if st.state in ("unknown","unavailable") else "stale" if age is None or not -30 <= age <= limit else "invalid" if val is None else "fresh"
        sample["source_diagnostics"][key] = {"entity":source,"status":status,"age_seconds":age}
    # Climate current temperature is already in HA's configured unit; default
    # Celsius only when target exposes it explicitly or HA supplies the unit.
    internal=number(attrs.get("current_temperature"))
    unit=attrs.get("temperature_unit") or temperature_unit
    sample["internal"]=bounded((internal-32)*5/9 if unit=="°F" and internal is not None else internal if unit=="°C" else None,-40,60)
    sample["price_sek_kwh"]=reading(states,sources.get("electricity_price"),"price",now,7200) if price is None else price["value"]
    if price is not None:
        sample["price_sek_kwh"]=price["value"]
        sample["price"]=dict(price)
    # A configured manual gas helper is a persistent price, not live telemetry.
    gas_source=sources.get("gas_price")
    if gas_source and gas_source.startswith("input_number."):
        st=states.get(gas_source)
        unit=(st.attributes.get("unit_of_measurement") or "").lower().replace(" ","") if st else None
        sample["gas_price_sek_kg"]=bounded(st.state,0,10000) if st and unit in ("","sek/kg","kr/kg") else None
    else:
        sample["gas_price_sek_kg"]=reading(states,gas_source,"gas",now,86400) if gas_source else settings["economy"]["gas_price_sek_kg"]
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
            "priced_meter_seconds":0.0,"priced_meter_kwh":0.0,"meter_cost_sek":0.0,
            "heat": {b: {"seconds": 0.0, "thermal_kwh": 0.0, "electricity_kwh": 0.0, "priced_seconds":0.0,"priced_thermal_kwh":0.0,"cost_sek":0.0} for b in BASES[:2]},
            "cool": {b: {"seconds": 0.0, "thermal_kwh": 0.0, "electricity_kwh": 0.0, "priced_seconds":0.0,"priced_thermal_kwh":0.0,"cost_sek":0.0} for b in BASES},
            "economy":{b:economy.bucket() for b in BASES[:2]},
            "economy_gross":{b:economy.bucket() for b in BASES[:2]},
            "cycles":{"starts":0,"completed":0,"seconds":0.0,"shortest":None,"longest":None},
            "defrost":{"reported":0,"suspected":0,"seconds":0.0,"electricity_kwh":0.0,"energy_coverage_events":0},
            "fan_seconds":0.0, "fan_observed_seconds":0.0}


def _summarize(row):
    for mode in ("heat","cool"):
        for basin in row[mode].values():
            basin["cost_per_thermal_kwh"]=basin["cost_sek"]/basin["priced_thermal_kwh"] if basin["priced_thermal_kwh"]>0 else None
            if not basin["priced_seconds"]: basin["cost_sek"]=None
            basin["ratio"] = basin["thermal_kwh"]/basin["electricity_kwh"] if basin["electricity_kwh"]>0 else None
    if not row["priced_meter_seconds"]: row["meter_cost_sek"]=None
    row["price_coverage_percent"]=100*row["priced_meter_seconds"]/row["meter_seconds"] if row["meter_seconds"] else None
    for comparison in (*row["economy"].values(), *row["economy_gross"].values()): economy.summarize(comparison)
    return row


def read_records(directory,target,lo,hi,months=None,validate_thermal=True):
    rows, conflicts = {}, set()
    invalid = 0
    earliest_month=dt.datetime.fromtimestamp(max(0,lo-172800),dt.timezone.utc).strftime("%Y-%m")
    for path in sorted(Path(directory).glob("samples_*.jsonl")):
        if path.name[8:15]<earliest_month: continue
        if months is not None and path.name[8:15] not in months:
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
                    if raw_ts is None or not isinstance(record["sample"]["ts"],(int,float)) or abs(ts-raw_ts)>1 or type(record["seq"]) is not int or record["seq"]<1 or bounded(record.get("activity_threshold"),100,2000) is None:
                        raise ValueError("Invalid sequence or timestamp")
                    if not lo<=ts<=hi:
                        continue
                    if validate_thermal:
                        calculate(record["sample"],record["config"])
                        if "economy" in record["config"]: economy.economy_settings(record["config"]["economy"])
                    value=record
                    if ts in rows and rows[ts]!=value:
                        conflicts.add(ts)
                    else:
                        rows[ts]=value
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                    invalid+=1
    return rows, conflicts, invalid


def aggregate(directory, target, anchor, view, zone, now, after=None):
    """Raw original inputs remain unchanged. No interpolation across sessions, gaps,
    disconnected/reconnected climate or model changes; independent meter coverage."""
    start,end = bounds(anchor,view)
    lo,hi = (dt.datetime.combine(d,dt.time(),zone).timestamp() for d in (start,end))
    if after is not None: lo=max(lo,after)
    months = {(start-dt.timedelta(days=1)).strftime("%Y-%m"),start.strftime("%Y-%m"),end.strftime("%Y-%m")}
    days = {(start+dt.timedelta(days=i)).isoformat(): bucket() for i in range((end-start).days)}
    # Include the preceding day for cycle/defrost context, never include its
    # energy in the requested period. Longer cycles are left incomplete.
    rows,conflicts,invalid=read_records(directory,target,lo-86400,min(hi+90,now.timestamp()),months)
    tracker=Diagnostics()
    details={}
    for ts in sorted(rows):
        if ts in conflicts:
            tracker=Diagnostics()
            continue
        rec=rows[ts]
        diagnostic=tracker.observe(rec)
        sample=dict(rec["sample"])
        if diagnostic["exclude_thermal"]:
            sample["defrost"]="suspected"
        details[ts]=(diagnostic,calculate(sample,rec["config"]))
    timeline=sorted(rows)
    total=bucket()
    observed_start = observed_end = None
    for ts,(diagnostic,_) in details.items():
        if not lo<=ts<hi: continue
        day=dt.datetime.fromtimestamp(ts,zone).date().isoformat()
        for row in (days[day],total):
            cycles=row["cycles"]; d=row["defrost"]
            cycles["starts"]+=int(diagnostic["cycle_started"])
            if event:=diagnostic["cycle_completed"]:
                duration=event["seconds"]
                cycles["completed"]+=1; cycles["seconds"]+=duration
                cycles["shortest"]=duration if cycles["shortest"] is None else min(cycles["shortest"],duration)
                cycles["longest"]=duration if cycles["longest"] is None else max(cycles["longest"],duration)
            if event:=diagnostic["defrost_event"]:
                d[event["kind"]]+=1; d["seconds"]+=event["seconds"]
                if event["electricity_kwh"] is not None:
                    d["electricity_kwh"]+=event["electricity_kwh"]; d["energy_coverage_events"]+=1
    for ta,tb in zip(timeline,timeline[1:]):
        if ta in conflicts or tb in conflicts: continue
        a,b=rows[ta],rows[tb]
        ap,bp=details[ta][1],details[tb][1]
        if not contiguous(a,b):
            continue
        sa,sb=a["sample"],b["sample"]
        cursor,limit=max(ta,lo),min(tb,hi)
        while cursor<limit:
            day=dt.datetime.fromtimestamp(cursor,zone).date()
            stop=min(limit,dt.datetime.combine(day+dt.timedelta(days=1),dt.time(),zone).timestamp())
            seconds=stop-cursor
            if seconds<=0: break
            observed_start = cursor if observed_start is None else min(observed_start,cursor)
            observed_end = stop if observed_end is None else max(observed_end,stop)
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
            gross_price=price_for_interval(sa,sb,ta,tb,zone)
            for row in (days[day.isoformat()],total):
                row["observed_seconds"]+=seconds
                if wa is not None and wb is not None:
                    row["meter_seconds"]+=seconds
                    row["electricity_kwh"]+=integrate(wa,wb)
                    if gross_price is not None:
                        row["priced_meter_seconds"]+=seconds
                        row["priced_meter_kwh"]+=integrate(wa,wb)
                        row["meter_cost_sek"]+=integrate(wa,wb)*gross_price
                    if wa>=number(a["activity_threshold"]) and wb>=number(b["activity_threshold"]) and number(a["activity_threshold"])==number(b["activity_threshold"]):
                        row["estimated_active_seconds"]+=seconds
                if known_pair(a,b) and fan_running(a) is not None and fan_running(b) is not None:
                    row["fan_observed_seconds"]+=seconds
                    if fan_running(a) and fan_running(b): row["fan_seconds"]+=seconds
                if eligible:
                    for basis, values in row[mode].items():
                        x,y=ap[basis+"_w"],bp[basis+"_w"]
                        if x is None or y is None: continue
                        values["seconds"]+=seconds
                        values["thermal_kwh"]+=integrate(x,y)
                        values["electricity_kwh"]+=integrate(ap["watts"],bp["watts"])
                        if gross_price is not None:
                            values["priced_seconds"]+=seconds
                            values["priced_thermal_kwh"]+=integrate(x,y)
                            values["cost_sek"]+=integrate(ap["watts"],bp["watts"])*gross_price
                        if mode=="heat":
                            if "price" not in sa and "price" not in sb:
                                economy.add(row["economy"][basis],seconds,integrate(x,y),integrate(ap["watts"],bp["watts"]),sa,a["config"])
                            elif gross_price is not None:
                                economy.add(row["economy_gross"][basis],seconds,integrate(x,y),integrate(ap["watts"],bp["watts"]),dict(sa,price_sek_kwh=gross_price),a["config"])
            cursor=stop
    return {"start":start.isoformat(),"end":end.isoformat(),"view":view,"basis":"native_observed_only",
            "days":{day:_summarize(row) for day,row in days.items()},"total":_summarize(total),
            "invalid_rows":invalid,"conflicts":len(conflicts),"observed_start":observed_start,"observed_end":observed_end}

def filter_report(directory,target,reset_at,limit_hours,now):
    """Replay observed fan runtime since explicit native reset, no legacy baseline."""
    lo=reset_at if reset_at is not None else 0
    rows,conflicts,invalid=read_records(directory,target,max(0,lo-90),now.timestamp(),validate_thermal=False)
    seconds=coverage=0.0
    timeline=sorted(rows)
    for ta,tb in zip(timeline,timeline[1:]):
        if ta in conflicts or tb in conflicts or not known_pair(rows[ta],rows[tb]): continue
        a,b=fan_running(rows[ta]),fan_running(rows[tb])
        if a is None or b is None: continue
        duration=max(0,tb-max(ta,lo))
        coverage+=duration
        if a and b: seconds+=duration
    start=reset_at if reset_at is not None else min(timeline,default=None)
    pct=100*seconds/(limit_hours*3600)
    return {"seconds":seconds,"observed_seconds":coverage,"reset_at":reset_at,"since":start,
            "limit_hours":limit_hours,"percent":pct,"calendar_due":now.timestamp()-start>=14*86400 if start is not None else None,
            "status":"due" if pct>=100 else "warning" if pct>=80 else "ok" if coverage else "unknown",
            "invalid_rows":invalid,"conflicts":len(conflicts),"basis":"native_observed_fan_only"}
