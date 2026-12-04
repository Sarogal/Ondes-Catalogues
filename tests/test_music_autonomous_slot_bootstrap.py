"""Offline tests against a local bare Git remote."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_autonomous_slot_bootstrap as bootstrap
from scripts import music_autonomous_slot_storage as storage
from scripts import music_autonomous_slot_guard as guard

git = storage.git_store.git


class SlotBootstrapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "work"
        self.remote = self.root / "private.git"
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        git(self.root, "clone", str(self.remote), str(self.repo))
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        self.target = self.repo / storage.TARGET
        self.target.parent.mkdir(parents=True)
        (self.target.parent / "anchor.json").write_text("{}")
        self.commit("initial fixture")
        allowed = patch.object(storage.match, "ORIGINS", {str(self.remote)})
        allowed.start()
        self.addCleanup(allowed.stop)

    def commit(self, msg):
        git(self.repo, "add", "--all")
        git(self.repo, "commit", "-m", msg)
        git(self.repo, "push", "origin", "HEAD:refs/heads/main")

    def head(self):
        return storage.remote.remote_head(self.repo)

    def run_bootstrap(self, **kw):
        return bootstrap.run(self.repo, self.head(), **kw)

    def initialize(self):
        return self.run_bootstrap(mode="initialize", confirmation=bootstrap.CONFIRMATION)

    def test_preview_never_writes(self):
        before = self.head()
        report = self.run_bootstrap()
        self.assertTrue(report["missing"])
        self.assertFalse(report["initialized"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.head(), before)
        self.assertFalse(git(self.repo,"status","--porcelain").strip())

    def test_explicit_initialization_and_idempotence(self):
        before = self.head()
        self.assertTrue(self.initialize()["initialized"])
        after = self.head()
        self.assertNotEqual(before, after)
        self.assertEqual(storage.Store(self.repo, after).read()[1], guard.empty())
        self.assertEqual(git(self.repo,"diff","--name-only",before,after).decode().splitlines(),
                         [storage.TARGET])
        self.assertTrue(self.initialize()["alreadyInitialized"])
        self.assertEqual(self.head(), after)

    def test_confirmation_mandatory(self):
        before = self.head()
        for value in (None, "wrong"):
            with self.assertRaises(ValueError):
                self.run_bootstrap(mode="initialize", confirmation=value)
        self.assertEqual(self.head(), before)

    def test_deleted_ledger_never_reinitialized(self):
        self.initialize()
        self.target.unlink()
        self.commit("fixture deletion")
        before = self.head()
        for args in ({}, {"mode":"initialize","confirmation":bootstrap.CONFIRMATION}):
            with self.assertRaises(ValueError):
                self.run_bootstrap(**args)
        self.assertEqual(self.head(), before)

    def test_dirty_checkout_refused(self):
        (self.repo / "dirty.txt").write_text("dirty")
        with self.assertRaises(ValueError):
            self.initialize()
        self.assertFalse(self.target.exists())

    def test_existing_nonempty_ledger_not_rewritten(self):
        self.initialize()
        slot = guard.slot_at(1796380000)
        store = storage.Store(self.repo, self.head())
        self.assertTrue(guard.acquire(store, clock=lambda:slot+120,
                        created_at=slot+60, run_id=10, attempt=1, trigger="schedule")[0])
        before = self.head()
        self.assertTrue(self.initialize()["alreadyInitialized"])
        self.assertEqual(self.head(), before)
        self.assertEqual(storage.Store(self.repo, before).read()[1]["lastClaim"]["runId"],10)

if __name__ == "__main__":
    unittest.main()
