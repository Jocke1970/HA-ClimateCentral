"""Read and validate legacy stores without migrating, repairing or writing them.

The preview keeps absolute timer deadlines and rule occurrence markers intact.
No imported timer can execute; only the legacy scheduler owns control in dev4.
"""
import datetime as dt
import json
import re
from math import isfinite
from pathlib import Path
from .history_engine import read_profile
from .schedule_engine import command, rule_fields


def _mapping(value):
    if not isinstance(value, dict):
        raise ValueError("expected object")
    return value


def _stamp(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError("invalid timestamp")
    return value


def _id(value):
    if not isinstance(value, str) or not value:
        raise ValueError("invalid id")
    return value


def _command(value):
    value = _mapping(value)
    command(value["mode"], value.get("temperature"), value.get("fan"), value.get("preset"))


def validate_scheduler(data):
    data = _mapping(data)
    if type(data["schedule_enabled"]) is not bool or not isinstance(data["rules"], list):
        raise ValueError("invalid scheduler")
    ids = set()
    for rule in data["rules"]:
        rule = _mapping(rule)
        rid = _id(rule["id"])
        if rid in ids or type(rule["enabled"]) is not bool:
            raise ValueError("invalid or duplicate rule")
        ids.add(rid)
        rule_fields(rule["time"], rule["days"], rule["enabled"])
        _stamp(rule["created"])
        _command(rule["command"])
        last_day = rule.get("last_day", "")
        if not isinstance(last_day, str):
            raise ValueError("invalid occurrence marker")
        if last_day:
            dt.date.fromisoformat(last_day)
    if data["timer"] is not None:
        timer = _mapping(data["timer"])
        _id(timer["id"])
        _stamp(timer["at"])
        _command(timer["command"])
    if not isinstance(data.get("history", []), list):
        raise ValueError("invalid execution history")
    if data.get("last") is not None:
        _mapping(data["last"])
    return data


def validate_milestones(data):
    items = _mapping(data)["items"]
    if not isinstance(items, list):
        raise ValueError("invalid milestones")
    ids = set()
    for item in items:
        item = _mapping(item)
        mid = _id(item["id"])
        if mid in ids or not isinstance(item["title"], str) or not item["title"].strip():
            raise ValueError("invalid milestone")
        ids.add(mid)
        dt.date.fromisoformat(item["date"])
        if item.get("time") is not None:
            if dt.time.fromisoformat(item["time"]).strftime("%H:%M") != item["time"]:
                raise ValueError("invalid milestone time")
        if item["category"] not in ("hardware", "calibration", "maintenance", "software", "note"):
            raise ValueError("invalid milestone category")
    return items


def _safe_existing(root, path):
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError("unsafe source path")
    return path


def _store(root, path, validator):
    try:
        path = _safe_existing(root, path)
        if not path.exists():
            return "missing", None
        def invalid_constant(value):
            raise ValueError("invalid JSON constant")
        wrapper = _mapping(json.loads(path.read_text(encoding="utf-8"), parse_constant=invalid_constant))
        if type(wrapper["version"]) is not int or wrapper["version"] != 1:
            raise ValueError("unsupported version")
        return "valid", validator(wrapper["data"])
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError):
        return "invalid", None


def scan(root, entity, legacy_history):
    """Return source data + availability status. No writes, no automatic seeds."""
    root = Path(root).resolve()
    if not isinstance(entity, str) or not re.fullmatch(r"climate\.[a-z0-9_]+", entity):
        raise ValueError("invalid entity id")
    status, scheduler = _store(root, root / ".storage" / f"climatecentral_scheduler.{entity.replace('.', '_')}.json", validate_scheduler)
    result = {"scheduler_status": status, "scheduler": scheduler, "milestones_status": "not_selected", "milestones": [], "profile_status": "not_selected", "profile": None, "telemetry_files": 0, "archive_files": 0}
    if not legacy_history or entity != "climate.lyfco_12k_duo":
        return result
    ms_status, milestones = _store(root, root / ".storage" / "climatecentral_history.milestones", validate_milestones)
    result.update(milestones_status=ms_status, milestones=milestones or [])
    directory = root / "packages" / "lyfco_12k_duo"
    try:
        _safe_existing(root, directory)
        profile_path = _safe_existing(root, directory / "lyfco_field_profile.json")
        profile = read_profile(directory) if profile_path.exists() else None
        result.update(profile_status="valid" if profile else "missing", profile=profile)
        for pattern, key in (("lyfco_12k_duo_telemetry*.csv", "telemetry_files"), ("lyfco_12k_duo_daily_*.json", "archive_files"), ("lyfco_12k_duo_field_v1_*.json", "archive_files")):
            result[key] += sum(1 for path in directory.glob(pattern) if _safe_existing(root, path).is_file())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RuntimeError):
        result.update(profile_status="invalid", profile=None)
    return result
