import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from automation.concerts import adaptive_cost_checkpoint as bridge
from automation.concerts import adaptive_result_journal as journal
from automation.concerts.intake_metrics import describe_venue
from automation.common.source_transport_observation import new_cost

NOW = datetime(2026, 12, 31, 11, tzinfo=timezone.utc)
SOURCES = {"schema": "grossesondes.concert.sourcelist.v1",
           "venues": [{"id": "a", "name": "Agenda A"}]}


class CostCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / bridge.INTAKE).mkdir(parents=True)
        self.target = self.root / bridge.CHECKPOINT
        self.metrics = self.root / bridge.METRICS
        cost = new_cost()
        cost["kinds"]["root"].update(logicalCalls=1, dispatches=2, elapsedMs=50)
        self.discovery = {"schema": "grossesondes.concert.discovery.v1",
                          "generatedAt": "2026-12-31T10:00:00Z", "scanSlot": 1,
                          "venueChecks": [{"venue": "Agenda A", "sourceId": "a",
                                           "transportObservation": cost}]}
        self.report = {"schema": "grossesondes.concert.intake.metrics.v1",
                       "generatedAt": "2026-12-31T10:30:00Z",
                       "venueObservationAt": self.discovery["generatedAt"],
                       "venueScanSlot": 1,
                       "venueSources": [describe_venue(self.discovery["venueChecks"][0])]}
        self.write()

    def write(self):
        self.metrics.write_text(json.dumps(self.report))

    def capture(self):
        return bridge.capture(self.root, self.discovery, SOURCES, NOW)

    def test_exact_cost_and_replay(self):
        self.assertTrue(self.capture())
        prior = self.target.read_bytes()
        self.assertTrue(self.capture())
        self.assertEqual(self.target.read_bytes(), prior)
        summary = journal.summarize(bridge.read(self.target))
        self.assertEqual(summary["sources"]["a"]["dispatches"], 2)
        self.assertEqual(summary["retainedMeasuredAttempts"], 1)
        self.assertEqual(summary["uniqueEventsEverObserved"], 0)
        self.assertIsNone(summary["sourceRewards"])
        self.assertFalse(summary["publicationAllowed"])

    def test_failures_preserve_checkpoint(self):
        self.capture()
        before = self.target.read_bytes()
        original = copy.deepcopy(self.report)
        for key, value in (("venueScanSlot", True), ("venueScanSlot", 2),
                           ("venueObservationAt", "2026-12-31T09:00:00Z"),
                           ("generatedAt", "2026-12-31T12:00:00Z"),
                           ("venueSources", [])):
            with self.subTest(key=key, value=value):
                self.report = {**original, key: value}
                self.write()
                with self.assertRaises(ValueError):
                    self.capture()
                self.assertEqual(self.target.read_bytes(), before)

    def test_no_measurement_no_empty_journal(self):
        self.discovery["venueChecks"][0].pop("transportObservation")
        self.report["venueSources"] = [describe_venue(self.discovery["venueChecks"][0])]
        self.write()
        self.assertFalse(self.capture())
        self.assertFalse(self.target.exists())

    def test_missing_metrics(self):
        self.metrics.unlink()
        with self.assertRaises(OSError):
            self.capture()
        self.assertFalse(self.target.exists())

    def test_symlink_checkpoint_or_lock_rejected(self):
        outside = self.root / "other.json"
        outside.write_text("untouched")
        for path in (self.target, Path(str(self.target) + ".lock")):
            path.symlink_to(outside)
            with self.assertRaises(ValueError):
                self.capture()
            self.assertEqual(outside.read_text(), "untouched")
            path.unlink()

    def test_natural_workflow_private_only(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/"
                    "grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        self.assertEqual(workflow.count("python -m automation.concerts.adaptive_cost_checkpoint"), 1)
        self.assertIn('archivage poursuivi."\n          else\n            if ! (cd public', workflow)
        self.assertIn("--private-checkout ../confidential", workflow)
        self.assertIn('git add --sparse -- automation/concerts/intake/adaptive-result-journal.json', workflow)
        self.assertNotIn('git add --sparse -- automation/concerts/intake/adaptive-result-journal.json.lock', workflow)
        self.assertIn("working-directory: confidential", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)


if __name__ == "__main__":
    unittest.main()
