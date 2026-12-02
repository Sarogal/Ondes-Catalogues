"""Real Git and tar.xz fixtures, without network or production credentials."""
import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_match_storage as storage
from scripts import musicbrainz_match_history as history
from test_musicbrainz_artist_dump import artist, M, N
from test_musicbrainz_wikidata_research_batch import row, state

DAY = dt.date(2026, 12, 2)


class MatchStorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "private"
        self.repo.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("remote", "add", "origin", "https://github.com/Sarogal/GrossesOndes.git")
        self.source = self.repo / storage.SOURCE
        self.target = self.repo / storage.TARGET
        self.source.parent.mkdir(parents=True)
        self.source.write_text(json.dumps(state(row("Q15920", [M]), row("Q99", [N]))),
                               encoding="utf-8")
        self.base = self.commit()
        self.archive = Path(folder.name) / "artist.tar.xz"
        payload = json.dumps(artist()).encode() + b"\n"
        with tarfile.open(self.archive, "w:xz") as tar:
            info = tarfile.TarInfo("mbdump/artist")
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
        self.sha = dump.digest(self.archive)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.DEVNULL).decode().strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-m", "fixture")
        base = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", base)
        return base

    def run_storage(self, mode="preview", **kwargs):
        return storage.run(self.repo, self.base, self.archive,
                           kwargs.get("sha", self.sha), today=DAY, mode=mode)

    def test_preview_then_bootstrap_only_fixed_target(self):
        raw = self.source.read_bytes()
        preview = self.run_storage()
        self.assertEqual(preview["matchedPairsCount"], 1)
        self.assertFalse(preview["historyWritten"])
        self.assertFalse(self.target.exists())
        report = self.run_storage("bootstrap")
        self.assertTrue(report["historyWritten"])
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertEqual(self.git("status", "--porcelain"), "?? " + storage.TARGET)
        saved = json.loads(self.target.read_bytes())
        history.validate(saved)
        self.assertEqual(saved["latest"]["inputSha256"], hashlib.sha256(raw).hexdigest())
        self.assertNotIn("private-name", self.target.read_text())
        self.assertEqual(self.source.read_bytes(), raw)

    def test_refresh_idempotent_after_commit(self):
        self.run_storage("bootstrap")
        self.base = self.commit()
        raw = self.target.read_bytes()
        report = self.run_storage("refresh")
        self.assertFalse(report["historyChanged"])
        self.assertFalse(report["historyWritten"])
        self.assertEqual(self.target.read_bytes(), raw)
        self.assertEqual(self.git("status", "--porcelain"), "")
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap")

    def test_deleted_history_cannot_be_reinitialized(self):
        self.run_storage("bootstrap")
        self.base = self.commit()
        self.target.unlink()
        self.base = self.commit()
        for mode in ("preview", "bootstrap", "refresh"):
            with self.assertRaises(ValueError):
                self.run_storage(mode)
        self.assertFalse(self.target.exists())

    def test_wrong_remote_dirty_checkout_and_bad_archive_refused(self):
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap", sha="0" * 64)
        self.assertFalse(self.target.exists())
        self.source.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap")
        self.git("checkout", "--", storage.SOURCE)
        self.git("remote", "set-url", "origin", "https://github.com/Sarogal/Ondes-Catalogues.git")
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap")
        self.assertFalse(self.target.exists())

    def test_concurrent_ref_change_refuses_write(self):
        real = storage.research.reconcile
        def moved(*args, **kwargs):
            result = real(*args, **kwargs)
            self.git("update-ref", "-d", "refs/remotes/origin/main")
            return result
        with patch.object(storage.research, "reconcile", side_effect=moved):
            with self.assertRaises(ValueError):
                self.run_storage("bootstrap")
        self.assertFalse(self.target.exists())


    def test_sparse_checkout_matches_actions_worktree(self):
        # The actual runner uses non-cone sparse patterns, not a full tree.
        outside = self.repo / "unrelated.txt"
        outside.write_text("outside scope")
        self.base = self.commit()
        self.git("sparse-checkout", "set", "--no-cone",
                 "/" + storage.SOURCE, "/" + storage.TARGET)
        self.assertFalse(outside.exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        result = self.run_storage("preview")
        self.assertEqual(result["matchedPairsCount"], 1)
        self.assertFalse(self.target.exists())
        self.run_storage("bootstrap")
        self.base = self.commit()
        self.assertFalse(self.run_storage("refresh")["historyWritten"])

    def test_diagnostics_are_fixed_stage_not_raw_exception(self):
        with patch.object(storage, "committed_bytes", side_effect=ValueError("private text")):
            with self.assertRaisesRegex(storage.StorageRefused, "^source_blob$"):
                self.run_storage()
        with patch.object(storage.research, "reconcile", side_effect=ValueError("private text")):
            with self.assertRaisesRegex(storage.StorageRefused, "^research_and_archive_scan$"):
                self.run_storage()
