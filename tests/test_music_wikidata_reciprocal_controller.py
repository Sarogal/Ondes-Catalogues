"""Common reciprocal lane: two local Git remotes, no external service."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_reciprocal_controller as controller
from scripts import musicbrainz_match_history as history
import test_music_wikidata_first_batch_controller as fixtures
import test_music_international_admission_scheduler as admission

NOW = fixtures.NOW


class ReciprocalControllerTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.preview = controller.preview
        self.adapter = controller.adapter
        self.git = self.preview.git_store.git
        self.repo,self.public = self.f.repo,self.f.public
        self.base = self.f.base
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        bare = Path(temp.name)/"public.git"
        self.git(self.public,"init","--bare","--initial-branch=main",str(bare))
        self.git(self.public,"remote","set-url","origin",str(bare))
        self.git(self.public,"push","-u","origin","main")
        previous = controller.remote.remote_head
        def head(repo):
            if repo == self.public:
                return self.git(repo,"ls-remote","--exit-code","origin",
                                "refs/heads/main").decode().split()[0]
            return previous(repo)
        p = patch.object(controller.remote,"remote_head",side_effect=head)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(controller.recovery.preflight,"PUBLIC_ORIGINS",{str(bare)})
        p.start()
        self.addCleanup(p.stop)
        self.pub = controller.remote.remote_head(self.public)
        raw = self.preview.match.committed_bytes(self.repo,self.base,self.preview.match.GENRE_TARGET)
        report = self.preview.git_store.decode(raw)["report"]
        state = history.empty()
        for row in report["privateCandidates"]:
            q,m = row["wikidataId"],row["musicbrainzId"]
            state["history"][history.pair_key(q,m)] = {
                "wikidataId":q,"musicbrainzId":m,"firstObserved":report["observedOn"],
                "lastObserved":report["observedOn"]}
        keys = sorted(state["history"])
        state["latest"] = {"observedOn":report["observedOn"],
            "sourceSha256":report["sourceSha256"],"inputSha256":"a"*64,
            "matchedKeys":keys,"candidatePairs":report["candidatePairs"],
            "mismatchedPairs":0,"unresolvedPairs":report["candidatePairs"]-len(keys),
            "rowsScanned":report["rowsScanned"]}
        history.validate(state)
        (self.repo/self.preview.match.TARGET).write_bytes(self.preview.git_store.encode(state))
        self.commit_private()

    def commit_private(self):
        self.git(self.repo,"add","-A")
        self.git(self.repo,"commit","-m","fixture update")
        self.git(self.repo,"push","origin","main")
        self.base = controller.remote.remote_head(self.repo)

    def bootstrap(self):
        state,ticket = admission.reserve(controller.scheduler.empty(),now=NOW-86400)
        state = admission.complete(state,ticket,admission.Transport(),now=NOW-86400)
        self.assertTrue(state["admissions"]["artists"])
        self.adapter.publisher.write(self.public,self.pub,state)
        self.pub = self.adapter.commit_public(self.public,self.pub,state)

    def execute(self,mode="preview",now=NOW+3600):
        return controller.run(self.public,self.pub,self.repo,self.base,clock=lambda:now,mode=mode)

    def assert_unchanged(self):
        self.assertEqual(controller.remote.remote_head(self.repo),self.base)
        self.assertEqual(controller.remote.remote_head(self.public),self.pub)

    def test_scheduled_guard_without_previous_admission(self):
        with patch.object(controller.remote,"acquire") as acquire:
            self.assertIn(self.execute("execute")["status"],("other_lane","not_due","pilot_not_qualified"))
            acquire.assert_not_called()
        self.assert_unchanged()

    def test_preview_selects_without_reservation(self):
        self.bootstrap()
        with patch.object(controller.remote,"acquire") as acquire:
            self.assertEqual(self.execute()["status"],"would_execute")
            acquire.assert_not_called()
        self.assert_unchanged()

    def test_revoked_single_source_hints_never_selected(self):
        self.bootstrap()
        single = self.preview.memories.single.empty()
        state = self.preview.git_store.decode(self.preview.match.committed_bytes(
                    self.repo,self.base,self.preview.match.TARGET))
        single["revoked"] = sorted("wikidata:"+row["wikidataId"] for row in state["history"].values())
        path = self.repo/self.preview.memories.SINGLE_TARGET
        path.write_bytes(self.preview.git_store.encode(single))
        self.commit_private()
        with patch.object(controller.remote,"acquire") as acquire:
            self.assertIn(self.execute("execute")["status"],("other_lane","not_due"))
            acquire.assert_not_called()
        self.assert_unchanged()

    def fake_process(self, argv, *, cwd, output, timeout, env):
        head = controller.remote.remote_head(self.public)
        reserved = self.adapter.publisher.load(self.public,head)
        ticket = reserved["reservation"]
        self.assertIsNotNone(ticket)
        self.assertNotEqual(controller.remote.remote_head(self.repo),self.base)
        updated = copy.deepcopy(reserved)
        updated["reservation"] = None
        updated["attempts"][ticket["key"]] = {"status":"unconfirmed","retryAt":NOW+86400}
        self.adapter.publisher.write(self.public,head,updated)

    def test_confirmed_cycle_persists_both_reservations_then_results(self):
        self.bootstrap()
        with patch.object(self.adapter.bounded,"run",side_effect=self.fake_process) as run:
            result = self.execute("execute")
            run.assert_called_once()
        self.assertEqual(result["status"],"unconfirmed")
        self.assertEqual(result["admittedArtists"],1)
        self.assertEqual(result["durableAdmissionsAdded"],0)
        self.assertTrue(result["reservationWritten"])
        self.assertFalse(result["eventPublicationAllowed"])
        for repo,base in ((self.repo,self.base),(self.public,self.pub)):
            head = controller.remote.remote_head(repo)
            self.assertEqual(self.git(repo,"rev-list","--count",base+".."+head).strip(),b"2")

    def test_accepted_cycle_counts_only_one_new_committed_reference(self):
        self.bootstrap()

        def accepted_process(argv, *, cwd, output, timeout, env):
            head = controller.remote.remote_head(self.public)
            reserved = self.adapter.publisher.load(self.public,head)
            ticket = reserved["reservation"]
            q,m = controller.scheduler.split_key(ticket["key"])

            class PairTransport:
                def fetch_pair(self, requested_q, requested_m):
                    if (requested_q, requested_m) != (q,m):
                        raise AssertionError("unexpected pair")
                    wd,mb = copy.deepcopy((admission.WD,admission.MB))
                    wd["id"] = q
                    wd["claims"]["P434"][0]["mainsnak"]["datavalue"]["value"] = m
                    mb["id"] = m
                    mb["relations"][0]["url"]["resource"] = (
                        mb["relations"][0]["url"]["resource"].replace(admission.Q,q))
                    return wd,mb

            updated = admission.complete(reserved,ticket,PairTransport(),
                                         now=ticket["reservedAt"])
            self.adapter.publisher.write(self.public,head,updated)

        with patch.object(self.adapter.bounded,"run",side_effect=accepted_process) as run:
            result = self.execute("execute")
            run.assert_called_once()
        self.assertEqual(result["status"],"accepted")
        self.assertEqual(result["admittedArtists"],2)
        self.assertEqual(result["durableAdmissionsAdded"],1)
        self.assertFalse(result["eventPublicationAllowed"])
        head = controller.remote.remote_head(self.public)
        self.assertEqual(len(self.adapter.publisher.load(self.public,head)["admissions"]["artists"]),2)

    def test_delta_rejects_replaced_or_mutated_references(self):
        before = {"artists":{"Q1":{"name":"original"}},"schema":"fixture"}
        for after in (
            {"artists":{"Q2":{"name":"new"}},"schema":"fixture"},
            {"artists":{"Q1":{"name":"changed"},"Q2":{"name":"new"}},"schema":"fixture"},
            {"artists":{"Q1":{"name":"original"},"Q2":{},"Q3":{}},"schema":"fixture"},
        ):
            with self.assertRaises(ValueError):
                controller.durable_admissions_added(before,after,"accepted")
        with self.assertRaises(ValueError):
            controller.durable_admissions_added(before,before,"accepted")

    def test_interruption_then_expiry_recovers_without_replay(self):
        self.bootstrap()
        with patch.object(self.adapter.bounded,"run",side_effect=RuntimeError("fixture")) as run:
            with self.assertRaises(RuntimeError):
                self.execute("execute")
            self.base = controller.remote.remote_head(self.repo)
            self.pub = controller.remote.remote_head(self.public)
            self.assertEqual(self.execute("execute",NOW+7199)["status"],"held")
            self.assertEqual(self.execute(now=NOW+7200)["status"],"would_recover")
            self.assert_unchanged()
            result = self.execute("execute",NOW+7200)
            self.assertEqual(result["status"],"recovered")
            self.assertTrue(result["reservationRecovered"])
            run.assert_called_once()

    def test_mismatched_tickets_never_plan_recovery(self):
        planner = self.preview.planner
        gate = controller.recovery.gate
        shared,_ = gate.reserve(gate.empty(),"reciprocal_admission",now=NOW+3600,
                                external_hold_until=0)
        reciprocal,_ = admission.reserve(controller.scheduler.empty(),now=NOW)
        audit = {"schema":"grossesondes.music.wikidata-hold-audit.v1","blockers":[],
                 "nextKnownAllowedAt":0,"networkQualificationAllowed":False,
                 "eventPublicationAllowed":False}
        result = planner.plan(audit,shared,planner.batch.empty(),reciprocal,
                    dict.fromkeys(gate.LANES,False),now=NOW+7200,archive_authenticated=False)
        self.assertEqual(result["status"],"held")
        self.assertIsNone(result["recovery"])
