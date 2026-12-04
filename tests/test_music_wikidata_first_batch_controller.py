"""First-batch controller integration: real private Git, simulated service."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_first_batch_controller as controller
import test_music_wikidata_protected_batch as fixtures

batch = controller.batch
preview = controller.preview
NOW = fixtures.NOW


class FirstBatchControllerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ProtectedBatchTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.repo, self.public, self.public_base = f.repo, f.public, f.public_base
        self.sha = f.sha
        state = preview.git_store.decode(f.g.source.read_bytes())
        state["pages"] = {}
        f.g.source.write_bytes(preview.git_store.encode(state))
        path = self.repo / preview.match.NAME_RESEARCH
        state = preview.git_store.decode(path.read_bytes())
        state["dueNames"] = 4
        path.write_bytes(preview.git_store.encode(state))
        for path, state in ((preview.match.TARGET, preview.hints.history.empty()),
                            (preview.match.ENCYCLOPEDIA, {}),
                            (preview.match.INTAKE_REGISTRY, {"schema":"grossesondes.concert.intake.v1","items":{}})):
            (self.repo / path).write_bytes(preview.git_store.encode(state))
        f.g.git("add", "-A")
        f.g.git("commit", "-m", "committed planning inputs")
        f.g.git("push", "origin", "main")
        self.base = batch.remote.remote_head(self.repo)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder/"artist.tar.xz").write_bytes(b"fixture")

    def run_batch(self):
        return controller.run(self.public, self.public_base, self.repo, self.base,
                    archive_dir=self.folder, keyring=self.folder, clock=lambda: NOW)

    def test_bad_signature_stops_before_any_reservation(self):
        with patch.object(preview, "verified_archive", side_effect=ValueError("fixture")), \
                patch.object(batch, "acquire") as acquire:
            with self.assertRaises(ValueError):
                self.run_batch()
            acquire.assert_not_called()
        self.assertEqual(batch.remote.remote_head(self.repo), self.base)

    def test_different_archive_does_not_execute_fallback_lane(self):
        with patch.object(preview, "verified_archive", return_value="0"*64), \
                patch.object(batch, "acquire") as acquire:
            result = self.run_batch()
            acquire.assert_not_called()
        self.assertEqual(result["status"],"not_due")
        self.assertFalse(result["reservationWritten"])
        self.assertEqual(batch.remote.remote_head(self.repo), self.base)

    def test_same_process_reserves_and_completes_held_batch(self):
        def fake_process(argv, *, cwd, output, timeout, env):
            self.assertNotIn("GIT_CONFIG_VALUE_0",env)
            source = Path(argv[argv.index("--reserved")+1])
            target = Path(argv[argv.index("--result")+1])
            state = batch.git_store.decode(source.read_bytes())
            reserved = batch.remote.remote_head(self.repo)
            self.assertNotEqual(reserved,self.base)
            self.assertEqual(batch.store.load(self.repo,reserved)[0],state)
            ticket = state["pilot"]["reservation"]
            for key in ticket["keys"]:
                state["pilot"]["attempts"][key] = {"status":"held","retryAt":NOW+7200}
            state["pilot"].update(reservation=None,nextAllowedAt=NOW+7200)
            target.write_bytes(batch.git_store.encode(state))
        with patch.object(preview,"verified_archive",return_value=self.sha), \
                patch.object(batch.pilot.dump,"digest",return_value=self.sha), \
                patch.object(batch.bounded,"run",side_effect=fake_process) as run:
            result = self.run_batch()
            self.assertEqual(run.call_count,1)
        self.assertEqual(result,{"status":"held","candidateCount":2,"qualifiedProofCount":0,
                                 "reservationWritten":True,"eventPublicationAllowed":False})
        final = batch.remote.remote_head(self.repo)
        self.assertEqual(batch.git_store.git(self.repo,"rev-list","--count",self.base+".."+final).strip(),b"2")
        state = batch.shared.load(self.repo,final)[0]
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"],NOW+7200)
        self.assertEqual(batch.store.load(self.repo,final)[0]["reports"],{})
        self.assertEqual(batch.remote.remote_head(self.public),self.public_base)

    def test_interruption_never_replays_reserved_batch(self):
        with patch.object(preview,"verified_archive",return_value=self.sha), \
                patch.object(batch.pilot.dump,"digest",return_value=self.sha), \
                patch.object(batch.bounded,"run",side_effect=RuntimeError("fixture")) as run:
            with self.assertRaises(RuntimeError):
                self.run_batch()
            self.base = batch.remote.remote_head(self.repo)
            result = self.run_batch()
            self.assertEqual(run.call_count,1)
        self.assertEqual(result["status"],"not_due")
        self.assertIsNotNone(batch.shared.load(self.repo,self.base)[0]["reservation"])
        self.assertIsNotNone(batch.store.load(self.repo,self.base)[0]["pilot"]["reservation"])

    def readiness(self):
        return controller.download_readiness(self.public, self.public_base,
                           self.repo, self.base, now=NOW)

    def test_precheck_ready_without_archive_or_network(self):
        with patch.object(preview,"verified_archive") as authenticate, \
                patch.object(batch,"acquire") as reserve:
            result = self.readiness()
            authenticate.assert_not_called()
            reserve.assert_not_called()
        self.assertTrue(result["downloadReady"])
        self.assertEqual(result["candidateCount"],2)
        self.assertEqual(batch.remote.remote_head(self.repo),self.base)

    def test_precheck_cooldown_does_not_download(self):
        with patch.object(preview,"run",return_value={
                "archiveAuthenticated":False,"reservationWritten":False,
                "networkQualificationAllowed":False,"eventPublicationAllowed":False,
                "status":"held","candidateCount":2,"blockers":["discovery_cooldown"],
                "nextKnownAllowedAt":NOW+3600}):
            result = self.readiness()
        self.assertFalse(result["downloadReady"])
        self.assertEqual(result["nextKnownAllowedAt"],NOW+3600)

    def test_precheck_recovery_or_empty_selection_stops(self):
        for status, count in (("recovery_only",2),("not_due",0)):
            with patch.object(preview,"run",return_value={
                    "archiveAuthenticated":False,"reservationWritten":False,
                    "networkQualificationAllowed":False,"eventPublicationAllowed":False,
                    "status":status,"candidateCount":count,"blockers":[],
                    "nextKnownAllowedAt":NOW}):
                self.assertFalse(self.readiness()["downloadReady"])
