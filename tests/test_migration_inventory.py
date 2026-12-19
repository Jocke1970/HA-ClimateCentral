import json
import tempfile
import unittest
from pathlib import Path
from tools.migration_inventory import inventory


class MigrationInventory(unittest.TestCase):
    def test_inventory_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / '.storage/climatecentral_scheduler.climate_example.json'
            path.parent.mkdir()
            payload = json.dumps({'version': 1, 'data': {'timer': {'at': 42}}})
            path.write_text(payload)
            report = inventory(root)
            self.assertEqual(report['warnings'], [])
            self.assertEqual(len(report['files']), 1)
            self.assertEqual(path.read_text(), payload)
            self.assertNotIn('timer', json.dumps(report))

    def test_corruption_and_coexistence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for domain in ('climatecentral_scheduler', 'climatecentral'):
                path = root / 'custom_components' / domain / 'manifest.json'
                path.parent.mkdir(parents=True)
                path.write_text('{}')
            path = root / '.storage/climatecentral_history.milestones'
            path.parent.mkdir()
            path.write_text('broken')
            report = inventory(root)
            self.assertEqual(len(report['warnings']), 2)
            self.assertEqual(path.read_text(), 'broken')

    def test_symlink_is_not_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / '.storage/climatecentral_history.milestones'
            path.parent.mkdir()
            path.symlink_to('/nonexistent')
            report = inventory(root)
            self.assertEqual(report['files'], [])
            self.assertEqual(len(report['warnings']), 1)
