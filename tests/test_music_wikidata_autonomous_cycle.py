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

    def execute(self,mode="preview",archive=False,now=NOW,bulk=False):
        return cycle.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                         clock=lambda:now,mode=mode,bulk_admissions=bulk,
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

    def test_archive_preference_uses_nominal_slot_and_keeps_regular_opportunities(self):
        plan = {"status":"would_select", "lane":"name_research"}
        start = cycle.slots.slot_at(NOW)
        self.assertTrue(cycle.archive_preferred(plan,now=start))
        self.assertTrue(cycle.archive_preferred(plan,now=start+7199))
        self.assertFalse(cycle.archive_preferred(plan,now=start+7200))
        self.assertFalse(cycle.archive_preferred(plan,now=start+14399))
        self.assertTrue(cycle.archive_preferred(plan,now=start+14400))
        self.assertTrue(cycle.archive_preferred({"status":"not_due","lane":None},
                                                now=start+7200))

    def test_regular_slot_can_execute_despite_pending_archive(self):
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.qualify,"run") as qualify:
            report = self.execute(now=NOW-7200)
            fetch.assert_not_called()
            qualify.assert_not_called()
        self.assertIn(report["action"],cycle.regular.LANES+("reciprocal_admission",))
        self.assertEqual(report["status"],"would_execute")
        self.assert_unchanged()

    def test_archive_failure_reports_only_fixed_stage(self):
        stages=[]
        with patch.object(cycle.bundle,"fetch",side_effect=ValueError("private fixture")), \
             patch.object(cycle.regular,"run") as regular:
            with self.assertRaises(ValueError):
                cycle.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                          clock=lambda:NOW,mode="execute",archive_dir=self.folder,
                          keyring=self.keys,observe_stage=stages.append)
            regular.assert_not_called()
        self.assertEqual(stages,["archive_fetch"])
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

    def commit_refresh(self,*args,**kwargs):
        self.assertEqual(args[3],self.base)
        self.assertEqual(kwargs["mode"],"refresh")
        git=cycle.preview.git_store.git
        # A real committed child, limited to a refreshed memory. The actual
        # signed archive scans and coherence verification have separate tests.
        path=self.f.repo/cycle.preview.match.TARGET
        path.write_bytes(path.read_bytes()+b" ")
        git(self.f.repo,"add","--",cycle.preview.match.TARGET)
        git(self.f.repo,"commit","-m","fixture archive refresh")
        git(self.f.repo,"push","origin","main")
        return {"eventPublicationAllowed":False,"networkQualificationAllowed":False,
                "reservationWritten":False,"archiveAuthenticated":True,
                "historyWritten":True,"changedFiles":1,"status":"refreshed"}

    def test_bulk_refresh_uses_new_head_and_one_authenticated_download(self):
        def qualify(*args,**kwargs):
            self.assertNotEqual(args[3],self.base)
            self.assertEqual(args[3],cycle.remote.remote_head(self.f.repo))
            self.assertEqual(kwargs["snapshot"],self.metadata["snapshot"])
            self.assertTrue(kwargs["bulk_admissions"])
            return {"eventPublicationAllowed":False,"archiveAuthenticated":True,
                    "reservationWritten":True,"candidateCount":2,"qualifiedProofCount":2,
                    "durableAdmissionsAdded":2,"status":"completed"}
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata) as fetch, \
             patch.object(cycle.refresh,"run",side_effect=self.commit_refresh) as refresh, \
             patch.object(cycle.qualify,"coherent",side_effect=[False,True]) as coherent, \
             patch.object(cycle.qualify,"run",side_effect=qualify) as batch, \
             patch.object(cycle.regular,"run") as regular:
            report=self.execute("execute",True,bulk=True)
            fetch.assert_called_once()
            refresh.assert_called_once()
            batch.assert_called_once()
            self.assertEqual(coherent.call_count,2)
            regular.assert_not_called()
        from scripts.music_wikidata_production_report import validate
        self.assertEqual(validate(report),report)
        self.assertTrue(report["historyWritten"])
        self.assertEqual(report["durableAdmissionsAdded"],2)

    def test_bulk_refresh_with_invalid_new_head_cannot_qualify(self):
        answer={"eventPublicationAllowed":False,"networkQualificationAllowed":False,
                "reservationWritten":False,"archiveAuthenticated":True,
                "historyWritten":True,"changedFiles":2,"status":"refreshed"}
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata), \
             patch.object(cycle.refresh,"run",return_value=answer), \
             patch.object(cycle.qualify,"coherent",return_value=False), \
             patch.object(cycle.qualify,"run") as qualify:
            with self.assertRaises(ValueError):
                self.execute("execute",True,bulk=True)
            qualify.assert_not_called()
        self.assert_unchanged()

    def test_bulk_refresh_failed_coherence_is_terminal(self):
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata), \
             patch.object(cycle.refresh,"run",side_effect=self.commit_refresh), \
             patch.object(cycle.qualify,"coherent",return_value=False), \
             patch.object(cycle.qualify,"run") as qualify, \
             patch.object(cycle.regular,"run") as regular:
            with self.assertRaises(ValueError):
                self.execute("execute",True,bulk=True)
            qualify.assert_not_called()
            regular.assert_not_called()

    def test_bulk_refresh_no_due_batch_preserves_refresh_report(self):
        answer={"eventPublicationAllowed":False,"archiveAuthenticated":False,
                "reservationWritten":False,"candidateCount":0,"qualifiedProofCount":0,
                "status":"not_due"}
        with patch.object(cycle.bundle,"fetch",return_value=self.metadata), \
             patch.object(cycle.refresh,"run",side_effect=self.commit_refresh), \
             patch.object(cycle.qualify,"coherent",side_effect=[False,True]), \
             patch.object(cycle.qualify,"run",return_value=answer), \
             patch.object(cycle.regular,"run") as regular:
            result=self.execute("execute",True,bulk=True)
            regular.assert_not_called()
        from scripts.music_wikidata_production_report import validate
        self.assertEqual(validate(result),result)
        self.assertTrue(result["historyWritten"])
        self.assertFalse(result["reservationWritten"])

    def test_wacken_regular_slot_report_is_aggregate_and_not_admission(self):
        from datetime import datetime, timezone
        from scripts.music_wikidata_production_report import validate
        now = int(datetime(2026,12,8,14,49,tzinfo=timezone.utc).timestamp())
        answer = {"eventPublicationAllowed":False,"reservationWritten":True,
                  "status":"completed","wackenCardsObserved":95,
                  "wackenSnapshotsAdded":1,"serviceHeld":False}
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.regular,"run",return_value=answer) as regular:
            report = self.execute("execute",True,now)
            fetch.assert_not_called()
            regular.assert_called_once()
        self.assertEqual(validate(report),report)
        self.assertEqual(report["action"],"name_research")
        self.assertEqual(report["wackenCardsObserved"],95)
        self.assertEqual(report["wackenSnapshotsAdded"],1)
        self.assertNotIn("admittedArtists",report)
        self.assertFalse(report["archiveAuthenticated"])
        self.assertFalse(report["eventPublicationAllowed"])
        with self.assertRaises(ValueError):
            validate(dict(report,admissionsAdded=95))
        with self.assertRaises(ValueError):
            validate(dict(report,wackenCardsObserved=15))

    def test_country_only_report_keeps_aggregate_without_logo_or_admission_inflation(self):
        from datetime import datetime, timezone
        from scripts.music_wikidata_production_report import validate
        now = int(datetime(2026,12,8,14,49,tzinfo=timezone.utc).timestamp())
        answer = {"eventPublicationAllowed":False,"reservationWritten":True,
                  "status":"completed","logoBackfillChecked":0,
                  "logoBackfillFound":0,"countryOnlyChecked":7,"serviceHeld":False}
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.regular,"run",return_value=answer) as regular:
            report = self.execute("execute",True,now)
            fetch.assert_not_called()
            regular.assert_called_once()
        self.assertEqual(validate(report),report)
        self.assertEqual(report["action"],"name_research")
        self.assertEqual(report["countryOnlyChecked"],7)
        self.assertEqual(report["logoBackfillFound"],0)
        self.assertNotIn("admittedArtists",report)
        self.assertFalse(report["archiveAuthenticated"])
        self.assertFalse(report["eventPublicationAllowed"])

    def test_summer_breeze_regular_slot_report_is_aggregate_and_not_admission(self):
        from datetime import datetime, timezone
        from scripts.music_wikidata_production_report import validate
        now = int(datetime(2026,12,9,14,49,tzinfo=timezone.utc).timestamp())
        answer = {"eventPublicationAllowed":False,"reservationWritten":True,
                  "status":"completed","summerBreezeCardsObserved":91,
                  "summerBreezeSnapshotsAdded":1,"serviceHeld":False}
        with patch.object(cycle.bundle,"fetch") as fetch, \
             patch.object(cycle.regular,"run",return_value=answer) as regular:
            report = self.execute("execute",True,now)
            fetch.assert_not_called()
            regular.assert_called_once()
        self.assertEqual(validate(report),report)
        self.assertEqual(report["action"],"name_research")
        self.assertEqual(report["summerBreezeCardsObserved"],91)
        self.assertEqual(report["summerBreezeSnapshotsAdded"],1)
        self.assertNotIn("admittedArtists",report)
        self.assertFalse(report["archiveAuthenticated"])
        self.assertFalse(report["eventPublicationAllowed"])
        with self.assertRaises(ValueError):
            validate(dict(report,admissionsAdded=91))
        with self.assertRaises(ValueError):
            validate(dict(report,summerBreezeCardsObserved=3))
