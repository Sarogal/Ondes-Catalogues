"""Real Git and archive fixtures, no network or private credentials."""
import datetime as dt
import io
import json
import tarfile
import unittest
from unittest.mock import patch

from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_genre_screen_storage as storage
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import musicbrainz_match_storage as match
import test_musicbrainz_match_storage as fixtures
import test_musicbrainz_batch_genre_screen as genres

DAY = dt.date(2026, 12, 2)


class GenreScreenStorageTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MatchStorageTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        f = self.fixture
        g = genres.BatchGenreScreenTests()
        f.source.write_text(json.dumps(genres.state(g.lead())), encoding="utf-8")
        f.base = f.commit()
        data = json.dumps(g.mb()).encode() + b"\n"
        with tarfile.open(f.archive, "w:xz") as tar:
            info = tarfile.TarInfo("mbdump/artist")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        f.sha = dump.digest(f.archive)
        self.target = f.repo / storage.TARGET

    def execute(self, mode="preview", sha=None):
        f = self.fixture
        return storage.run(f.repo, f.base, f.archive, sha or f.sha, today=DAY, mode=mode)

    def test_preview_bootstrap_refresh_only_dedicated_target(self):
        f = self.fixture
        result = self.execute()
        self.assertEqual(result["screenedCandidates"], 1)
        self.assertFalse(result["historyWritten"])
        self.assertFalse(self.target.exists())
        self.assertTrue(self.execute("bootstrap")["historyWritten"])
        self.assertEqual(f.git("status", "--porcelain"), "?? " + storage.TARGET)
        self.assertFalse(f.target.exists())
        snapshot.validate(json.loads(self.target.read_bytes()))
        f.base = f.commit()
        self.assertFalse(self.execute("refresh")["historyWritten"])
        with self.assertRaises(ValueError):
            self.execute("bootstrap")

    def test_deleted_snapshot_cannot_be_reinitialized(self):
        self.execute("bootstrap")
        self.fixture.base = self.fixture.commit()
        self.target.unlink()
        self.fixture.base = self.fixture.commit()
        for mode in ("preview", "bootstrap", "refresh"):
            with self.assertRaises(ValueError):
                self.execute(mode)
        self.assertFalse(self.target.exists())

    def test_invalid_archive_and_concurrent_ref_change_refuse_write(self):
        with self.assertRaises(ValueError):
            self.execute("bootstrap", "0"*64)
        real = storage.screen.screen
        def moved(*args, **kwargs):
            result = real(*args, **kwargs)
            self.fixture.git("update-ref", "-d", "refs/remotes/origin/main")
            return result
        with patch.object(storage.screen, "screen", side_effect=moved):
            with self.assertRaises(ValueError):
                self.execute("bootstrap")
        self.assertFalse(self.target.exists())

    def test_sparse_checkout_keeps_other_memory_untouched(self):
        f = self.fixture
        f.target.write_text("untouched", encoding="utf-8")
        f.base = f.commit()
        f.git("sparse-checkout", "set", "--no-cone",
              "/" + match.SOURCE, "/" + storage.TARGET)
        self.assertFalse(f.target.exists())
        self.assertTrue(self.execute("bootstrap")["historyWritten"])
        self.assertEqual(f.git("status", "--porcelain"), "?? " + storage.TARGET)
        self.assertEqual(f.git("show", "HEAD:" + match.TARGET), "untouched")

    def test_unrelated_path_rejected(self):
        with self.assertRaises(ValueError):
            match.committed_bytes(self.fixture.repo, self.fixture.base, "other.json")
        with self.assertRaises(ValueError):
            match.check_target(self.fixture.repo, None, "other.json")
