"""Real local Git fixtures; no production checkout or network."""
import unittest
from unittest.mock import patch

from scripts import music_visual_storage as storage
from scripts import music_visual_encyclopedia as visual
from scripts import music_publisher_registry_git as git_store
import test_musicbrainz_match_storage as fixtures


class MusicVisualStorageTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.MatchStorageTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.repo=self.case.repo
        self.base=self.case.base
        self.target=self.repo/storage.TARGET

    def run_storage(self,mode="preview"):
        with patch("socket.create_connection",side_effect=AssertionError):
            r=storage.run(self.repo,self.base,mode=mode)
        self.assertEqual((r["networkRequests"],r["productionWrites"],
                          r["commitsPerformed"],r["pushesPerformed"]),(0,0,0,0))
        self.assertFalse(r["eventPublicationAllowed"])
        return r

    def test_preview_then_explicit_bootstrap_and_idempotent_load(self):
        r=self.run_storage()
        self.assertTrue(r["initializationNeeded"])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_storage("bootstrap")["preparedNewFiles"],1)
        self.assertEqual(self.case.git("status","--porcelain"),"?? "+storage.TARGET)
        self.base=self.case.commit()
        self.assertEqual(storage.load(self.repo,self.base)[0],visual.empty())
        self.assertEqual(self.run_storage("bootstrap")["preparedNewFiles"],0)
        self.assertEqual(self.case.git("status","--porcelain"),"")

    def test_deleted_memory_never_reinitialized(self):
        self.run_storage("bootstrap")
        self.base=self.case.commit()
        self.target.unlink()
        self.base=self.case.commit()
        for mode in ("preview","bootstrap"):
            with self.assertRaises(ValueError):
                self.run_storage(mode)
        self.assertFalse(self.target.exists())

    def test_dirty_checkout_wrong_origin_and_unpinned_ref_refused(self):
        self.case.source.write_text("{}")
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap")
        self.case.git("checkout","--",storage.match.SOURCE)
        self.case.git("remote","set-url","origin",
                      "https://github.com/Sarogal/Ondes-Catalogues.git")
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap")
        self.case.git("remote","set-url","origin",
                      "https://github.com/Sarogal/GrossesOndes.git")
        self.case.git("update-ref","-d","refs/remotes/origin/main")
        with self.assertRaises(ValueError):
            self.run_storage("bootstrap")
        self.assertFalse(self.target.exists())

    def test_committed_symlink_and_invalid_state_refused(self):
        self.target.symlink_to(self.case.source)
        self.base=self.case.commit()
        with self.assertRaises(ValueError):
            self.run_storage()
        self.target.unlink()
        self.target.write_bytes(git_store.encode({**visual.empty(),"eventPublicationAllowed":True}))
        self.base=self.case.commit()
        with self.assertRaises(ValueError):
            self.run_storage()

    def test_sparse_checkout_requires_parent_and_visible_committed_blob(self):
        self.case.git("sparse-checkout","set","--no-cone","/"+storage.TARGET)
        with self.assertRaises(ValueError):
            self.run_storage()
        self.case.git("sparse-checkout","set","--no-cone",
                      "/"+storage.match.SOURCE,"/"+storage.TARGET)
        self.assertEqual(self.run_storage("bootstrap")["preparedNewFiles"],1)
        self.base=self.case.commit()
        self.assertEqual(self.run_storage()["preparedNewFiles"],0)
