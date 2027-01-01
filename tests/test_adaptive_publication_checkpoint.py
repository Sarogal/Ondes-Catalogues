import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from automation.concerts import adaptive_publication_checkpoint as bridge
from automation.concerts import adaptive_result_journal as journal
import test_adaptive_source_results as fixtures

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
REV = "a" * 40
LATER = "b" * 40


class PublicationCheckpointTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.SourceResultsTests()
        fixture.setUp()
        self.f = fixture
        self.f.sources["venues"][0]["name"] = "Source"
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / bridge.INTAKE).mkdir(parents=True)
        self.queue = self.root / bridge.QUEUE
        self.target = self.root / bridge.CHECKPOINT
        self.empty = {"schema": "grossesondes.concert.approvals.v1", "approvals": []}
        self.write(bridge.LEDGER, self.empty)
        self.write(bridge.REGISTRY, self.f.review_registry)
        self.no_review = {"newApprovals": [], "results": []}

    def write(self, rel, data):
        (self.root / rel).write_text(json.dumps(data))

    def capture(self, review=None, preview=None, review_baseline=None, public=None, rev=REV, now=NOW):
        return bridge.capture(self.root, self.f.review if review is None else review,
                              self.f.ledger if preview is None else preview,
                              self.f.baseline if review_baseline is None else review_baseline,
                              self.f.baseline if public is None else public,
                              self.f.sources, rev, now)

    def follow(self, public=None, rev=LATER, now=NOW + timedelta(days=1)):
        return self.capture(review=self.no_review, preview=self.empty,
                            public=self.f.current if public is None else public, rev=rev, now=now)

    def test_preview_not_credit_then_later_exact_delta(self):
        self.assertEqual(self.capture(), 0)
        self.assertEqual(len(bridge.read(self.queue)["pending"]), 1)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.follow(), 0)  # catalogue alone, no committed proof
        self.write(bridge.LEDGER, self.f.ledger)
        self.assertEqual(self.follow(public=self.f.baseline), 0)
        self.assertEqual(self.follow(rev=REV), 0)
        self.assertEqual(self.follow(), 1)
        self.assertEqual(bridge.read(self.queue)["pending"], [])
        summary = journal.summarize(bridge.read(self.target))
        self.assertEqual(summary["uniqueEventsEverObserved"], 1)
        self.assertEqual(summary["sources"]["source"]["historicalUniqueDeploymentObservations"], 0)
        self.assertIsNone(summary["sourceRewards"])
        self.assertEqual(self.follow(), 0)

    def test_preexisting_in_either_baseline(self):
        self.assertEqual(self.capture(public=self.f.current), 0)
        self.assertEqual(self.capture(review_baseline=self.f.current), 0)
        self.assertFalse(self.queue.exists())

    def test_preexisting_committed_approval(self):
        self.write(bridge.LEDGER, self.f.ledger)
        self.capture()
        self.assertFalse(self.queue.exists())

    def test_changed_approval_or_revoked_candidate(self):
        self.capture()
        changed = copy.deepcopy(self.f.ledger)
        changed["approvals"][0]["reviewedBy"] = "other"
        self.write(bridge.LEDGER, changed)
        self.assertEqual(self.follow(), 0)
        self.write(bridge.LEDGER, self.f.ledger)
        self.f.review_registry["items"]["candidate"]["status"] = "rejected"
        self.write(bridge.REGISTRY, self.f.review_registry)
        self.assertEqual(self.follow(), 0)
        self.assertFalse(self.target.exists())

    def test_failed_journal_preserves_queue(self):
        self.capture()
        before = self.queue.read_bytes()
        self.write(bridge.LEDGER, self.f.ledger)
        with patch.object(journal, "update_private", side_effect=ValueError("conflict")):
            with self.assertRaises(ValueError):
                self.follow()
        self.assertEqual(self.queue.read_bytes(), before)

    def test_replay_does_not_replace_baseline(self):
        self.capture()
        before = self.queue.read_bytes()
        self.capture(rev="c"*40, now=NOW + timedelta(hours=1))
        self.assertEqual(self.queue.read_bytes(), before)

    def test_missing_receipt_not_queued(self):
        self.f.review["results"][0].pop("sourceProposalReceipt")
        self.capture()
        self.assertFalse(self.queue.exists())

    def test_expired_unknown_is_not_zero_result(self):
        self.capture()
        self.follow(now=NOW + timedelta(days=91))
        self.assertEqual(bridge.read(self.queue)["pending"], [])
        self.assertFalse(self.target.exists())

    def test_private_workflow_uses_exact_review_baseline_and_clean_snapshots(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/"
                    "grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        self.assertEqual(workflow.count("python -m automation.concerts.adaptive_publication_checkpoint"), 1)
        self.assertIn('--adaptive-baseline-out "$RUNNER_TEMP/concerts-adaptive-review-baseline.json"', workflow)
        self.assertIn('git -C confidential diff --quiet HEAD -- automation/concerts/approved.json', workflow)
        self.assertIn('git -C public diff --quiet HEAD -- docs/grossesondes/concerts.json', workflow)
        self.assertIn('git add --sparse -- automation/concerts/intake/adaptive-pending-publications.json', workflow)


if __name__ == "__main__":
    unittest.main()
