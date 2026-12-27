"""Real temporary Git checkout integration; no remote or production writes."""
from datetime import date
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import music_wacken_lineup_preview as reader
from scripts import music_wacken_research_storage as store
from scripts import music_wacken_rendered_capture as capture

TODAY = date(2026, 12, 27)


def card(slug):
    return (f'<a href="#/bandfilter/{slug}#artistdetail">'
            f'<h5 class="card-title text-center">{slug}</h5></a>').encode()


class WackenResearchStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("remote", "add", "origin", "https://github.com/Sarogal/GrossesOndes")
        self.target = self.repo / store.TARGET
        self.target.parent.mkdir(parents=True)
        (self.target.parent / ".keep").write_text("", encoding="utf-8")
        self.pin()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.PIPE).decode().strip()

    def pin(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "Fixture")
        self.base = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.base)

    def run_store(self, mode="preview", document=None, **changes):
        args = dict(source=reader.SOURCE, edition=2027, observed_on=TODAY,
                    today=TODAY, document=document if document is not None else card("one"),
                    mode=mode)
        args.update(changes)
        return store.run(self.repo, self.base, **args)

    def test_preview_bootstrap_commit_replay_refresh(self):
        preview = self.run_store()
        self.assertEqual(preview["snapshotsAfter"], 1)
        self.assertFalse(preview["localWritePerformed"])
        self.assertFalse(self.target.exists())
        with self.assertRaises(ValueError):
            self.run_store("refresh")
        result = self.run_store("bootstrap")
        self.assertTrue(result["localWritePerformed"])
        self.assertFalse(result["committed"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["admissionsAdded"], 0)
        self.assertEqual(self.git("status", "--porcelain"), "?? " + store.TARGET)
        self.pin()
        original = self.target.read_bytes()
        replay = self.run_store("refresh")
        self.assertFalse(replay["localWritePerformed"])
        self.assertEqual(original, self.target.read_bytes())
        self.assertEqual(self.git("status", "--porcelain"), "")
        with self.assertRaises(ValueError):
            self.run_store("bootstrap")
        replacement = self.run_store("refresh", card("two"))
        self.assertEqual(replacement["snapshotsAfter"], 2)
        old = json.loads(original)["snapshots"]
        new = json.loads(self.target.read_bytes())["snapshots"]
        self.assertTrue(all(new[k] == v for k, v in old.items()))
        self.assertEqual(self.git("status", "--porcelain"), "M " + store.TARGET)

    def test_deleted_memory_never_bootstraps_again(self):
        self.run_store("bootstrap")
        self.pin()
        self.target.unlink()
        self.pin()
        for mode in ("preview", "bootstrap", "refresh"):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.run_store(mode)
        self.assertFalse(self.target.exists())

    def test_dirty_wrong_origin_and_unpinned_checkout_refused(self):
        (self.repo / "untracked").write_text("dirty", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_store("bootstrap")
        (self.repo / "untracked").unlink()
        self.git("remote", "set-url", "origin", "https://github.com/Sarogal/Ondes-Catalogues")
        with self.assertRaises(ValueError):
            self.run_store("bootstrap")
        self.git("remote", "set-url", "origin", "https://github.com/Sarogal/GrossesOndes")
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(ValueError):
            self.run_store("bootstrap")
        self.assertFalse(self.target.exists())

    def test_bad_document_does_not_create_memory(self):
        with self.assertRaises(ValueError):
            self.run_store("bootstrap", b"<h1>404</h1>")
        self.assertFalse(self.target.exists())

    def test_capture_to_private_worktree_is_idempotent(self):
        class Page:
            url = reader.SOURCE + "#/bandfilter"

            def evaluate(self, script, args):
                return {"url": self.url, "html": '<div id="artistlist">'
                        + card("one").decode() + '</div>',
                        "hrefs": ["#/bandfilter/one#artistdetail"]}

        page = Page()
        args = dict(edition=2027, observed_on=TODAY, today=TODAY)
        preview = capture.capture_and_stage(page, self.repo, self.base, **args)
        self.assertEqual(preview["capturedCards"], 1)
        self.assertFalse(self.target.exists())
        result = capture.capture_and_stage(page, self.repo, self.base, mode="bootstrap", **args)
        self.assertTrue(result["localWritePerformed"])
        self.assertFalse(result["committed"])
        report = next(iter(json.loads(self.target.read_bytes())["snapshots"].values()))
        self.assertEqual(report["documentSha256"], result["fragmentSha256"])
        self.assertEqual(report["rows"][0]["sourceArtistSlug"], "one")
        self.assertFalse(report["sourceAuthenticated"])
        self.pin()
        replay = capture.capture_and_stage(page, self.repo, self.base, mode="refresh", **args)
        self.assertFalse(replay["localWritePerformed"])
        self.assertEqual(self.git("status", "--porcelain"), "")
