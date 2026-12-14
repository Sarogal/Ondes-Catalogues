"""Exercise real Git non-fast-forward races against a temporary bare remote."""
import concurrent.futures
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "common"))
from ondes_origin_cadence import Coordinator, origin_key
from ondes_cadence_git_store import GitOriginStore, GitStoreError, encode, ref_for

A = "https://rockfest.fr/programme"
B = "https://otherfest.fr/programme"


@unittest.skipUnless(shutil.which("git"), "Git required")
class GitCadenceTests(unittest.TestCase):
    def git(self, repo, *args, data=None):
        return subprocess.run(["git", "-C", str(repo), *args], input=data,
                              capture_output=True, check=True, timeout=15).stdout

    def init_local(self, name):
        repo = self.root / name
        repo.mkdir()
        self.git(repo, "init", "--object-format=sha1")
        self.git(repo, "config", "user.name", "Ondes test")
        self.git(repo, "config", "user.email", "test@example.invalid")
        self.git(repo, "remote", "add", "origin", str(self.remote))
        return repo

    def provision(self, key):
        blob = self.git(self.one_repo, "hash-object", "-w", "--stdin",
                        data=encode(key, None)).strip()
        tree = self.git(self.one_repo, "mktree",
                        data=b"100644 blob " + blob + b"\tcadence.json\n").strip()
        commit = self.git(self.one_repo, "commit-tree", tree.decode(),
                          "-m", "genesis").strip().decode()
        self.git(self.one_repo, "push", "origin", commit + ":" + ref_for(key))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / "remote.git"
        self.remote.mkdir()
        self.git(self.remote, "init", "--bare", "--object-format=sha1")
        self.git(self.remote, "config", "receive.denyNonFastForwards", "true")
        self.git(self.remote, "config", "receive.denyDeletes", "true")
        self.one_repo = self.init_local("one")
        self.two_repo = self.init_local("two")
        self.keys = [origin_key(A), origin_key(B)]
        for key in self.keys:
            self.provision(key)
        self.now = 1_000_000

    def store(self, repo, cls=GitOriginStore):
        return cls(repo, keys=self.keys, clock=lambda: self.now)

    def test_independent_origins_and_shared_cooldown(self):
        one, two = Coordinator(self.store(self.one_repo)), Coordinator(self.store(self.two_repo))
        first = one.reserve(A, interval_seconds=3, lease_ms=10000)
        self.assertEqual(first.reason, "reserved")
        self.assertEqual(two.reserve(A, interval_seconds=0, lease_ms=10000).reason,
                         "origin_busy")
        self.assertEqual(two.reserve(B, interval_seconds=0, lease_ms=10000).reason,
                         "reserved")
        self.assertTrue(one.complete(first.reservation))
        self.now += 2999
        self.assertEqual(two.reserve(A, interval_seconds=0, lease_ms=10000).reason,
                         "cadence_deferred")
        self.now += 1
        self.assertEqual(two.reserve(A, interval_seconds=0, lease_ms=10000).reason,
                         "reserved")

    def test_command_cost_and_read_only_orphan_diagnostic(self):
        store = self.store(self.one_repo)
        coordinator = Coordinator(store)
        previous = store.metrics()

        def measured(name, action, expected):
            nonlocal previous
            result = action()
            current = store.metrics()
            delta = {k: current[k] - previous[k] for k in current}
            previous = current
            self.assertEqual(delta["remoteCommands"], expected)
            self.assertEqual(delta["failedCommands"], 0)
            self.assertGreater(delta["remoteElapsedNs"], 0)
            print("CADENCE_COST", name, delta, flush=True)
            return result

        first = measured("reserve", lambda: coordinator.reserve(
            A, interval_seconds=3, lease_ms=1000), 5)
        self.assertIsNotNone(first.reservation)
        measured("busy", lambda: coordinator.reserve(
            A, interval_seconds=0, lease_ms=1000), 2)
        self.now += 1000
        observed = measured("expired_observation", lambda: coordinator.observe(A), 2)
        self.assertEqual(observed, {"status": "expired_stop_unconfirmed",
                                    "remainingMs": None})
        self.assertTrue(measured("complete", lambda: coordinator.complete(
            first.reservation), 5))
        self.assertEqual(measured("cooldown_observation", lambda: coordinator.observe(A), 2),
                         {"status": "cadence_deferred", "remainingMs": 3000})
        self.now += 3000
        self.assertEqual(measured("idle_observation", lambda: coordinator.observe(A), 2),
                         {"status": "idle", "remainingMs": 0})
        self.assertEqual(set(store.metrics()), {"localCommands", "remoteCommands",
                         "failedCommands", "remoteElapsedNs", "localElapsedNs"})

    def test_real_competing_pushes_only_one_grant(self):
        barrier = threading.Barrier(2)
        class RacingStore(GitOriginStore):
            def git(self, *args, data=None):
                if args[0] == "push":
                    barrier.wait(timeout=10)
                return super().git(*args, data=data)
        def reserve(repo):
            try:
                return Coordinator(self.store(repo, RacingStore)).reserve(
                    A, interval_seconds=3, lease_ms=10000).reason
            except GitStoreError:
                return "unconfirmed"
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(reserve, self.one_repo)
            second = pool.submit(reserve, self.two_repo)
            self.assertCountEqual([first.result(timeout=30), second.result(timeout=30)],
                                  ["reserved", "unconfirmed"])
        self.assertEqual(Coordinator(self.store(self.one_repo)).reserve(
            A, interval_seconds=0, lease_ms=10000).reason, "origin_busy")

    def test_missing_or_unprovisioned_origin_never_bootstraps(self):
        store = self.store(self.one_repo)
        with self.assertRaises(GitStoreError):
            Coordinator(store).reserve("https://thirdfest.fr/", interval_seconds=0, lease_ms=1000)
        missing_key = origin_key("https://missingfest.fr/")
        missing = Coordinator(GitOriginStore(self.one_repo, keys=[missing_key],
                                            clock=lambda: self.now))
        with self.assertRaises(GitStoreError):
            missing.reserve("https://missingfest.fr/", interval_seconds=0, lease_ms=1000)

    def test_expired_unknown_stop_not_reassigned(self):
        one, two = Coordinator(self.store(self.one_repo)), Coordinator(self.store(self.two_repo))
        first = one.reserve(A, interval_seconds=2, lease_ms=1000).reservation
        self.now += 100000
        self.assertEqual(two.reserve(A, interval_seconds=0, lease_ms=1000).reason,
                         "expired_stop_unconfirmed")
        self.assertTrue(one.complete(first))
        self.assertEqual(two.reserve(A, interval_seconds=0, lease_ms=1000).reason,
                         "cadence_deferred")

    def test_empty_state_cannot_reset_existing_history(self):
        store = self.store(self.one_repo)
        key = origin_key(A)
        base = store.remote_head(ref_for(key))
        store.git("fetch", "--no-tags", "origin", ref_for(key))
        tree = store.sha(store.git("rev-parse", base + "^{tree}"))
        forged = store.sha(store.git("commit-tree", tree, "-p", base,
                                     "-m", "invalid reset"))
        store.git("push", "origin", forged + ":" + ref_for(key))
        with self.assertRaisesRegex(GitStoreError, "reset refused"):
            Coordinator(store).reserve(A, interval_seconds=0, lease_ms=1000)


if __name__ == "__main__":
    unittest.main()
