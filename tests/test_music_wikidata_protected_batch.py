"""Atomic batch/lease integration with real private Git and simulated I/O."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_protected_batch as batch
import test_musicbrainz_batch_pilot_storage as fixtures
import test_musicbrainz_batch_pilot_preview as preview_fixtures

NOW = fixtures.NOW
DAY = fixtures.DAY


class ProtectedBatchTests(unittest.TestCase):
    def setUp(self):
        self.fixture = preview_fixtures.BatchPreviewTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.g = self.fixture.private.git
        self.repo = self.g.repo
        self.public = self.fixture.public.repo
        self.public_base = self.fixture.public.base
        # The preview fixture already has a committed single-source register.
        batch.shared.bootstrap(self.repo, self.g.base)
        self.g.base = self.g.commit()
        self.g.target = self.repo / batch.store.TARGET
        self.g.target.write_bytes(batch.git_store.encode(batch.store.empty()))
        self.g.base = self.g.commit()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        bare = Path(temp.name) / "private.git"
        git = batch.git_store.git
        git(self.repo, "init", "--bare", "--initial-branch=main", str(bare))
        git(self.repo, "remote", "set-url", "origin", str(bare))
        git(self.repo, "push", "-u", "origin", "main")
        self.base = batch.remote.remote_head(self.repo)
        allowed = patch.object(batch.match, "ORIGINS", {str(bare)})
        allowed.start()
        self.addCleanup(allowed.stop)
        original = batch.remote.remote_head
        def head(repo):
            return self.public_base if repo == self.public else original(repo)
        remote = patch.object(batch.remote, "remote_head", side_effect=head)
        remote.start()
        self.addCleanup(remote.stop)
        self.sha = self.fixture.private.selection.sha

    def acquire(self):
        with patch.object(batch.pilot.dump, "digest", return_value=self.sha):
            return batch.acquire(self.public, self.public_base, self.repo, self.base,
                                 archive=self.g.archive, archive_date=DAY,
                                 expected_sha=self.sha, clock=lambda: NOW)

    def test_wrong_archive_never_reserves(self):
        with patch.object(batch.pilot.dump, "digest", return_value="0"*64):
            with self.assertRaises(ValueError):
                batch.acquire(self.public, self.public_base, self.repo, self.base,
                              archive=self.g.archive, archive_date=DAY,
                              expected_sha=self.sha, clock=lambda: NOW)
        self.assertEqual(batch.remote.remote_head(self.repo), self.base)

    def test_reservation_and_hold_result_each_share_one_commit(self):
        receipt = self.acquire()
        self.assertIsNotNone(receipt)
        reserved = batch.remote.remote_head(self.repo)
        self.assertEqual(set(self.g.git("diff", "--name-only", self.base, reserved).splitlines()),
                         set(batch.PATHS))
        envelope, _ = batch.store.load(self.repo, reserved)
        self.assertEqual(len(envelope["pilot"]["reservation"]["keys"]), 2)
        def fake_process(argv, *, cwd, output, timeout, env):
            self.assertEqual(timeout, 1800)
            self.assertEqual(set(env), {"PATH","HOME","LC_ALL","PYTHONDONTWRITEBYTECODE","GIT_CONFIG_NOSYSTEM"})
            self.assertEqual(batch.remote.remote_head(self.repo), reserved)
            source = Path(argv[argv.index("--reserved")+1])
            target = Path(argv[argv.index("--result")+1])
            updated = batch.git_store.decode(source.read_bytes())
            state = updated["pilot"]
            ticket = state["reservation"]
            for key in ticket["keys"]:
                state["attempts"][key] = {"status": "held", "retryAt": NOW+7200}
            state.update(reservation=None, nextAllowedAt=NOW+7200)
            target.write_bytes(batch.git_store.encode(updated))
            output.write(b"hold_reason=http_429\n")
        observed = []
        def observe(reason):
            final_head = batch.remote.remote_head(self.repo)
            self.assertNotEqual(final_head, reserved)
            self.assertIsNone(batch.shared.load(self.repo, final_head)[0]["reservation"])
            observed.append(reason)
        with patch.object(batch.bounded, "run", side_effect=fake_process) as run:
            report = receipt.execute(clock=lambda: NOW+1, observe_hold=observe)
            with self.assertRaises(ValueError):
                receipt.execute(clock=lambda: NOW+2)
            self.assertEqual(run.call_count, 1)
        self.assertEqual(observed, ["http_429"])
        self.assertEqual(report, {"status": "held", "candidateCount": 2,
                                 "qualifiedProofCount": 0, "eventPublicationAllowed": False})
        final = batch.remote.remote_head(self.repo)
        self.assertEqual(set(self.g.git("diff", "--name-only", reserved, final).splitlines()),
                         set(batch.PATHS))
        state, _ = batch.shared.load(self.repo, final)
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7201)
        self.assertIsNone(batch.store.load(self.repo, final)[0]["pilot"]["reservation"])

    def test_interruption_preserves_both_tickets(self):
        receipt = self.acquire()
        reserved = batch.remote.remote_head(self.repo)
        with patch.object(batch.bounded, "run", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                receipt.execute(clock=lambda: NOW+1)
        self.assertEqual(batch.remote.remote_head(self.repo), reserved)
        self.assertIsNotNone(batch.shared.load(self.repo, reserved)[0]["reservation"])
        self.assertIsNotNone(batch.store.load(self.repo, reserved)[0]["pilot"]["reservation"])

    def test_revocation_prevents_all_candidates_without_writing(self):
        path = self.repo / batch.memories.SINGLE_TARGET
        state = batch.memories.single.empty()
        state["revoked"] = sorted("wikidata:"+q for q in
                                   ("Q15920", "Q99"))
        path.write_bytes(batch.git_store.encode(state))
        self.g.git("add", "-A")
        self.g.git("commit", "-m", "revoked fixtures")
        self.g.git("push", "origin", "main")
        self.base = batch.remote.remote_head(self.repo)
        self.assertIsNone(self.acquire())
        self.assertEqual(batch.remote.remote_head(self.repo), self.base)

    def test_invalid_completion_cannot_drop_attempts(self):
        receipt = self.acquire()
        envelope, _ = batch.store.load(self.repo, receipt.base)
        after = copy.deepcopy(envelope)
        after["pilot"]["reservation"] = None
        after["pilot"]["attempts"] = {}
        with self.assertRaises(ValueError):
            batch.validate_completion(envelope, after, receipt.ticket,
                                      archive_date=DAY, expected_sha=self.sha, now=NOW+1)

    def test_expired_pair_recovers_atomically_without_replay(self):
        receipt = self.acquire()
        reserved = receipt.base
        with self.assertRaises(ValueError):
            batch.recover(self.repo, reserved, now=NOW+1)
        final = batch.recover(self.repo, reserved, now=NOW+3600)
        self.assertEqual(set(self.g.git("diff", "--name-only", reserved, final).splitlines()),
                         set(batch.PATHS))
        state, _ = batch.shared.load(self.repo, final)
        envelope, _ = batch.store.load(self.repo, final)
        self.assertIsNone(state["reservation"])
        self.assertIsNone(envelope["pilot"]["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7200)
        self.assertEqual(envelope["pilot"]["nextAllowedAt"], NOW+7200)
        with patch.object(batch.bounded, "run") as run:
            with self.assertRaises(ValueError):
                receipt.execute(clock=lambda: NOW+3601)
            run.assert_not_called()

    def test_untrusted_worker_output_never_exposed(self):
        receipt = self.acquire()
        observed = []
        def fake_process(argv, *, cwd, output, timeout, env):
            source = Path(argv[argv.index("--reserved")+1])
            target = Path(argv[argv.index("--result")+1])
            updated = batch.git_store.decode(source.read_bytes())
            state = updated["pilot"]
            ticket = state["reservation"]
            for key in ticket["keys"]:
                state["attempts"][key] = {"status":"held","retryAt":NOW+7200}
            state.update(reservation=None,nextAllowedAt=NOW+7200)
            target.write_bytes(batch.git_store.encode(updated))
            output.write(b"hold_reason=http_429\nconfidential unexpected text")
        with patch.object(batch.bounded,"run",side_effect=fake_process):
            report = receipt.execute(clock=lambda: NOW+1, observe_hold=observed.append)
        self.assertEqual(report["status"],"held")
        self.assertEqual(observed,["diagnostic_unavailable"])
        self.assertIsNone(batch.shared.load(self.repo,batch.remote.remote_head(self.repo))[0]["reservation"])


    def test_bulk_commits_public_admission_before_private_release(self):
        from scripts import music_wikidata_protected_reciprocal as public
        from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
        from test_music_international_admission_contract import WD, MB, external
        receipt = self.acquire()
        reserved = receipt.base
        q,m = batch.scheduler.split_key(receipt.ticket["keys"][0])
        wd,mb = copy.deepcopy((WD,MB))
        wd["id"],mb["id"] = q,m
        wd["claims"]["P434"] = [external(m)]
        mb["relations"][0]["url"]["resource"] = batch.bulk.contract.WIKIDATA+q
        mb["genres"] = []
        proof = batch.bulk.contract.verify(wd,mb,expected_qid=q,expected_mbid=m,
                                           genre_attested=genre)
        def fake_process(argv, *, cwd, output, timeout, env):
            def read(flag):
                return batch.git_store.decode(Path(argv[argv.index(flag)+1]).read_bytes())
            def write(flag,value):
                Path(argv[argv.index(flag)+1]).write_bytes(batch.git_store.encode(value))
            envelope = read("--reserved")
            inputs = read("--bulk-input")
            builder = batch.bulk.BulkAdmission(inputs["public"],inputs["single"],
                         receipt.ticket,now=NOW,genre_attested=genre)
            builder.observe(wd,mb)
            state = copy.deepcopy(envelope["pilot"])
            for key in receipt.ticket["keys"]:
                accepted = key == batch.scheduler.pair_key(q,m)
                state["attempts"][key] = {
                    "status":"qualified" if accepted else "unconfirmed",
                    "retryAt":NOW if accepted else NOW+batch.scheduler.REVIEW_COOLDOWN}
            state["reservation"] = None
            report = {"schema":batch.store.REPORT_SCHEMA,"sourceSha256":self.sha,
                      "archiveDate":DAY.isoformat(),"observedOn":DAY.isoformat(),
                      "candidatePairs":2,"rowsScanned":2,"identityMatches":1,
                      "qualifiedProofCount":1,"unconfirmedCount":1,
                      "privateProofs":[proof],"requiresEditorialAdmission":True,
                      "eventPublicationAllowed":False,"commercialReuseCleared":False}
            write("--result",batch.store.completed_envelope(envelope,state,report,
                  receipt.ticket,now=NOW,archive_date=DAY,expected_sha=self.sha))
            write("--bulk-output",builder.result())
        def commit_public(repo,base,expected):
            self.assertEqual(batch.remote.remote_head(self.repo),reserved)
            self.assertIsNotNone(batch.shared.load(self.repo,reserved)[0]["reservation"])
            self.public_base = self.fixture.public.commit()
            self.assertEqual(batch.preflight.publisher.load(repo,self.public_base),expected)
            return self.public_base
        with patch.object(batch.bounded,"run",side_effect=fake_process), \
             patch.object(public,"commit_public",side_effect=commit_public) as commit:
            report = receipt.execute(clock=lambda:NOW+1,bulk_admissions=True)
        self.assertEqual(commit.call_count,1)
        self.assertEqual(report["durableAdmissionsAdded"],1)
        self.assertEqual(report["qualifiedProofCount"],1)
        self.assertEqual(set(batch.preflight.publisher.load(self.public,self.public_base)
                             ["admissions"]["artists"]),{q})
        final = batch.remote.remote_head(self.repo)
        self.assertIsNone(batch.shared.load(self.repo,final)[0]["reservation"])
        self.assertIsNone(batch.store.load(self.repo,final)[0]["pilot"]["reservation"])

    def test_bulk_hold_cannot_commit_public_registry(self):
        from scripts import music_wikidata_protected_reciprocal as public
        receipt = self.acquire()
        def fake_process(argv, *, cwd, output, timeout, env):
            def read(flag):
                return batch.git_store.decode(Path(argv[argv.index(flag)+1]).read_bytes())
            def write(flag,value):
                Path(argv[argv.index(flag)+1]).write_bytes(batch.git_store.encode(value))
            updated = read("--reserved")
            state = updated["pilot"]
            for key in receipt.ticket["keys"]:
                state["attempts"][key] = {"status":"held","retryAt":NOW+7200}
            state.update(reservation=None,nextAllowedAt=NOW+7200)
            write("--result",updated)
            write("--bulk-output",read("--bulk-input")["public"])
            output.write(b"hold_reason=http_429\\n")
        with patch.object(batch.bounded,"run",side_effect=fake_process), \
             patch.object(public,"commit_public") as commit:
            report = receipt.execute(clock=lambda:NOW+1,bulk_admissions=True)
        self.assertEqual(report["status"],"held")
        self.assertEqual(report["durableAdmissionsAdded"],0)
        commit.assert_not_called()
