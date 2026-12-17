"""Explicit, immutable local migration generations. No old sources are changed."""
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from .migration import scan, _safe_existing

HISTORY_PATTERNS = ("lyfco_12k_duo_telemetry*.csv", "lyfco_12k_duo_performance_v3_*.jsonl",
                    "lyfco_12k_duo_daily_*.json", "lyfco_12k_duo_field_v1_*.json",
                    "lyfco_12k_duo_recalculated*.json", "lyfco_12k_duo_replay*.json",
                    "lyfco_field_profile.json")


def _identity(path):
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def _paths(root, entity, legacy_history):
    paths = [root / ".storage" / ("climatecentral_scheduler." + entity.replace(".", "_") + ".json")]
    if legacy_history:
        paths.append(root / ".storage/climatecentral_history.milestones")
        directory = root / "packages/lyfco_12k_duo"
        _safe_existing(root, directory)
        paths.extend(p for pattern in HISTORY_PATTERNS for p in directory.glob(pattern))
    result = {}
    for path in sorted(set(paths)):
        _safe_existing(root, path)
        if path.exists():
            if not path.is_file():
                raise ValueError("Migration source is not a regular file")
            result[path.relative_to(root).as_posix()] = _identity(path)
    return result


def _copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as src, destination.open("xb") as dst:
        while chunk := src.read(1024 * 1024):
            digest.update(chunk)
            dst.write(chunk)
            size += len(chunk)
        dst.flush()
        os.fsync(dst.fileno())
    return {"bytes": size, "sha256": digest.hexdigest()}


def _verify(generation, manifest):
    if generation.is_symlink() or not generation.is_dir():
        raise ValueError("Unsafe staged generation")
    for relative, expected in manifest["files"].items():
        path = _safe_existing(generation, generation / relative)
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if path.stat().st_size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
            raise ValueError("Staged generation does not match manifest")


def capture_legacy_states(states):
    """Allowlisted snapshots, not the HA registry or credentials."""
    groups = {
        "input_select": ("airflow_model", "hose_mode"),
        "input_number": ("supply_low", "supply_high", "exhaust_low", "exhaust_high", "cool_supply_low",
                         "cool_supply_high", "cool_exhaust_low", "cool_exhaust_high", "cool_threshold",
                         "gas_efficiency", "gas_vent_loss", "filter_limit"),
        "input_boolean": ("monthly_csv",),
        "input_text": ("outdoor_entity", "rh_inlet_entity", "rh_outlet_entity", "rh_room_entity", "rh_outdoor_entity"),
        "sensor": ("telemetry", "net", "cycles", "defrost", "maintenance", "filter", "runtime_total",
                   "runtime_daily", "runtime_weekly", "runtime_monthly", "recalculated_history"),
    }
    result = {}
    for domain, suffixes in groups.items():
        for suffix in suffixes:
            entity = domain + ".climatecentral_lyfco_" + suffix
            state = states.get(entity)
            if state is None:
                continue
            record = {"state": state.state}
            if domain == "sensor":
                # Preserve only calculation payload and unit, not unrelated attributes.
                for field in ("data", "unit_of_measurement", "sample_timestamp", "sample_active"):
                    if field in state.attributes:
                        record[field] = state.attributes[field]
            result[entity] = record
    # Round-trip makes the captured state independent of underlying HA objects.
    return json.loads(json.dumps(result, allow_nan=False))


def stage(root, entry_id, entity, legacy_history, state_snapshot=None):
    """Explicit local snapshot; abort if active source files change during copying.

    This is not a cutover: scheduler commands stay owned by legacy until a
    separate, verified activation. Every generation is content-addressed.
    """
    root = Path(root).resolve()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", entry_id) or not re.fullmatch(r"climate\.[a-z0-9_]+", entity):
        raise ValueError("Invalid migration identity")
    if legacy_history and entity != "climate.lyfco_12k_duo":
        raise ValueError("Legacy history belongs to a different device")
    before = _paths(root, entity, legacy_history)
    if not before:
        raise ValueError("No matching legacy sources")
    dest = root / ".storage/climatecentral_migration" / entry_id
    _safe_existing(root, dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=dest) as work:
        temporary = Path(work) / "generation"
        temporary.mkdir()
        files = {path: _copy(root / path, temporary / path) for path in before}
        if state_snapshot is not None and legacy_history:
            content = json.dumps(state_snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            with (temporary / "legacy_state_snapshot.json").open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            files["legacy_state_snapshot.json"] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        if before != _paths(root, entity, legacy_history):
            raise ValueError("Legacy sources changed while staging; retry after writers are quiescent")
        snapshot = scan(temporary, entity, legacy_history)
        if any(snapshot[key] == "invalid" for key in ("scheduler_status", "milestones_status", "profile_status")):
            raise ValueError("Invalid legacy storage; original preserved")
        manifest = {"schema": 1, "entity": entity, "legacy_history": legacy_history,
                    "files": files, "scheduler_status": snapshot["scheduler_status"],
                    "milestones_status": snapshot["milestones_status"], "profile_status": snapshot["profile_status"]}
        payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        generation_id = hashlib.sha256(payload).hexdigest()
        final = dest / generation_id
        if final.exists() or final.is_symlink():
            _safe_existing(dest, final)
            manifest_path = _safe_existing(final, final / "manifest.json")
            if manifest_path.read_bytes() != payload:
                raise ValueError("Existing migration manifest mismatch")
            _verify(final, manifest)
        else:
            with (temporary / "manifest.json").open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            _verify(temporary, manifest)
            os.rename(temporary, final)
            directory = os.open(dest, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return {"generation": generation_id, "file_count": len(files), "bytes": sum(x["bytes"] for x in files.values()),
                "scheduler_status": manifest["scheduler_status"], "milestones_status": manifest["milestones_status"],
                "profile_status": manifest["profile_status"], "status": "staged_only", "control_enabled": False}


def latest_stage(root, entry_id, entity):
    """Report durable staged metadata after a restart; never arm control."""
    root = Path(root).resolve()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", entry_id):
        return None
    directory = root / ".storage/climatecentral_migration" / entry_id
    _safe_existing(root, directory)
    if not directory.is_dir():
        return None
    candidates = sorted((p for p in directory.iterdir() if re.fullmatch(r"[0-9a-f]{64}", p.name) and not p.is_symlink() and p.is_dir()), key=lambda p:p.stat().st_mtime_ns, reverse=True)
    for path in candidates:
        try:
            raw = _safe_existing(path, path / "manifest.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != path.name:
                continue
            manifest = json.loads(raw)
            if manifest.get("schema") != 1 or manifest.get("entity") != entity:
                continue
            return {"generation": path.name, "file_count": len(manifest["files"]),
                    "bytes": sum(x["bytes"] for x in manifest["files"].values()),
                    "scheduler_status": manifest["scheduler_status"], "milestones_status": manifest["milestones_status"],
                    "profile_status": manifest["profile_status"], "status": "staged_manifest_only", "control_enabled": False}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return None
