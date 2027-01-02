"""Integrated private pilot with synthetic provider responses only."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_ptitesondes_datatourisme_place_research_handoff import poi, public
import test_ptitesondes_private_teaching_farm_rotation as farm_fixture
from ptitesondes_private_teaching_farm_pilot import pilot, write_bundle
from ptitesondes_private_teaching_farm_rotation import research_batch

DAY = date(2027, 1, 2)


class FarmPilotTests(unittest.TestCase):
    def setUp(self):
        self.fixture = farm_fixture.FarmRotationTests()
        self.fixture.setUp()
        self.requests = []

    def fetch(self, page):
        self.requests.append(page)
        return {"objects": [poi()], "meta": {"page": page, "page_size": 20,
                    "total": 1, "total_pages": 1}}

    def rotate(self, *args, **kwargs):
        return research_batch(*args, **kwargs, osm_fetch=self.fixture.osm,
                              page_read=self.fixture.page, admin_fetch=self.fixture.admin)

    def cycle(self, previous=None, **options):
        kwargs = dict(execute_live=True, fetch=self.fetch, rotator=self.rotate)
        kwargs.update(options)
        return pilot(previous, public(), kwargs.pop("today", DAY), **kwargs)

    def test_dry_run_no_network(self):
        bundle, result = self.cycle(execute_live=False)
        self.assertIsNone(bundle)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.fixture.calls, [])
        self.assertFalse(result["publication_ready"])

    def test_real_chain_synthetic_and_next_day(self):
        bundle, result = self.cycle()
        self.assertEqual(result["discovery"]["new_identities"], 1)
        self.assertEqual(result["qualification"]["latest_positive"], 1)
        self.assertEqual(bundle["memory"]["sequence"], 1)
        self.assertEqual(bundle["checkpoint"]["serial"], 1)
        before = deepcopy(bundle)
        next_bundle, result = self.cycle(bundle, today=date(2027, 1, 3))
        self.assertEqual(next_bundle["memory"]["sequence"], 2)
        self.assertEqual(next_bundle["checkpoint"]["serial"], 2)
        self.assertEqual(result["discovery"]["new_identities"], 0)
        self.assertEqual(bundle, before)
        self.assertNotIn("Ferme", json.dumps(result))

    def test_failure_after_discovery_never_returns_partial_bundle(self):
        bundle, _ = self.cycle()
        before = deepcopy(bundle)
        with self.assertRaises(RuntimeError):
            self.cycle(bundle, rotator=lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
        self.assertEqual(bundle, before)

    def test_mismatched_component_revision_refused_before_network(self):
        bundle, _ = self.cycle()
        bundle["checkpoint"]["serial"] += 1
        self.requests.clear()
        with self.assertRaises(ValueError):
            self.cycle(bundle)
        self.assertEqual(self.requests, [])

    def test_source_failure_prevents_qualification(self):
        def bad(page):
            raise ValueError("unavailable")
        with self.assertRaises(ValueError):
            self.cycle(fetch=bad)
        self.assertEqual(self.fixture.calls, [])

    def test_atomic_output_and_recovery(self):
        bundle, _ = self.cycle()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bundle.json"
            write_bundle(path, bundle)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            raw = path.read_bytes()
            with patch("ptitesondes_private_teaching_farm_pilot.os.replace",
                       side_effect=OSError("interrupted")):
                with self.assertRaises(OSError):
                    write_bundle(path, bundle)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_workflow_is_manual_and_private_only(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/"
                    "ptitesondes-private-teaching-farm-pilot.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("  schedule:", workflow)
        self.assertNotIn("  push:", workflow)
        self.assertIn("default: preview", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("push origin HEAD:automation/ptitesondes-intake", workflow)
        self.assertNotIn("push --force", workflow)
        self.assertNotIn("upload-artifact", workflow)

    def test_public_output_rejected(self):
        bundle, _ = self.cycle()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bundle.json"
            Path(directory).chmod(0o755)
            with self.assertRaises(ValueError):
                write_bundle(path, bundle)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
