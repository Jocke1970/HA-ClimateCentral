"""Verify what is available after copying only the HACS integration directory."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from custom_components.climatecentral.const import CARD_URL, DOMAIN, LEGACY_DOMAINS, VERSION

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / DOMAIN


class PackageTests(unittest.TestCase):
    def test_single_domain_and_metadata(self):
        dirs = {p.name for p in COMPONENT.parent.iterdir() if p.is_dir() and p.name != "__pycache__"}
        self.assertEqual(dirs, {DOMAIN})
        hacs = json.loads((ROOT / "hacs.json").read_text())
        self.assertFalse(hacs.get("content_in_root"))
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        self.assertEqual(manifest["name"], hacs["name"])
        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertEqual(manifest["version"], VERSION)
        for key in ("documentation", "issue_tracker", "codeowners", "config_flow"):
            self.assertTrue(manifest[key])
        self.assertEqual(CARD_URL, f"/{DOMAIN}/frontend/climatecentral-card.js?v={VERSION}")
        card = (COMPONENT / "frontend/climatecentral-card.js").read_text()
        self.assertIn(VERSION.replace(".dev", "-dev"), card.splitlines()[0])
        for domain in LEGACY_DOMAINS:
            path = ROOT / "legacy/custom_components" / domain / "manifest.json"
            self.assertEqual(json.loads(path.read_text())["domain"], domain)
        for suffix, size in (("", 256), ("@2x", 512)):
            png = (COMPONENT / "brand" / f"icon{suffix}.png").read_bytes()
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", png[16:24]), (size, size))

    def test_isolated_mock_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(COMPONENT, root / "custom_components" / DOMAIN,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            shutil.copyfile(ROOT / "tests/test_unified_entry.py", root / "test_entry.py")
            result = subprocess.run([sys.executable, "-m", "unittest", "test_entry"], cwd=root,
                                    env={k:v for k,v in os.environ.items() if k != "PYTHONPATH"},
                                    capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
