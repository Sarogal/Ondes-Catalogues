"""Real Git/tar fixtures; no artist API or production credentials."""
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import musicbrainz_coherent_refresh as refresh
import test_musicbrainz_genre_screen_storage as fixtures

DAY = fixtures.DAY


class CoherentRefreshTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.GenreScreenStorageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture.fixture
        self.repo = self.f.repo
        self.f.run_storage("bootstrap")
        self.f.base = self.f.commit()
        self.fixture.execute("bootstrap")
        self.f.base = self.f.commit()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        bare = Path(root.name)/"private.git"
        git = refresh.git_store.git
        git(self.repo,"init","--bare","--initial-branch=main",str(bare))
        git(self.repo,"remote","set-url","origin",str(bare))
        git(self.repo,"push","-u","origin","main")
        self.base = refresh.remote.remote_head(self.repo)
        allowed = patch.object(refresh.match,"ORIGINS",{str(bare)})
        allowed.start()
        self.addCleanup(allowed.stop)
        # Initialized idle gate and batch envelopes are read-only inputs here.
        for module, data in ((refresh.batch,refresh.batch.empty()),(refresh.shared,refresh.shared.gate.empty())):
            path = self.repo/module.TARGET
            path.write_bytes(refresh.git_store.encode(data))
        self.f.commit()
        git(self.repo,"push","origin","main")
        self.base = refresh.remote.remote_head(self.repo)

    def run_refresh(self, mode="preview", *, day=DAY+dt.timedelta(days=1), sha=None):
        return refresh.run(self.repo,self.base,self.f.archive,sha or self.f.sha,today=day,mode=mode)

    def test_preview_changes_nothing(self):
        report = self.run_refresh()
        self.assertEqual(report["screenedCandidates"],1)
        self.assertEqual(report["changedFiles"],2)
        self.assertFalse(report["historyWritten"])
        self.assertEqual(refresh.remote.remote_head(self.repo),self.base)
        self.assertEqual(self.f.git("status","--porcelain"),"")

    def test_both_memories_share_one_commit_and_readback(self):
        report = self.run_refresh("refresh")
        self.assertTrue(report["historyWritten"])
        self.assertFalse(report["eventPublicationAllowed"])
        head = refresh.remote.remote_head(self.repo)
        self.assertEqual(set(self.f.git("diff","--name-only",self.base,head).splitlines()),set(refresh.PATHS))
        h = refresh.git_store.decode(refresh.match.committed_bytes(self.repo,head,refresh.match.TARGET))
        g = refresh.git_store.decode(refresh.match.committed_bytes(self.repo,head,refresh.match.GENRE_TARGET))
        self.assertEqual(h["latest"]["inputSha256"],g["inputSha256"])
        self.assertEqual(h["latest"]["sourceSha256"],g["report"]["sourceSha256"])
        self.base = head
        self.assertFalse(self.run_refresh("refresh")["historyWritten"])
        self.assertEqual(refresh.remote.remote_head(self.repo),head)

    def test_bad_digest_or_inconsistent_scan_cannot_commit(self):
        with self.assertRaises(ValueError):
            self.run_refresh("refresh",sha="0"*64)
        real = refresh.screen.screen
        def inconsistent(*args,**kwargs):
            result = real(*args,**kwargs)
            result["rowsScanned"] += 1
            return result
        with patch.object(refresh.screen,"screen",side_effect=inconsistent):
            with self.assertRaises(ValueError):
                self.run_refresh("refresh")
        self.assertEqual(refresh.remote.remote_head(self.repo),self.base)
        self.assertEqual(self.f.git("status","--porcelain"),"")

    def test_ref_movement_after_scans_refuses_write(self):
        with patch.object(refresh.remote,"remote_head",side_effect=[self.base,"0"*40]):
            with self.assertRaises(ValueError):
                self.run_refresh("refresh")
        self.assertEqual(refresh.remote.remote_head(self.repo),self.base)
        self.assertEqual(self.f.git("status","--porcelain"),"")

    def test_reservation_blocks_before_scan(self):
        with patch.object(refresh.shared,"load",return_value=({"reservation":{"lane":"discovery"}},b"")), \
             patch.object(refresh.screen,"screen") as scan:
            with self.assertRaises(ValueError):
                self.run_refresh("refresh")
            scan.assert_not_called()
        self.assertEqual(refresh.remote.remote_head(self.repo),self.base)

    def test_final_guard_refusal_leaves_checkout_and_remote_unchanged(self):
        def refuse():
            raise ValueError("fixture guard")
        with self.assertRaises(ValueError):
            refresh.run(self.repo,self.base,self.f.archive,self.f.sha,
                        today=DAY+dt.timedelta(days=1),mode="refresh",before_commit=refuse)
        self.assertEqual(refresh.remote.remote_head(self.repo),self.base)
        self.assertEqual(self.f.git("status","--porcelain"),"")

    def test_final_guard_runs_after_scans_and_before_commit(self):
        calls = []
        def guard():
            calls.append("guard")
            self.assertEqual(refresh.remote.remote_head(self.repo),self.base)
            self.assertEqual(self.f.git("status","--porcelain"),"")
        real = refresh.screen.screen
        def scan(*args,**kwargs):
            calls.append("scan")
            return real(*args,**kwargs)
        with patch.object(refresh.screen,"screen",side_effect=scan):
            report = refresh.run(self.repo,self.base,self.f.archive,self.f.sha,
                        today=DAY+dt.timedelta(days=1),mode="refresh",before_commit=guard)
        self.assertTrue(report["historyWritten"])
        self.assertEqual(calls,["scan","guard"])
