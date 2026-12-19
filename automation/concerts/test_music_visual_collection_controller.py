"""Real local bare remotes, private atomic acquisition, no external traffic."""
import datetime as dt
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import music_visual_collection_controller as controller
import music_visual_collection_preview as preview
import music_visual_collection_gate as gate
import music_visual_collection_gate_storage as state_store
import music_visual_asset_storage as storage
import test_music_visual_asset_storage as fixture
from test_music_visual_asset_intake import Image,sample
from test_music_visual_library_view import DAY
from scripts import musicbrainz_match_storage as private
from scripts import musicbrainz_batch_pilot_storage as batch
from scripts import music_international_publisher_pilot as publisher
from scripts import music_publisher_registry_git as git_store

NOW=int(dt.datetime.combine(DAY,dt.time(12),dt.timezone.utc).timestamp())


class WorkerStartupTests(unittest.TestCase):
    def test_closed_hold_categories_preserve_retry_without_private_data(self):
        exc = ValueError("private URL")
        exc.status_code = 429
        exc.retry_after = 7200
        self.assertEqual(controller.held_response(exc),
                         ({"outcome": "held", "retryAfter": 7200, "holdReason": "rate_limited"}, None))
        exc.status_code = 503
        self.assertEqual(controller.held_response(exc)[0]["holdReason"], "http_rejected")
        self.assertEqual(controller.held_response(TimeoutError())[0]["holdReason"], "timeout")
        self.assertEqual(controller.held_response(OSError())[0]["holdReason"], "network_error")

    def test_isolated_process_imports_without_pythonpath(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, str(Path(controller.__file__).resolve()),
                                     '--help'], cwd=folder, env={'PATH': os.defpath,
                                     'HOME': folder, 'LC_ALL': 'C.UTF-8',
                                     'PYTHONDONTWRITEBYTECODE': '1', 'GIT_CONFIG_NOSYSTEM': '1'},
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=20, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertIn(b'--public-base', result.stdout)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.VisualAssetStorageTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.repo=self.f.repo
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.public=root/"publisher"
        self.public.mkdir()
        self.git(self.public,"init","-b","main")
        self.git(self.public,"config","user.name","Fixture")
        self.git(self.public,"config","user.email","fixture@example.org")
        e,o,b,a=self.f.args
        def put(repo,path,value):
            target=repo/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(git_store.encode(value))
        put(self.repo,private.ENCYCLOPEDIA,e)
        put(self.repo,private.NAME_RESEARCH,{"schema":"grossesondes.concert.wikidata-research.v1",
            "publicationAllowed":False,"approvalsProposed":0})
        put(self.repo,preview.OFFICIAL,o)
        put(self.repo,batch.TARGET,b)
        self.f.commit()
        put(self.public,publisher.STATE_PATH,a)
        self.git(self.public,"add",".")
        self.git(self.public,"commit","-m","fixture")
        for repo,remote_path in ((self.repo,root/"private.git"),(self.public,root/"public.git")):
            self.git(root,"init","--bare","--initial-branch=main",str(remote_path))
            if repo==self.repo:
                self.git(repo,"remote","set-url","origin",str(remote_path))
            else:
                self.git(repo,"remote","add","origin",str(remote_path))
            self.git(repo,"push","-u","origin","main")
            self.git(repo,"fetch","origin")
            ctx=patch.object(private if repo==self.repo else preview,
                             "ORIGINS" if repo==self.repo else "PUBLIC_ORIGINS",{str(remote_path)})
            ctx.start()
            self.addCleanup(ctx.stop)
        self.base=controller.remote.remote_head(self.repo)
        self.pubbase=controller.remote.remote_head(self.public)

    def git(self,repo,*args):
        return git_store.git(repo,*args)

    def run_cycle(self,fetch,*,mode="execute",now=NOW,base=None,authorized=True):
        return controller.run(self.public,self.pubbase,self.repo,base or self.base,
            clock=lambda:now,run_id=10,run_attempt=1,mode=mode,
            private_use_authorized=authorized,fetch=fetch)

    def test_preview_stale_and_unauthorized_never_fetch_or_write(self):
        fetch=Mock()
        self.assertEqual(self.run_cycle(fetch,mode="preview")["status"],"would_acquire")
        self.assertEqual(self.run_cycle(fetch,now=NOW+86400)["status"],"stale_encyclopedia")
        with self.assertRaises(ValueError):
            self.run_cycle(fetch,authorized=False)
        fetch.assert_not_called()
        self.assertEqual(controller.remote.remote_head(self.repo),self.base)

    def test_service_hold_and_interruption_no_replay(self):
        fetch=Mock(return_value=({"outcome":"held","retryAfter":172800},None))
        out=self.run_cycle(fetch)
        self.assertEqual(out["status"],"held")
        fetch.assert_called_once()
        head=controller.remote.remote_head(self.repo)
        state,_=state_store.load(self.repo,head)
        self.assertIsNone(state["reservation"])
        self.assertGreaterEqual(max(state["origins"].values()),NOW+172800)
        fetch.reset_mock()
        self.assertEqual(self.run_cycle(fetch,base=head)["status"],"not_due")
        fetch.assert_not_called()

    @unittest.skipUnless(Image is not None,"Pillow required")
    def test_confirmed_reservation_then_asset_and_release_same_commit(self):
        seen=[]
        def fetch(ref,**kwargs):
            reserved=controller.remote.remote_head(self.repo)
            self.assertNotEqual(reserved,self.base)
            state,_=state_store.load(self.repo,reserved)
            self.assertEqual(state["reservation"]["referenceKey"],gate.identity(ref))
            seen.append(reserved)
            # Select the actual format of the deterministic candidate.
            self.assertEqual(preview.route(ref)["format"],"raster")
            return {"outcome":"downloaded","mime":"image/png","retryAfter":0},sample()
        # Isolate a single raster candidate.
        self.f.args[3]["admissions"]["artists"].clear()
        (self.public/publisher.STATE_PATH).write_bytes(git_store.encode(self.f.args[3]))
        self.git(self.public,"add",".")
        self.git(self.public,"commit","-m","only local group")
        self.git(self.public,"push","origin","main")
        self.git(self.public,"fetch","origin")
        self.pubbase=controller.remote.remote_head(self.public)
        out=self.run_cycle(fetch)
        self.assertEqual(out["stored"],1)
        head=controller.remote.remote_head(self.repo)
        self.assertEqual(len(seen),1)
        self.assertEqual(set(self.git(self.repo,"diff","--name-only",seen[0],head).decode().splitlines()),
                         {state_store.TARGET,storage.asset_path(self.f.ref)})
        self.assertIsNone(state_store.load(self.repo,head)[0]["reservation"])
        self.assertEqual(storage._decode(storage._committed(self.repo,head,
                         storage.asset_path(self.f.ref)))[1],sample())
        self.assertEqual(controller.remote.remote_head(self.public),self.pubbase)

    def test_crash_leaves_remote_ticket_and_expiry_recovery_does_not_fetch(self):
        with self.assertRaises(RuntimeError):
            self.run_cycle(Mock(side_effect=RuntimeError("crash")))
        head=controller.remote.remote_head(self.repo)
        self.assertIsNotNone(state_store.load(self.repo,head)[0]["reservation"])
        fetch=Mock()
        self.assertEqual(self.run_cycle(fetch,base=head)["status"],"reservation_held")
        self.assertEqual(self.run_cycle(fetch,base=head,now=NOW+gate.TTL)["status"],"recovered")
        fetch.assert_not_called()
