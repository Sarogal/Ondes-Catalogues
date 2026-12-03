"""Common cycle integration: real committed Git fixtures, bounded mock I/O."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_autonomous_cycle as cycle
import test_music_wikidata_first_batch_controller as fixtures

NOW = fixtures.NOW


class AutonomousCycleTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.base = self.f.base
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)/"archive"
        self.keys = Path(temp.name)/"keys"
        self.folder.mkdir()
        self.keys.mkdir()
        self.day = cycle.gate.clock.day_for(NOW)
        self.metadata = {"snapshot":self.day.strftime("%Y%m%d")+"-001001",
            "archiveDate":self.day.isoformat(),"sourceSha256":self.f.sha,
            "archiveAuthenticated":True,"eventPublicationAllowed":False}

    def execute(self,mode="preview",archive=False,now=NOW):
        return cycle.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                         clock=lambda:now,mode=mode,
                         archive_dir=self.folder if archive else None,
                         keyring=self.keys if archive else None)

    def assert_unchanged(self):
        self.assertEqual(cycle.remote.remote_head(self.f.repo),self.base)
        self.assertEqual(cycle.remote.remote_head(self.f.public),self.f.public_base)

    def test_memory_only_preview_never_downloads_or_writes(self):
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.refresh,"run") as refresh, \
             patch.object(cycle.qualify,"run") as qualify:
            report = self.execute()
            fetch.assert_not_called()
            refresh.assert_not_called()
            qualify.assert_not_called()
        self.assertEqual(report["status"],"would_prepare_archive")
        self.assertFalse(report["reservationWritten"])
        self.assert_unchanged()

    def test_recovery_is_terminal_and_does_not_download(self):
        receipt = cycle.remote.acquire(self.f.repo,self.base,"discovery",
                                       now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        self.base = cycle.remote.remote_head(self.f.repo)
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.regular,"run") as regular:
            self.assertEqual(self.execute("execute",True,NOW+3599)["status"],"held")
            self.assertEqual(self.execute("preview",True,NOW+3600)["action"],"private_recovery")
            self.assert_unchanged()
            report = self.execute("execute",True,NOW+3600)
            fetch.assert_not_called()
            regular.assert_not_called()
        self.assertTrue(report["reservationRecovered"])
        self.assertEqual(report["status"],"recovered")
        state = cycle.preview.shared.load(self.f.repo,cycle.remote.remote_head(self.f.repo))[0]
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"],NOW+7200)

    def test_refresh_reuses_prepared_archive_and_stops_before_batch(self):
        answer = {"eventPublicationAllowed":False,"networkQualificationAllowed":False,
            "reservationWritten":False,"archiveAuthenticated":True,
            "historyWritten":False,"changedFiles":2,"status":"refresh_required"}
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata) as fetch, \
             patch.object(cycle.refresh,"run",return_value=answer) as refresh, \
             patch.object(cycle.qualify,"run") as qualify, \
             patch.object(cycle.regular,"run") as regular:
            report = self.execute(archive=True)
            fetch.assert_called_once()
            refresh.assert_called_once()
            self.assertEqual(refresh.call_args.kwargs["prepared_snapshot"],self.metadata["snapshot"])
            self.assertEqual(refresh.call_args.kwargs["mode"],"preview")
            qualify.assert_not_called()
            regular.assert_not_called()
        self.assertEqual(report["action"],"archive_refresh")
        self.assertFalse(report["historyWritten"])
        self.assert_unchanged()

    def test_coherent_archive_routes_to_only_batch(self):
        answer = {"eventPublicationAllowed":False,"archiveAuthenticated":True,
                  "reservationWritten":False,"candidateCount":2,"qualifiedProofCount":0,
                  "status":"would_qualify"}
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata), \
             patch.object(cycle.qualify,"coherent",return_value=True), \
             patch.object(cycle.qualify,"run",return_value=answer) as qualify, \
             patch.object(cycle.refresh,"run") as refresh, \
             patch.object(cycle.reciprocal,"run") as reciprocal:
            report = self.execute(archive=True)
            qualify.assert_called_once()
            self.assertEqual(qualify.call_args.kwargs["snapshot"],self.metadata["snapshot"])
            refresh.assert_not_called()
            reciprocal.assert_not_called()
        self.assertEqual(report["action"],"batch_qualification")
        self.assertEqual(report["candidateCount"],2)
        self.assert_unchanged()

    def test_spent_daily_batch_budget_skips_archive_and_selects_regular(self):
        state,ticket = cycle.gate.reserve(cycle.gate.empty(),"batch_qualification",
                                          now=NOW-7200,external_hold_until=0)
        state = cycle.gate.finish(state,ticket,now=NOW-7100)
        path = self.f.repo/cycle.preview.shared.TARGET
        path.write_bytes(cycle.preview.git_store.encode(state))
        git = cycle.preview.git_store.git
        git(self.f.repo,"add","-A")
        git(self.f.repo,"commit","-m","spent daily budget")
        git(self.f.repo,"push","origin","main")
        self.base = cycle.remote.remote_head(self.f.repo)
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.qualify,"run") as qualify:
            report = self.execute(archive=True)
            fetch.assert_not_called()
            qualify.assert_not_called()
        self.assertIn(report["action"],cycle.regular.LANES)
        self.assertEqual(report["status"],"would_execute")
        self.assert_unchanged()

    def test_archive_failure_never_falls_back_to_artist_request(self):
        with patch.object(cycle.bundle,"fetch",side_effect=ValueError("fixture")), \
             patch.object(cycle.regular,"run") as regular, \
             patch.object(cycle.qualify,"run") as qualify, \
             patch.object(cycle.reciprocal,"run") as reciprocal:
            with self.assertRaises(ValueError):
                self.execute("execute",True)
            regular.assert_not_called()
            qualify.assert_not_called()
            reciprocal.assert_not_called()
        self.assert_unchanged()

    def test_regular_expected_lane_cannot_change(self):
        regular = cycle.regular
        plan = cycle.preview.run(self.f.public,self.f.public_base,self.f.repo,self.base,now=NOW)
        self.assertIn(plan["lane"],regular.LANES)
        other = next(x for x in regular.LANES if x!=plan["lane"])
        with patch.object(cycle.remote,"acquire") as acquire:
            result = regular.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                                 clock=lambda:NOW,mode="execute",expected_lane=other)
            acquire.assert_not_called()
        self.assertEqual(result["status"],"plan_changed")
        self.assert_unchanged()
