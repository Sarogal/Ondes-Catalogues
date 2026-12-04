"""Real local bare Git remote; no internet or production credentials."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_autonomous_slot_storage as storage
from scripts import music_autonomous_slot_guard as guard

SLOT = guard.slot_at(1796380000)
git = storage.git_store.git


class SlotStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / "private.git"
        self.repo = self.root / "work"
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        # The bare repository has no main commit until the initial fixture push.
        git(self.root, "clone", str(self.remote), str(self.repo))
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        self.configure(self.repo)
        target = self.repo / storage.TARGET
        target.parent.mkdir(parents=True)
        target.write_bytes(storage.git_store.encode(guard.empty()))
        self.commit(self.repo, "initialize fixture")
        allowed = patch.object(storage.match, "ORIGINS", {str(self.remote)})
        allowed.start()
        self.addCleanup(allowed.stop)
        self.base = storage.remote.remote_head(self.repo)

    def configure(self, repo):
        git(repo, "config", "user.name", "Fixture")
        git(repo, "config", "user.email", "fixture@example.invalid")

    def commit(self, repo, message):
        git(repo, "add", "--all")
        git(repo, "commit", "-m", message)
        git(repo, "push", "origin", "HEAD:refs/heads/main")

    def clone(self):
        other = self.root / "other"
        git(self.root, "clone", "--branch", "main", str(self.remote), str(other))
        self.configure(other)
        return other

    def acquire(self, store, **kw):
        args = dict(clock=lambda:SLOT+120, created_at=SLOT+60, run_id=10,
                    attempt=1, trigger="schedule")
        args.update(kw)
        return guard.acquire(store, **args)

    def test_remote_claim_persisted_and_no_replay_after_new_clone(self):
        store = storage.Store(self.repo, self.base)
        self.assertEqual(self.acquire(store), (True, "claim_confirmed"))
        self.assertNotEqual(store.base, self.base)
        self.assertEqual(git(self.repo, "diff", "--name-only", self.base, store.base)
                         .decode().splitlines(), [storage.TARGET])
        other = self.clone()
        self.assertEqual(self.acquire(storage.Store(other, store.base)),
                         (False, "slot_consumed"))

    def test_competing_stale_checkout_refused(self):
        other = self.clone()
        self.acquire(storage.Store(self.repo, self.base))
        with self.assertRaises(ValueError):
            self.acquire(storage.Store(other, self.base))
        self.assertFalse(git(other, "status", "--porcelain").strip())

    def test_race_at_push_never_overwrites(self):
        other = self.clone()
        real_git = git
        def race(repo, *args):
            if Path(repo) == self.repo and args[:2] == ("push", "origin"):
                (other / "unrelated.txt").write_text("race")
                self.commit(other, "competing writer")
            return real_git(repo, *args)
        with patch.object(storage.git_store, "git", side_effect=race):
            with self.assertRaises(ValueError):
                self.acquire(storage.Store(self.repo, self.base))
        head = storage.remote.remote_head(other)
        self.assertEqual(storage.Store(other,head).read()[1], guard.empty())

    def test_lost_readback_preserves_claim(self):
        real_git = git
        def lost(repo, *args):
            if Path(repo) == self.repo and args[:2] == ("fetch", "--no-tags"):
                raise ValueError("fixture lost readback")
            return real_git(repo, *args)
        with patch.object(storage.git_store, "git", side_effect=lost):
            with self.assertRaises(ValueError):
                self.acquire(storage.Store(self.repo,self.base))
        other = self.clone()
        head = storage.remote.remote_head(other)
        self.assertEqual(self.acquire(storage.Store(other,head)), (False,"slot_consumed"))

    def test_reset_after_claim_refused(self):
        self.acquire(storage.Store(self.repo,self.base))
        (self.repo / storage.TARGET).write_bytes(storage.git_store.encode(guard.empty()))
        self.commit(self.repo, "invalid reset")
        with self.assertRaises(ValueError):
            storage.Store(self.repo,storage.remote.remote_head(self.repo)).read()

    def test_missing_ledger_never_bootstraps(self):
        (self.repo / storage.TARGET).unlink()
        self.commit(self.repo, "invalid deletion")
        with self.assertRaises(ValueError):
            self.acquire(storage.Store(self.repo,storage.remote.remote_head(self.repo)))

    def test_dirty_checkout_refused(self):
        (self.repo / "unrelated.txt").write_text("dirty")
        with self.assertRaises(ValueError):
            self.acquire(storage.Store(self.repo,self.base))

    def test_invalid_transition_refused(self):
        store = storage.Store(self.repo,self.base)
        with self.assertRaises(ValueError):
            store.compare_and_swap(self.base,guard.empty())
        self.assertEqual(storage.remote.remote_head(self.repo),self.base)

if __name__ == "__main__":
    unittest.main()
