"""Renewable controller boundaries on real local Git repositories."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import musicbrainz_renewable_refresh_controller as controller
import test_music_wikidata_first_batch_controller as fixtures

NOW = fixtures.NOW


class RenewableRefreshControllerTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)/"archive"
        self.keys = Path(temp.name)/"keys"
        self.folder.mkdir()
        self.keys.mkdir()
        self.base = self.f.base

    def execute(self, *, mode="preview", clock=lambda:NOW):
        return controller.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                              archive_dir=self.folder,keyring=self.keys,clock=clock,mode=mode)

    def metadata(self):
        day = controller.preflight.gate.clock.day_for(NOW)
        return {"snapshot":day.strftime("%Y%m%d")+"-001001",
                "archiveDate":day.isoformat(),"sourceSha256":self.f.sha,
                "archiveAuthenticated":True,"eventPublicationAllowed":False}

    def assert_unchanged(self):
        self.assertEqual(controller.preflight.remote.remote_head(self.f.repo),self.base)
        self.assertEqual(controller.preflight.remote.remote_head(self.f.public),self.f.public_base)

    def test_preview_cannot_write_or_authorize_qualification(self):
        with patch.object(controller.bundle,"fetch",return_value=self.metadata()), \
             patch.object(controller.refresh,"run",return_value={"mode":"preview",
                "historyWritten":False,"eventPublicationAllowed":False,"changedFiles":2}) as scan:
            report = self.execute()
        self.assertEqual(report["status"],"refresh_required")
        self.assertFalse(report["historyWritten"])
        self.assertFalse(report["reservationWritten"])
        self.assertFalse(report["networkQualificationAllowed"])
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertFalse(report["restartPreflightRequired"])
        self.assertIsNone(scan.call_args.kwargs["before_commit"])
        self.assert_unchanged()

    def test_active_lease_prevents_download_and_scan(self):
        receipt = controller.preflight.remote.acquire(self.f.repo,self.base,"discovery",
                                                    now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        self.base = controller.preflight.remote.remote_head(self.f.repo)
        with patch.object(controller.bundle,"fetch") as fetch, patch.object(controller.refresh,"run") as scan:
            self.assertEqual(self.execute(mode="refresh")["status"],"held")
            fetch.assert_not_called()
            scan.assert_not_called()
        self.assert_unchanged()

    def test_bad_archive_date_refused_before_any_scan(self):
        with patch.object(controller.bundle,"fetch",return_value=dict(self.metadata(),archiveDate="2020-01-01")), \
             patch.object(controller.refresh,"run") as scan:
            with self.assertRaises(ValueError):
                self.execute(mode="refresh")
            scan.assert_not_called()
        self.assert_unchanged()

    def test_crossing_utc_midnight_during_scan_refuses_commit(self):
        day = controller.preflight.gate.clock.day_for(NOW)
        import datetime as dt
        midnight = int(dt.datetime.combine(day+dt.timedelta(days=1),dt.time(),
                                           tzinfo=dt.timezone.utc).timestamp())
        clock = [NOW]
        def scan(*args,**kwargs):
            clock[0] = midnight
            kwargs["before_commit"]()
            self.fail("guard should refuse")
        with patch.object(controller.bundle,"fetch",return_value=self.metadata()), \
             patch.object(controller.refresh,"run",side_effect=scan):
            with self.assertRaises(ValueError):
                self.execute(mode="refresh",clock=lambda:clock[0])
        self.assert_unchanged()

    def test_refresh_no_change_still_checks_final_state(self):
        def scan(*args,**kwargs):
            self.assertTrue(callable(kwargs["before_commit"]))
            return {"mode":"refresh","historyWritten":False,
                    "eventPublicationAllowed":False,"changedFiles":0}
        with patch.object(controller.bundle,"fetch",return_value=self.metadata()), \
             patch.object(controller.refresh,"run",side_effect=scan):
            report = self.execute(mode="refresh")
        self.assertEqual(report["status"],"unchanged")
        self.assertFalse(report["restartPreflightRequired"])
        self.assert_unchanged()

    def test_nested_archive_location_refused(self):
        self.folder = self.f.repo/"archive"
        with patch.object(controller.bundle,"fetch") as fetch:
            with self.assertRaises(ValueError):
                self.execute(mode="refresh")
            fetch.assert_not_called()
        self.assert_unchanged()

    def test_prepared_snapshot_is_reauthenticated_not_downloaded_again(self):
        (self.folder/"artist.tar.xz").write_bytes(b"fixture")
        meta = self.metadata()
        with patch.object(controller.bundle,"fetch") as fetch, \
             patch.object(controller.bundle,"signed_digest",return_value=self.f.sha) as verify, \
             patch.object(controller.bundle.dump,"digest",return_value=self.f.sha), \
             patch.object(controller.refresh,"run",return_value={"mode":"preview",
                "historyWritten":False,"eventPublicationAllowed":False,"changedFiles":2}):
            report = controller.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                archive_dir=self.folder,keyring=self.keys,clock=lambda:NOW,
                prepared_snapshot=meta["snapshot"])
            fetch.assert_not_called()
            verify.assert_called_once()
        self.assertEqual(report["status"],"refresh_required")
        self.assert_unchanged()

    def test_prepared_snapshot_bad_signature_refuses_before_scan(self):
        with patch.object(controller.bundle,"fetch") as fetch, \
             patch.object(controller.bundle,"signed_digest",side_effect=ValueError("fixture")), \
             patch.object(controller.refresh,"run") as scan:
            with self.assertRaises(ValueError):
                controller.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                    archive_dir=self.folder,keyring=self.keys,clock=lambda:NOW,
                    prepared_snapshot=self.metadata()["snapshot"],mode="refresh")
            fetch.assert_not_called()
            scan.assert_not_called()
        self.assert_unchanged()
