"""Real Git planning inputs; simulated signed download and refresh boundary."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_common_cycle_preview as cycle
import test_music_wikidata_first_batch_controller as fixtures

NOW = fixtures.NOW


class RenewableCyclePreviewTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)/"bundle"
        self.keys = Path(temp.name)/"keys"
        self.folder.mkdir()
        self.keys.mkdir()
        self.base = self.f.base

    def execute(self, *, now=NOW, archive=True):
        return cycle.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                         clock=lambda:now,archive_dir=self.folder if archive else None,
                         keyring=self.keys if archive else None)

    def metadata(self):
        day = cycle.preview.store.pilot.scheduler.day_for(NOW)
        return {"snapshot":day.strftime("%Y%m%d")+"-001001",
                "archiveDate":day.isoformat(),"sourceSha256":self.f.sha,
                "archiveAuthenticated":True,"eventPublicationAllowed":False}

    def scanned(self, changed):
        return {"mode":"preview","historyWritten":False,
                "eventPublicationAllowed":False,"changedFiles":changed}

    def assert_unchanged(self):
        self.assertEqual(cycle.recovery.remote.remote_head(self.f.repo),self.base)
        self.assertEqual(cycle.recovery.remote.remote_head(self.f.public),self.f.public_base)

    def reserve(self):
        receipt = cycle.recovery.remote.acquire(self.f.repo,self.base,"discovery",
                                                now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        self.base = cycle.recovery.remote.remote_head(self.f.repo)

    def test_memory_only_rehearsal_never_downloads(self):
        with patch.object(cycle.bundle,"fetch") as fetch, patch.object(cycle.refresh,"run") as scan:
            result = self.execute(archive=False)
            fetch.assert_not_called()
            scan.assert_not_called()
        self.assertIn(result["status"],("would_select","not_due"))
        self.assertFalse(result["archiveAuthenticated"])
        self.assertFalse(result["networkQualificationAllowed"])
        self.assert_unchanged()

    def test_active_and_expired_reservations_take_priority(self):
        self.reserve()
        with patch.object(cycle.bundle,"fetch") as fetch, patch.object(cycle.refresh,"run") as scan:
            self.assertEqual(self.execute(now=NOW+3599)["status"],"held")
            result = self.execute(now=NOW+3600)
            self.assertEqual(result["status"],"would_recover")
            self.assertEqual(result["recovery"],"shared_only")
            fetch.assert_not_called()
            scan.assert_not_called()
        self.assert_unchanged()

    def test_refresh_needed_never_plans_against_uncommitted_memories(self):
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata()) as fetch, \
             patch.object(cycle.refresh,"run",return_value=self.scanned(2)) as scan, \
             patch.object(cycle.preview,"run",wraps=cycle.preview.run) as plan:
            result = self.execute()
            self.assertEqual(plan.call_count,1)
            fetch.assert_called_once()
            scan.assert_called_once()
            self.assertEqual(scan.call_args.kwargs["mode"],"preview")
        self.assertEqual(result["status"],"refresh_required")
        self.assertTrue(result["refreshRequired"])
        self.assertEqual(result["changedMemoryFiles"],2)
        self.assertIsNone(result["lane"])
        self.assertFalse(result["historyWritten"])
        self.assert_unchanged()

    def test_unchanged_memories_allow_hypothetical_batch_plan(self):
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata()), \
             patch.object(cycle.refresh,"run",return_value=self.scanned(0)), \
             patch.object(cycle.recovery.batch,"acquire") as acquire:
            result = self.execute()
            acquire.assert_not_called()
        self.assertEqual(result["status"],"would_select")
        self.assertEqual(result["lane"],"batch_qualification")
        self.assertTrue(result["archiveAuthenticated"])
        self.assertFalse(result["reservationWritten"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assert_unchanged()

    def test_archive_failure_does_not_refresh_or_fall_back(self):
        with patch.object(cycle.bundle,"fetch",side_effect=ValueError("fixture")), \
             patch.object(cycle.refresh,"run") as scan:
            with self.assertRaises(ValueError):
                self.execute()
            scan.assert_not_called()
        self.assert_unchanged()

    def test_archive_inside_checkout_is_refused(self):
        self.folder = self.f.repo/"archive"
        with patch.object(cycle.bundle,"fetch") as fetch:
            with self.assertRaises(ValueError):
                self.execute()
            fetch.assert_not_called()
        self.assert_unchanged()

    def test_invalid_archive_date_is_refused_before_scan(self):
        metadata = dict(self.metadata(),archiveDate="2020-01-01")
        with patch.object(cycle.bundle,"fetch",return_value=metadata), \
             patch.object(cycle.refresh,"run") as scan:
            with self.assertRaises(ValueError):
                self.execute()
            scan.assert_not_called()
        self.assert_unchanged()
