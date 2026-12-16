"""Local Git fixture for private logo preparation; never a remote write."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import music_visual_asset_storage as storage
from test_music_visual_asset_intake import Image, sample
from test_music_visual_library_view import DAY, fixtures
import music_visual_library_view as view


class VisualAssetStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.org")
        self.git("remote", "add", "origin", "https://github.com/Sarogal/GrossesOndes")
        target = self.repo / "automation/concerts/intake"
        target.mkdir(parents=True)
        (target / ".keep").write_text("fixture")
        self.commit()
        self.args = fixtures()
        self.args[1]["visualReferences"]["references"][0]["imageUrl"] = (
            "https://band.example.org/logo.png")
        self.ref = next(r for r in view.build(*self.args, today=DAY)
                        ["inventory"]["references"] if r["artistSource"] == "concert")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.DEVNULL).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-m", "fixture")
        self.base = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.base)

    def prepare(self, body, mode="preview"):
        return storage.prepare(self.repo, self.base, *self.args, today=DAY,
                               reference=self.ref, actual_url=self.ref["imageUrl"],
                               mime="image/png", body=body,
                               private_use_authorized=True, mode=mode)

    def load(self):
        return storage.load_active(self.repo, self.base, *self.args, today=DAY,
                                   reference=self.ref, private_use_authorized=True)

    def test_wrong_repository_refused_even_before_decoding(self):
        self.git("remote", "set-url", "origin",
                 "https://github.com/Sarogal/Ondes-Catalogues")
        with self.assertRaises(ValueError):
            self.prepare(b"invalid", "write")
        self.assertFalse((self.repo / storage.asset_path(self.ref)).exists())

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_preview_write_commit_readback_and_idempotence(self):
        body = sample()
        path = self.repo / storage.asset_path(self.ref)
        self.assertTrue(self.prepare(body)["changed"])
        self.assertFalse(path.exists())
        self.assertTrue(self.prepare(body, "write")["written"])
        self.commit()
        record, original = self.load()
        self.assertEqual(original, body)
        self.assertFalse(record["publicationAllowed"])
        self.assertFalse(self.prepare(body, "write")["changed"])
        self.assertEqual(self.git("status", "--porcelain"), "")

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_removed_source_and_corrupt_committed_bytes_are_refused(self):
        self.prepare(sample(), "write")
        self.commit()
        self.args[0]["artists"]["band"]["officialSourceUrls"] = []
        with self.assertRaises(ValueError):
            self.load()
        self.args[0]["artists"]["band"]["officialSourceUrls"] = [
            self.ref["sourcePage"]]
        path = self.repo / storage.asset_path(self.ref)
        path.write_text("{}")
        self.commit()
        with self.assertRaises(ValueError):
            self.load()

    @unittest.skipUnless(Image is not None, "Pillow required for raster decode")
    def test_deleted_history_not_recreated_implicitly(self):
        self.prepare(sample(), "write")
        self.commit()
        (self.repo / storage.asset_path(self.ref)).unlink()
        self.commit()
        with self.assertRaises(ValueError):
            self.prepare(sample(), "write")


if os.environ.get("GO_REAL_POSTER_OCR") == "1" and Image is None:
    raise ImportError("Pillow required in dedicated raster validation")
