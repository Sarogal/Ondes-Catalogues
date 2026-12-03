"""Protected reciprocal adapter; two real local bare repositories, no API."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_protected_reciprocal as protected
import test_music_wikidata_remote_lease as fixtures
from test_music_international_admission_contract import WD, MB, Q, M

NOW = fixtures.NOW
HINTS = [{"wikidataId": Q, "musicbrainzId": M}]


class ProtectedReciprocalTests(unittest.TestCase):
    def setUp(self):
        self.private = fixtures.RemoteLeaseTests()
        self.private.setUp()
        self.addCleanup(self.private.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.public = root / "public"
        self.public.mkdir()
        self.bare = root / "public.git"
        self.git = protected.git_store.git
        self.git(root, "init", "--bare", "--initial-branch=main", str(self.bare))
        self.git(self.public, "init", "-b", "main")
        self.git(self.public, "config", "user.name", "Fixture")
        self.git(self.public, "config", "user.email", "fixture@example.invalid")
        self.git(self.public, "remote", "add", "origin", str(self.bare))
        self.git(self.public, "commit", "--allow-empty", "-m", "fixture")
        self.git(self.public, "push", "-u", "origin", "main")
        self.base = protected.remote.remote_head(self.public)
        allowed = patch.object(protected.preflight, "PUBLIC_ORIGINS", {str(self.bare)})
        allowed.start()
        self.addCleanup(allowed.stop)
        batch_path = self.private.repo / protected.preflight.batch.TARGET
        batch_path.write_bytes(protected.git_store.encode(protected.preflight.batch.empty()))
        self.git(self.private.repo, "add", "--", protected.preflight.batch.TARGET)
        self.git(self.private.repo, "commit", "-m", "initialized batch fixture")
        self.git(self.private.repo, "push", "origin", "main")
        self.private.base = protected.remote.remote_head(self.private.repo)
        self.receipt = protected.remote.acquire(self.private.repo, self.private.base,
                          "reciprocal_admission", now=NOW, external_hold_until=0)
        self.private_reserved = protected.remote.remote_head(self.private.repo)

    def fake_process(self, argv, *, cwd, output, timeout, env):
        self.assertEqual(timeout, 180)
        self.assertEqual(cwd, self.public)
        self.assertNotIn("GIT_CONFIG_VALUE_0", env)
        head = protected.remote.remote_head(self.public)
        self.assertEqual(argv[argv.index("--main-sha")+1], head)
        state = protected.publisher.load(self.public, head)
        self.assertIsNotNone(state["reservation"])
        self.assertEqual(protected.remote.remote_head(self.private.repo), self.private_reserved)
        updated = copy.deepcopy(state)
        key = state["reservation"]["key"]
        updated["reservation"] = None
        updated["attempts"][key] = {"status": "unconfirmed", "retryAt": NOW+86400}
        protected.publisher.write(self.public, head, updated)

    def test_public_result_committed_before_private_release(self):
        with patch.object(protected.bounded, "run", side_effect=self.fake_process) as run:
            report = protected.execute(self.receipt, self.public, self.base, HINTS,
                                       clock=lambda: NOW+1)
        self.assertEqual(report["status"], "unconfirmed")
        self.assertEqual(run.call_count, 1)
        final = protected.publisher.load(self.public, protected.remote.remote_head(self.public))
        self.assertIsNone(final["reservation"])
        self.assertEqual(final["attempts"][protected.scheduler.pair_key(Q,M)]["status"], "unconfirmed")
        private = self.private.repo
        gate, _ = protected.remote.storage.load(private, protected.remote.remote_head(private))
        self.assertIsNone(gate["reservation"])
        self.assertFalse(report["eventPublicationAllowed"])

    def test_interruption_preserves_both_reservations(self):
        with patch.object(protected.bounded, "run", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                protected.execute(self.receipt, self.public, self.base, HINTS, clock=lambda: NOW+1)
        final = protected.publisher.load(self.public, protected.remote.remote_head(self.public))
        self.assertIsNotNone(final["reservation"])
        self.assertEqual(protected.remote.remote_head(self.private.repo), self.private_reserved)
        with self.assertRaises(ValueError):
            protected.execute(self.receipt, self.public, self.base, HINTS, clock=lambda: NOW+2)

    def test_scheduled_guard_prevents_unqualified_network(self):
        with patch.object(protected.bounded, "run") as run:
            report = protected.execute(self.receipt, self.public, self.base, HINTS,
                                       clock=lambda: NOW+1, scheduled=True)
        run.assert_not_called()
        self.assertEqual(report["status"], "pilot_not_qualified")
        self.assertEqual(protected.remote.remote_head(self.public), self.base)

    def test_unrelated_public_file_blocks_commit(self):
        state, _ = protected.scheduler.reserve(protected.scheduler.empty(), HINTS, now=NOW)
        protected.publisher.write(self.public, self.base, state)
        (self.public / "unrelated.txt").write_text("fixture")
        with self.assertRaises(ValueError):
            protected.commit_public(self.public, self.base, state)
        self.assertEqual(protected.remote.remote_head(self.public), self.base)

    def test_completion_cannot_change_another_attempt_or_revoke(self):
        state, ticket = protected.scheduler.reserve(protected.scheduler.empty(), HINTS, now=NOW)
        updated = copy.deepcopy(state)
        updated["reservation"] = None
        updated["attempts"][ticket["key"]] = {"status": "unconfirmed", "retryAt": NOW+86400}
        self.assertEqual(protected.validate_result(state, updated, ticket), "unconfirmed")
        updated["admissions"]["revokedWikidataIds"] = [Q]
        with self.assertRaises(ValueError):
            protected.validate_result(state, updated, ticket)

    def test_expiry_before_network_preserves_public_reservation(self):
        times = iter((NOW+1, NOW+1, NOW+1, NOW+protected.gate.TTL))
        with patch.object(protected.bounded, "run") as run:
            with self.assertRaises(ValueError):
                protected.execute(self.receipt, self.public, self.base, HINTS,
                                  clock=lambda: next(times))
            run.assert_not_called()
        final = protected.publisher.load(self.public, protected.remote.remote_head(self.public))
        self.assertIsNotNone(final["reservation"])
        self.assertEqual(protected.remote.remote_head(self.private.repo), self.private_reserved)

    def interrupted(self):
        with patch.object(protected.bounded, "run", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                protected.execute(self.receipt, self.public, self.base, HINTS,
                                  clock=lambda: NOW+1)
        return protected.remote.remote_head(self.public)

    def test_expired_pair_recovers_public_before_private_without_network(self):
        head = self.interrupted()
        original = protected.remote.recover
        def verify_public(repo, base, *, now):
            state = protected.publisher.load(self.public,
                          protected.remote.remote_head(self.public))
            self.assertIsNone(state["reservation"])
            self.assertEqual(state["nextAllowedAt"], now+3600)
            return original(repo, base, now=now)
        with patch.object(protected.remote, "recover", side_effect=verify_public), \
                patch.object(protected.bounded, "run") as run:
            report = protected.recover(self.public, head, self.private.repo,
                                       self.private_reserved, now=NOW+3601)
            run.assert_not_called()
        self.assertEqual(report["status"], "recovered")
        state = protected.remote.storage.load(self.private.repo,
                         protected.remote.remote_head(self.private.repo))[0]
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"], NOW+7201)

    def test_one_unexpired_reservation_refuses_both_writes(self):
        head = self.interrupted()
        with self.assertRaises(ValueError):
            protected.recover(self.public, head, self.private.repo,
                              self.private_reserved, now=NOW+3600)
        self.assertEqual(protected.remote.remote_head(self.public), head)
        self.assertEqual(protected.remote.remote_head(self.private.repo), self.private_reserved)

    def test_interrupted_recovery_leaves_only_shared_reservation(self):
        head = self.interrupted()
        with patch.object(protected.remote, "recover", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                protected.recover(self.public, head, self.private.repo,
                                  self.private_reserved, now=NOW+3601)
        state = protected.publisher.load(self.public, protected.remote.remote_head(self.public))
        self.assertIsNone(state["reservation"])
        self.assertEqual(protected.remote.remote_head(self.private.repo), self.private_reserved)
        # Later shared-only recovery cannot replay the public request.
        final = protected.remote.recover(self.private.repo, self.private_reserved, now=NOW+3602)
        self.assertIsNone(protected.remote.storage.load(self.private.repo, final)[0]["reservation"])
