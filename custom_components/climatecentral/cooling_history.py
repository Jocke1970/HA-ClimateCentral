"""Recalculate matched historical EER using recorded per-sample calibration.
Original CSV/JSONL and historical results are not overwritten.
"""
import datetime as dt
import json
from pathlib import Path
from .history_engine import bounds
from .performance_engine import calculate, number

BASES = ("gross_sensible", "net_sensible", "gross_total", "net_total")


def bucket():
    return {name: {"seconds": 0.0, "cooling_kwh": 0.0, "electricity_kwh": 0.0} for name in BASES}


def summarize(data):
    return {key: dict(value, eer=value["cooling_kwh"]/value["electricity_kwh"] if value["electricity_kwh"] > 0 else None)
            for key, value in data.items()}


def _sample(record):
    if not isinstance(record, dict) or record.get("schema") != 3:
        raise ValueError("Unsupported record")
    stamp = dt.datetime.fromisoformat(record["timestamp"])
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    ts = stamp.timestamp()
    sample, cfg = record["sample"], record["config"]
    raw_ts = number(sample.get("ts"))
    if raw_ts is None or abs(ts - raw_ts) > 1:
        raise ValueError("Timestamp mismatch")
    # Configuration inputs, not recorded computed outputs.
    result = calculate(sample, cfg)
    identity = {key: cfg.get(key) for key in ("cool_supply", "cool_exhaust", "cool_threshold", "hose")}
    return ts, (result, identity)


def aggregate(directory, anchor, view, zone, now=None):
    start, end = bounds(anchor, view)
    now = now or dt.datetime.now(dt.timezone.utc)
    lo = dt.datetime.combine(start, dt.time(), zone).timestamp()
    hi = dt.datetime.combine(end, dt.time(), zone).timestamp()
    months = {(start-dt.timedelta(days=1)).strftime("%Y-%m"), start.strftime("%Y-%m"), end.strftime("%Y-%m")}
    days = {(start+dt.timedelta(days=i)).isoformat(): bucket() for i in range((end-start).days)}
    diagnostics = {"invalid_rows": 0, "duplicates": 0, "conflicts": 0, "skipped_intervals": 0, "files": 0}
    samples = {}
    conflicts = set()
    for path in sorted(Path(directory).glob("lyfco_12k_duo_performance_v3_*.jsonl")):
        if path.stem[-7:] not in months:
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError("Unsafe cooling history source")
        diagnostics["files"] += 1
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    ts, sample = _sample(json.loads(line))
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                    diagnostics["invalid_rows"] += 1
                    continue
                if not lo-90 <= ts <= min(now.timestamp(), hi+90):
                    continue
                if ts in samples:
                    diagnostics["duplicates"] += 1
                    if samples[ts] != sample:
                        conflicts.add(ts)
                    continue
                samples[ts] = sample
    diagnostics["conflicts"] = len(conflicts)
    timeline = sorted(samples)
    for ta, tb in zip(timeline, timeline[1:]):
        a, ka = samples[ta]
        b, kb = samples[tb]
        if (ta in conflicts or tb in conflicts or not 0 < tb-ta <= 90
            or a["mode"] != "cool" or b["mode"] != "cool" or a["reason"] != "ready" or b["reason"] != "ready"
            or a["fan"] != b["fan"] or ka != kb):
            diagnostics["skipped_intervals"] += 1
            continue
        cursor, limit = max(ta, lo), min(tb, hi)
        while cursor < limit:
            day = dt.datetime.fromtimestamp(cursor, zone).date()
            stop = min(limit, dt.datetime.combine(day+dt.timedelta(days=1), dt.time(), zone).timestamp())
            seconds = stop-cursor
            if seconds <= 0:
                break
            def integrate(x, y):
                left = x + (y-x)*(cursor-ta)/(tb-ta)
                right = x + (y-x)*(stop-ta)/(tb-ta)
                return (left+right)*seconds/7200000
            values = days[day.isoformat()]
            for basis in BASES:
                x, y = a[basis+"_w"], b[basis+"_w"]
                if x is None or y is None:
                    continue
                out = values[basis]
                out["seconds"] += seconds
                out["cooling_kwh"] += integrate(x, y)
                out["electricity_kwh"] += integrate(a["watts"], b["watts"])
            cursor = stop
    total = bucket()
    for row in days.values():
        for basis in BASES:
            for key, value in row[basis].items():
                total[basis][key] += value
    return {"start": start.isoformat(), "end": end.isoformat(), "view": view,
            "basis": "recorded_calibration_matched_active_cooling", "unit": "W/W",
            "days": {day: summarize(row) for day, row in days.items()}, "total": summarize(total), "diagnostics": diagnostics}
