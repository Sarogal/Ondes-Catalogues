"""Git-only offline tests of the trusted Publisher storage boundary."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import music_publisher_registry_git as storage
from scripts.concerts_cloud_sync import generic_publisher_genre_attested

CAT = {"schemaVersion": 1,
       "artists": [{"id": "a", "name": "Example Band"}],
       "events": [{"id": "old", "title": "Example Band", "artistIds": ["a"],
                   "genres": ["Death Metal"], "status": "confirmed"}]}
ROTATED = {"schemaVersion": 1, "artists": [], "events": []}


class GitStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Publisher fixture")
        self.put(storage.CATALOGUE_PATH, CAT)
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       stderr=subprocess.DEVNULL).decode().strip()

    def put(self, path, value):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(storage.encode(value))

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-m", "fixture")
        sha = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", sha)
        return sha

    def prepare(self, sha=None, bootstrap=False):
        return storage.prepare(self.root, sha or self.git("rev-parse", "HEAD"),
                               genre_attested=generic_publisher_genre_attested,
                               allow_bootstrap=bootstrap)

    def test_explicit_bootstrap_and_worktree_is_not_authority(self):
        with self.assertRaises(ValueError):
            self.prepare()
        self.put(storage.CATALOGUE_PATH, ROTATED)
        self.put(storage.STATE_PATH, {"status": "accepted"})
        envelope = self.prepare(bootstrap=True)
        self.assertEqual(envelope["sourceCommit"], self.base)
        self.assertEqual(len(envelope["registry"]["snapshot"]["events"]), 1)
        self.assertFalse(envelope["eventPublicationAllowed"])

    def test_committed_state_survives_rotation_and_noop_is_stable(self):
        initial = self.prepare(bootstrap=True)
        self.put(storage.STATE_PATH, initial)
        self.commit()
        self.assertEqual(self.prepare(), initial)
        self.put(storage.CATALOGUE_PATH, ROTATED)
        rotated = self.commit()
        result = self.prepare()
        self.assertEqual(result["sourceCommit"], rotated)
        self.assertEqual(result["registry"], initial["registry"])
        self.assertEqual(result, self.prepare())

    def test_missing_state_after_deletion_is_not_bootstrap(self):
        self.put(storage.STATE_PATH, self.prepare(bootstrap=True))
        self.commit()
        (self.root / storage.STATE_PATH).unlink()
        self.commit()
        with self.assertRaises(ValueError):
            self.prepare(bootstrap=True)

    def test_wrong_anchor_or_stale_remote_ref_rejected(self):
        with self.assertRaises(ValueError):
            self.prepare("0" * 40, bootstrap=True)
        self.put(storage.CATALOGUE_PATH, ROTATED)
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        with self.assertRaises(ValueError):
            self.prepare(bootstrap=True)

    def test_false_source_blob_and_symlink_are_rejected(self):
        initial = self.prepare(bootstrap=True)
        forged = copy.deepcopy(initial)
        forged["sourceCatalogueBlob"] = "0" * 40
        self.put(storage.STATE_PATH, forged)
        self.commit()
        with self.assertRaises(ValueError):
            self.prepare()
        target = self.root / storage.STATE_PATH
        target.unlink()
        target.symlink_to(self.root / storage.CATALOGUE_PATH)
        self.commit()
        with self.assertRaises(ValueError):
            self.prepare()

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaises(ValueError):
            storage.decode(b'{"schema":1,"schema":2}')


if __name__ == "__main__":
    unittest.main()
