"""Private bootstrap uses real committed Git fixtures, no network."""
import unittest
from unittest.mock import patch

from scripts import music_pilot_memory_bootstrap as boot
import test_musicbrainz_match_storage as fixtures


class PilotMemoryBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MatchStorageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.repo = self.fixture.repo
        self.base = self.fixture.base

    def run_boot(self, mode="preview"):
        return boot.run(self.repo, self.base, mode=mode)

    def commit(self):
        self.base = self.fixture.commit()

    def test_preview_creates_nothing(self):
        report = self.run_boot()
        self.assertEqual(report["missingMemories"], 3)
        self.assertEqual(report["preparedNewFiles"], 0)
        self.assertFalse(report["networkQualificationAllowed"])
        self.assertEqual(self.fixture.git("status", "--porcelain"), "")

    def test_bootstrap_only_three_paths_and_idempotent_after_commit(self):
        report = self.run_boot("bootstrap")
        self.assertEqual(report["preparedNewFiles"], 3)
        self.assertEqual(set(self.fixture.git("status", "--porcelain").splitlines()),
                         {"?? " + p for p in boot.TARGETS})
        self.commit()
        self.assertEqual(self.run_boot()["initializedMemories"], 3)
        self.assertEqual(self.run_boot("bootstrap")["preparedNewFiles"], 0)
        self.assertEqual(self.fixture.git("status", "--porcelain"), "")
        state, raw = boot.single_load(self.repo, self.base)
        self.assertEqual(state, boot.single.empty())
        self.assertTrue(raw)

    def test_partial_initialization_refused(self):
        boot.shared.bootstrap(self.repo, self.base)
        self.commit()
        with self.assertRaises(ValueError):
            self.run_boot("bootstrap")
        self.assertFalse((self.repo / boot.SINGLE_TARGET).exists())

    def test_deleted_memory_never_reinitialized(self):
        self.run_boot("bootstrap")
        self.commit()
        (self.repo / boot.SINGLE_TARGET).unlink()
        self.commit()
        for mode in ("preview", "bootstrap"):
            with self.assertRaises(ValueError):
                self.run_boot(mode)

    def test_failure_after_local_write_does_not_authorize_operation(self):
        original = boot.match.write_atomic
        def fail_second(target, payload):
            if target == self.repo / boot.shared.TARGET:
                raise OSError("fixture failure")
            original(target, payload)
        with patch.object(boot.match, "write_atomic", side_effect=fail_second):
            with self.assertRaises(OSError):
                self.run_boot("bootstrap")
        with self.assertRaises(ValueError):
            self.run_boot()
        self.assertEqual(self.fixture.git("rev-parse", "HEAD"), self.base)

    def test_sparse_checkout_with_existing_anchor_supports_bootstrap(self):
        # The runner initially checked out only the three absent files.
        self.fixture.git("sparse-checkout", "set", "--no-cone",
                         *("/" + p for p in boot.TARGETS))
        self.assertFalse((self.repo / boot.SINGLE_TARGET).parent.exists())
        with self.assertRaises(ValueError):
            self.run_boot()
        # The existing private research blob materializes the parent directory.
        self.fixture.git("sparse-checkout", "set", "--no-cone",
                         "/" + boot.match.SOURCE,
                         *("/" + p for p in boot.TARGETS))
        self.assertEqual(self.run_boot()["missingMemories"], 3)
        self.assertEqual(self.run_boot("bootstrap")["preparedNewFiles"], 3)
        self.assertEqual(set(self.fixture.git("status", "--porcelain").splitlines()),
                         {"?? " + p for p in boot.TARGETS})
        self.commit()
        self.assertEqual(self.run_boot()["initializedMemories"], 3)
