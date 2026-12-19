"""Read-only, explicitly partitioned legacy/native economics migration.

The legacy CSV price basis is not guaranteed gross. Never sum it with the
new gross price costs or reinterpret captured model snapshots.
"""
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from .migration import _safe_existing
from .staging import _verify
from .history_engine import calculate
from .native import aggregate, native_directory


def history_settings(options):
    generation=options.get("history_generation")
    cutover=options.get("history_cutover")
    if not generation and not cutover:
        return None
    if not isinstance(generation,str) or not re.fullmatch(r"[a-f0-9]{64}",generation):
        raise ValueError("Select verified history generation")
    try:
        stamp=dt.datetime.fromisoformat(cutover)
        if stamp.tzinfo is None or stamp.timestamp()<0:
            raise ValueError("Cutover requires offset and valid timestamp")
    except (TypeError,ValueError,OverflowError) as err:
        raise ValueError("Cutover requires ISO timestamp with offset") from err
    return generation,stamp.timestamp()


def verified_history(root,entry_id,target,generation):
    root=Path(root).resolve()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",entry_id) or not re.fullmatch(r"[a-f0-9]{64}",generation):
        raise ValueError("Invalid history identity")
    path=_safe_existing(root,root/".storage/climatecentral_migration"/entry_id/generation)
    raw=_safe_existing(path,path/"manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=generation:
        raise ValueError("Migration manifest checksum mismatch")
    manifest=json.loads(raw)
    if manifest.get("schema")!=1 or manifest.get("entity")!=target or target!="climate.lyfco_12k_duo" or not manifest.get("legacy_history"):
        raise ValueError("Invalid legacy history identity")
    _verify(path,manifest)
    directory=_safe_existing(path,path/"packages/lyfco_12k_duo")
    files=set(manifest["files"])
    csvs=list(directory.glob("lyfco_12k_duo_telemetry*.csv"))
    if not csvs or any(p.relative_to(path).as_posix() not in files for p in csvs):
        raise ValueError("Missing or unverified telemetry files")
    profile=directory/"lyfco_field_profile.json"
    if profile.exists() and profile.relative_to(path).as_posix() not in files:
        raise ValueError("Unverified field profile")
    return directory


def partition(legacy,native,cutover):
    """Both inputs are clipped before aggregation; no overlap or inferred fill."""
    days={}
    for day,old in legacy["days"].items():
        new=native["days"][day]
        days[day]=segment(old,new,(legacy.get("field") or {}).get("days",{}).get(day))
    return {"start":legacy["start"],"end":legacy["end"],"cutover":cutover,
            "days":days,"total":segment(legacy["total"],native["total"],(legacy.get("field") or {}).get("total"))}


def segment(old,new,field=None):
    return {"electricity_kwh":old["electricity"]+new["electricity_kwh"],
            "observed_seconds":old["electric_seconds"]+new["meter_seconds"],
            "legacy":{"electricity_kwh":old["electricity"],"cost_sek":old["cost"] if old["cost_seconds"] else None,
                      "matched_seconds":old["cost_seconds"],"basis":"legacy_recorded_price",
                      "heat_original":{"cost_sek":old["heat_cost"] if old["heat_matched_seconds"] else None,
                                       "direct_saving":old["direct_saving"],"gas_saving":old["gas_saving"]},
                      "field_scenarios":field},
            "native":{"electricity_kwh":new["electricity_kwh"],"cost_sek":new["meter_cost_sek"],
                      "matched_kwh":new["priced_meter_kwh"],"matched_seconds":new["priced_meter_seconds"],
                      "basis":"variable_gross_observed","heat":new["heat"],"cool":new["cool"],
                      "heat_comparison":new["economy_gross"],
                      "legacy_native_heat_comparison":new["economy"]},
            "combined_cost_sek":None}


def linked_report(root,entry_id,target,options,zone,now):
    settings=history_settings(options)
    if settings is None:
        return {"status":"not_linked"}
    generation,cutover=settings
    if cutover>now.timestamp():
        raise ValueError("Cutover is in the future")
    legacy_dir=verified_history(root,entry_id,target,generation)
    native_dir=native_directory(root,entry_id)
    anchor=now.astimezone(zone).date()
    periods={}
    for view in ("week","month"):
        old=calculate(legacy_dir,anchor,view,zone,now,before=cutover)
        new=aggregate(native_dir,target,anchor,view,zone,now,after=cutover)
        periods[view]=partition(old,new,cutover)
    return {"status":"linked","generation":generation,"cutover":cutover,"periods":periods,
            "basis":"disjoint_sources_no_combined_cost","generated_at":now.timestamp()}
