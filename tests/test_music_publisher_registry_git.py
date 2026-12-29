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


    def test_bootstrap_recovers_artist_absent_from_current_catalogue(self):
        self.put(storage.CATALOGUE_PATH, ROTATED)
        self.commit()
        state = self.prepare(bootstrap=True)["registry"]
        self.assertEqual(len(state["snapshot"]["events"]), 1)
        self.assertEqual(state["snapshot"]["events"][0]["id"], "old")

    def test_intermediate_correction_cannot_be_skipped_on_bootstrap_or_catchup(self):
        initial = self.prepare(bootstrap=True)
        for incremental in (False, True):
            with self.subTest(incremental=incremental):
                if incremental:
                    # Reuse the pre-correction state with its real old anchor.
                    self.put(storage.STATE_PATH, initial)
                    self.commit()
                corrected = copy.deepcopy(CAT)
                corrected["events"][0]["genres"] = ["Jazz"]
                self.put(storage.CATALOGUE_PATH, corrected)
                self.commit()
                self.put(storage.CATALOGUE_PATH, CAT)
                self.commit()
                self.put(storage.CATALOGUE_PATH, ROTATED)
                self.commit()
                result = self.prepare(bootstrap=not incremental)["registry"]
                self.assertEqual(result["snapshot"]["events"], [])
                self.assertIn("old", result["revokedEventIds"])

    def test_history_deletion_fails_closed_even_after_restoration(self):
        (self.root / storage.CATALOGUE_PATH).unlink()
        self.commit()
        self.put(storage.CATALOGUE_PATH, CAT)
        self.commit()
        with self.assertRaises(ValueError):
            self.prepare(bootstrap=True)

    def test_merged_branch_intermediate_state_is_not_a_main_publication(self):
        self.git("checkout", "-b", "side")
        corrected = copy.deepcopy(CAT)
        corrected["events"][0]["genres"] = ["Jazz"]
        self.put(storage.CATALOGUE_PATH, corrected)
        self.commit()
        side = self.git("rev-parse", "HEAD")
        # A distinct final tree forces a merge publication, without the
        # intermediate non-published correction.
        final = copy.deepcopy(CAT)
        final["events"][0]["date"] = "2027-01-01"
        self.put(storage.CATALOGUE_PATH, final)
        self.commit()
        self.git("checkout", "main")
        self.git("merge", "--no-ff", "side", "-m", "merge")
        base = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", base)
        state = self.prepare(bootstrap=True)["registry"]
        self.assertEqual(len(state["snapshot"]["events"]), 1)
        self.assertEqual(state["revokedEventIds"], [])
        with self.assertRaises(ValueError):
            storage.catalogue_history(self.root, base, side)

    def test_same_final_blob_still_replays_transient_revocation(self):
        initial = self.prepare(bootstrap=True)
        self.put(storage.STATE_PATH, initial)
        self.commit()
        corrected = copy.deepcopy(CAT)
        corrected["events"][0]["status"] = "cancelled"
        self.put(storage.CATALOGUE_PATH, corrected)
        self.commit()
        self.put(storage.CATALOGUE_PATH, CAT)
        self.commit()
        state = self.prepare()
        self.assertEqual(state["sourceCatalogueBlob"], initial["sourceCatalogueBlob"])
        self.assertIn("old", state["registry"]["revokedEventIds"])
        self.assertEqual(state["registry"]["snapshot"]["events"], [])


    def test_bootstrap_preview_writes_nothing_and_explicit_bootstrap_is_idempotent(self):
        from scripts import music_publisher_registry_bootstrap as bootstrap
        target = self.root / storage.STATE_PATH
        preview = bootstrap.run(self.root, self.base, "preview")
        self.assertEqual(preview["eligibleArtists"], 1)
        self.assertFalse(preview["registryWritten"])
        self.assertFalse(target.exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        with self.assertRaises(ValueError):
            bootstrap.run(self.root, self.base, "refresh")
        report = bootstrap.run(self.root, self.base, "bootstrap")
        self.assertTrue(report["registryWritten"])
        self.assertEqual(report["historicalReceipts"], 1)
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"),
                         "?? " + storage.STATE_PATH)
        sha = self.commit()
        original = target.read_bytes()
        with self.assertRaises(ValueError):
            bootstrap.run(self.root, sha, "bootstrap")
        refresh = bootstrap.run(self.root, sha, "refresh")
        self.assertFalse(refresh["registryChanged"])
        self.assertFalse(refresh["registryWritten"])
        self.assertEqual(target.read_bytes(), original)

    def test_bootstrap_refuses_dirty_checkout_and_wrong_base(self):
        from scripts import music_publisher_registry_bootstrap as bootstrap
        self.put("unexpected.json", {})
        with self.assertRaises(ValueError):
            bootstrap.run(self.root, self.base, "bootstrap")
        self.assertFalse((self.root / storage.STATE_PATH).exists())
        (self.root / "unexpected.json").unlink()
        with self.assertRaises(ValueError):
            bootstrap.run(self.root, "0" * 40, "bootstrap")

    def test_refresh_writes_only_registry_and_keeps_revocations(self):
        from scripts import music_publisher_registry_bootstrap as bootstrap
        bootstrap.run(self.root, self.base, "bootstrap")
        self.commit()
        excluded = copy.deepcopy(CAT)
        excluded["events"] = []
        excluded["editorialExclusions"] = [{"eventId": "old"}]
        self.put(storage.CATALOGUE_PATH, excluded)
        sha = self.commit()
        original = (self.root / storage.CATALOGUE_PATH).read_bytes()
        report = bootstrap.run(self.root, sha, "refresh")
        self.assertTrue(report["registryWritten"])
        self.assertEqual(report["revokedEventIdsCount"], 1)
        self.assertEqual(report["eligibleArtists"], 0)
        self.assertEqual((self.root / storage.CATALOGUE_PATH).read_bytes(), original)
        self.assertEqual(self.git("diff", "--name-only"), storage.STATE_PATH)
        state = json.loads((self.root / storage.STATE_PATH).read_text())
        self.assertIn("old", state["registry"]["revokedEventIds"])

    def test_atomic_write_rejects_symlink_parent(self):
        from scripts import music_publisher_registry_bootstrap as bootstrap
        (self.root / "elsewhere").mkdir()
        (self.root / "automation").symlink_to(self.root / "elsewhere", target_is_directory=True)
        with self.assertRaises(ValueError):
            bootstrap.write_state(self.root, b"{}")
        self.assertFalse((self.root / "elsewhere" / "music").exists())


class RegistryWorkflowLockTests(unittest.TestCase):
    def test_refresh_and_concerts_intake_use_same_outer_lock_in_same_order(self):
        workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
        intake = (workflows / "grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        refresh = (workflows / "music-publisher-registry-bootstrap.yml").read_text()
        music = (workflows / "music-wikidata-autonomous-production-pilot.yml").read_text()
        outer = ("concurrency:\n  group: grossesondes-concerts-public-private-intake"
                 "\n  queue: max\n  cancel-in-progress: false")
        inner = ("    concurrency:\n      group: ondes-cloud-publication"
                 "\n      queue: max\n      cancel-in-progress: false")
        for text in (intake, refresh, music):
            self.assertIn(outer, text.split("\njobs:", 1)[0])
        for text in (refresh, music):
            self.assertIn(inner, text.split("\njobs:", 1)[1])
            self.assertLess(text.index(outer), text.index(inner))
        # Neither the daily refresh nor natural concert rotation is moved.
        self.assertIn("cron: '47 4 * * *'", refresh)
        for cron in ("18 7", "11 13", "11 20"):
            self.assertIn("cron: '" + cron + " * * *'", intake)


if __name__ == "__main__":
    unittest.main()
