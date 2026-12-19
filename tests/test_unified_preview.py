"""Read-only migration and pure engine parity; no HA Core required."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from custom_components.climatecentral.migration import scan
from custom_components.climatecentral.preview import scheduler_preview, performance_preview
from custom_components.climatecentral.performance_engine import calculate

ROOT = Path(__file__).resolve().parents[1]
ZONE = ZoneInfo("Europe/Stockholm")
ENTITY = "climate.lyfco_12k_duo"
NOW = dt.datetime(2026, 12, 16, 20, tzinfo=dt.timezone.utc)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "data": data}), encoding="utf-8")


def state(value, **attrs):
    return SimpleNamespace(state=value, attributes=attrs)


class UnifiedPreview(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.timer_file = self.root / ".storage/climatecentral_scheduler.climate_lyfco_12k_duo.json"
        self.milestone_file = self.root / ".storage/climatecentral_history.milestones"
        self.timer = {"id": "timer", "at": NOW.timestamp()-10, "command": {"mode": "heat"}}
        self.rule = {"id": "rule", "time": "21:00", "days": [2], "enabled": True, "created": 0, "last_day": "2026-12-16", "command": {"mode": "off"}}
        self.schedule = {"timer": self.timer, "rules": [self.rule], "schedule_enabled": True, "last": {"status": "reserved"}, "history": []}
        write(self.timer_file, self.schedule)
        write(self.milestone_file, {"items": [{"id": "m1", "title": "Test", "date": "2026-12-15", "time": "21:00", "category": "hardware"}], "dev3_seeded": True})

    def test_expired_timer_and_reserved_execution_never_changed(self):
        before = {p: p.read_bytes() for p in (self.timer_file, self.milestone_file)}
        for _ in range(2):
            snapshot = scan(self.root, ENTITY, True)
            self.assertEqual(snapshot["scheduler_status"], "valid")
            self.assertEqual(snapshot["milestones_status"], "valid")
            result = scheduler_preview(snapshot, ENTITY, NOW.timestamp(), ZONE)
            self.assertFalse(result["ready"])
            self.assertEqual(result["timer"], self.timer)
            self.assertEqual(result["remaining"], 0)
            self.assertEqual(result["last"]["status"], "reserved")
            self.assertEqual(result["rules"][0]["last_day"], "2026-12-16")
            self.assertGreater(result["next"]["at"], NOW.timestamp()+86400)
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(set(self.root.rglob('*')), set(before) | {self.root / '.storage'})

    def test_corruption_and_duplicate_id_are_not_repaired(self):
        self.schedule["rules"].append(self.rule)
        write(self.timer_file, self.schedule)
        before = self.timer_file.read_bytes()
        self.assertEqual(scan(self.root, ENTITY, True)["scheduler_status"], "invalid")
        self.assertEqual(self.timer_file.read_bytes(), before)
        self.timer_file.write_text('{broken')
        self.assertIsNone(scan(self.root, ENTITY, True)["scheduler"])
        self.assertEqual(self.timer_file.read_text(), '{broken')

    def test_separate_device_does_not_read_lyfco_history(self):
        result = scan(self.root, 'climate.other', True)
        self.assertEqual(result['scheduler_status'], 'missing')
        self.assertEqual(result['milestones_status'], 'not_selected')
        self.assertEqual(result['profile_status'], 'not_selected')
        self.assertEqual(scan(self.root, ENTITY, False)['milestones'], [])

    def test_symlink_is_rejected(self):
        self.timer_file.unlink()
        self.timer_file.symlink_to(self.milestone_file)
        self.assertEqual(scan(self.root, ENTITY, True)['scheduler_status'], 'invalid')

    def test_missing_and_invalid_profile(self):
        self.assertEqual(scan(self.root, ENTITY, True)['profile_status'], 'missing')
        path = self.root / 'packages/lyfco_12k_duo/lyfco_field_profile.json'
        path.parent.mkdir(parents=True)
        path.write_text('{}')
        result = scan(self.root, ENTITY, True)
        self.assertEqual(result['profile_status'], 'invalid')
        self.assertEqual(path.read_text(), '{}')
        path.write_text('[]')
        self.assertEqual(scan(self.root, ENTITY, True)['profile_status'], 'invalid')
        self.assertEqual(path.read_text(), '[]')

    def test_live_performance_gated_on_selected_target_and_fresh_fault(self):
        sample = dict(ts=NOW.timestamp(), mode='heat', fan='low', watts=1000, inlet=20, outlet=40, room=20, outdoor=0, model='assumed', fault='off', action='heating', boot=False, config_ready=True, source_fresh=True)
        states = {ENTITY: state('heat',fan_mode='low'), 'binary_sensor.test_fault': state('off'),
                  'sensor.test_telemetry': state('ok', data={'sample':sample}), 'input_select.climatecentral_lyfco_hose_mode': state('single_hose'),
                  'input_number.climatecentral_lyfco_exhaust_low': state('230'), 'input_number.climatecentral_lyfco_exhaust_high': state('340')}
        config = dict(entity=ENTITY, fault_entity='binary_sensor.test_fault', telemetry_entity='sensor.test_telemetry', legacy_history=True)
        status, result = performance_preview(states, config, None, NOW)
        expected = calculate(sample, dict(hose='single_hose',heat_exhaust={'low':230,'high':340}))
        self.assertEqual(status, 'ready')
        self.assertEqual(result['gross_sensible_ratio'], expected['gross_sensible_ratio'])
        self.assertEqual(result['net_sensible_ratio'], expected['net_sensible_ratio'])
        states['binary_sensor.test_fault'] = state('on')
        self.assertEqual(performance_preview(states, config, None, NOW)[0], 'invalid_sample')
        self.assertEqual(performance_preview(states, config, None, NOW+dt.timedelta(seconds=151))[0], 'stale')
        self.assertEqual(performance_preview(states, {**config,'entity':'climate.other'}, None, NOW), ('not_selected',None))

    def test_bundled_engines_and_card_match_legacy_baseline(self):
        component = ROOT / 'custom_components/climatecentral'
        for name, old in [('schedule_engine.py','climatecentral_scheduler'),('history_engine.py','climatecentral_history'),('performance_engine.py','climatecentral_performance')]:
            baseline=(ROOT/'legacy/custom_components'/old/'engine.py').read_bytes()
            if name=="history_engine.py":
                baseline=baseline.replace(b"zone, now=None):",b"zone, now=None, before=None):").replace(
                    b"        cursor=ta\n        while cursor<tb:",b"        cursor=ta\n        interval_end=min(tb,before) if before is not None else tb\n        while cursor<interval_end:").replace(
                    b"stop=min(tb,midnight); duration=stop-cursor",b"stop=min(interval_end,midnight); duration=stop-cursor")
            self.assertEqual((component/name).read_bytes(),baseline)
        self.assertEqual((component/'frontend/climatecentral-card.js').read_bytes(), (ROOT/'www/lyfco_12k_duo/climatecentral-card.js').read_bytes())
        self.assertTrue(json.loads((component/'manifest.json').read_text())['config_flow'])
        self.assertEqual(json.loads((component/'strings.json').read_text()), json.loads((component/'translations/en.json').read_text()))
