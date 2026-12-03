"""Renewed archive qualification: real Git transitions and simulated service."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_renewable_batch_controller as controller
import test_music_wikidata_first_batch_controller as fixtures

NOW = fixtures.NOW


class RenewableBatchControllerTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.batch = controller.batch
        self.preview = controller.preview
        self.repo = self.f.repo
        self.base = self.f.base
        self.day = self.batch.scheduler.day_for(NOW)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.keys = Path(temp.name)
        self.snapshot = self.day.strftime("%Y%m%d")+"-001001"
        source = self.preview.match.committed_bytes(self.repo,self.base,self.preview.match.SOURCE)
        screen = self.preview.git_store.decode(self.preview.match.committed_bytes(
                    self.repo,self.base,self.preview.match.GENRE_TARGET))
        report = screen["report"]
        digest = hashlib.sha256(source).hexdigest()
        screen["inputSha256"] = digest
        keys = sorted(controller.history.pair_key(row["wikidataId"],row["musicbrainzId"])
                      for row in report["privateCandidates"])
        self.assertEqual(len(keys),report["matchedPairsCount"])
        state = controller.history.empty()
        for key in keys:
            q,m = key.split(":")
            state["history"][key] = {"wikidataId":q,"musicbrainzId":m,
                     "firstObserved":report["observedOn"],"lastObserved":report["observedOn"]}
        state["latest"] = {"observedOn":report["observedOn"],
            "sourceSha256":report["sourceSha256"],"inputSha256":digest,
            "matchedKeys":keys,"candidatePairs":report["candidatePairs"],
            "mismatchedPairs":0,"unresolvedPairs":report["candidatePairs"]-len(keys),
            "rowsScanned":report["rowsScanned"]}
        controller.history.validate(state)
        for path, obj in ((self.preview.match.TARGET,state),(self.preview.match.GENRE_TARGET,screen)):
            (self.repo/path).write_bytes(self.preview.git_store.encode(obj))
        self.commit()

    def commit(self):
        git = self.batch.git_store.git
        git(self.repo,"add","-A")
        git(self.repo,"commit","-m","coherent fixture")
        git(self.repo,"push","origin","main")
        self.base = self.batch.remote.remote_head(self.repo)

    def execute(self, *, mode="preview", snapshot=None, clock=lambda:NOW):
        with patch.object(controller.bundle,"signed_digest",return_value=self.f.sha), \
             patch.object(controller.bundle.dump,"digest",return_value=self.f.sha):
            return controller.run(self.f.public,self.f.public_base,self.repo,self.base,
                archive_dir=self.f.folder,keyring=self.keys,
                snapshot=self.snapshot if snapshot is None else snapshot,clock=clock,mode=mode)

    def assert_unchanged(self):
        self.assertEqual(self.batch.remote.remote_head(self.repo),self.base)
        self.assertEqual(self.batch.remote.remote_head(self.f.public),self.f.public_base)

    def test_preview_renewed_date_never_reserves(self):
        with patch.object(self.batch,"acquire") as acquire:
            result = self.execute()
            acquire.assert_not_called()
        self.assertEqual(result["status"],"would_qualify")
        self.assertEqual(result["candidateCount"],2)
        self.assertFalse(result["reservationWritten"])
        self.assert_unchanged()

    def test_old_archive_refused_before_reservation(self):
        with patch.object(self.batch,"acquire") as acquire:
            with self.assertRaises(ValueError):
                self.execute(mode="qualify",snapshot="20200101-001001")
            acquire.assert_not_called()
        self.assert_unchanged()

    def test_invalid_signature_refused(self):
        with patch.object(controller.bundle,"signed_digest",side_effect=ValueError("fixture")), \
             patch.object(self.batch,"acquire") as acquire:
            with self.assertRaises(ValueError):
                controller.run(self.f.public,self.f.public_base,self.repo,self.base,
                    archive_dir=self.f.folder,keyring=self.keys,snapshot=self.snapshot,
                    clock=lambda:NOW,mode="qualify")
            acquire.assert_not_called()
        self.assert_unchanged()

    def test_checkpoint_change_requires_refresh(self):
        path = self.repo/self.preview.match.SOURCE
        state = self.preview.git_store.decode(path.read_bytes())
        state["pages"] = {next(iter(self.preview.taxonomy.GENRES)):{"complete":False}}
        path.write_bytes(self.preview.git_store.encode(state))
        self.commit()
        with patch.object(self.batch,"acquire") as acquire:
            result = self.execute(mode="qualify")
            acquire.assert_not_called()
        self.assertEqual(result["status"],"refresh_required")
        self.assert_unchanged()

    def test_existing_reservation_blocks_before_authentication(self):
        receipt = self.batch.remote.acquire(self.repo,self.base,"discovery",
                                             now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        self.base = self.batch.remote.remote_head(self.repo)
        with patch.object(controller.bundle,"signed_digest") as verify:
            result = controller.run(self.f.public,self.f.public_base,self.repo,self.base,
                    archive_dir=self.f.folder,keyring=self.keys,snapshot=self.snapshot,
                    clock=lambda:NOW,mode="qualify")
            verify.assert_not_called()
        self.assertEqual(result["status"],"held")
        self.assert_unchanged()

    def test_confirmed_renewed_date_reserves_and_persists_hold(self):
        def fake_process(argv, *, cwd, output, timeout, env):
            self.assertEqual(argv[argv.index("--archive-date")+1],self.day.isoformat())
            source = Path(argv[argv.index("--reserved")+1])
            target = Path(argv[argv.index("--result")+1])
            state = self.batch.git_store.decode(source.read_bytes())
            pilot = state["pilot"]
            ticket = pilot["reservation"]
            for key in ticket["keys"]:
                pilot["attempts"][key] = {"status":"held","retryAt":NOW+7200}
            pilot.update(reservation=None,nextAllowedAt=NOW+7200)
            target.write_bytes(self.batch.git_store.encode(state))
        with patch.object(self.batch.bounded,"run",side_effect=fake_process) as process:
            result = self.execute(mode="qualify")
            process.assert_called_once()
        self.assertEqual(result["status"],"held")
        self.assertTrue(result["reservationWritten"])
        self.assertFalse(result["eventPublicationAllowed"])
        final = self.batch.remote.remote_head(self.repo)
        self.assertEqual(self.batch.git_store.git(self.repo,"rev-list","--count",self.base+".."+final).strip(),b"2")
        self.assertIsNone(self.batch.shared.load(self.repo,final)[0]["reservation"])
        self.assertEqual(self.batch.shared.load(self.repo,final)[0]["nextAllowedAt"],NOW+7200)
        self.assertEqual(self.batch.remote.remote_head(self.f.public),self.f.public_base)
