"""Private runner checkout isolation and real opt-in producer CLI."""
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from automation.concerts import dynamic_osm_official_proposals as producer
from scripts import music_private_intake_context as context
from scripts import musicbrainz_match_storage as match
import test_music_private_intake_rehearsal as fixture
import test_music_publisher_encyclopedia_event_replay as replay


ENV = {"CLOUD_ENABLED": "enabled",
       "GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH": "enabled",
       "GROSSES_ONDES_CONCERTS_AUTOREVIEW": "enabled",
       "GROSSES_ONDES_INTAKE_READ_TOKEN": "fixture"}


class RunnerContextTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.PrivateIntakeRehearsalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.public = self.f.git.pub.root
        self.private = self.f.git.priv.root
        self.code = self.root / "code"
        self.live = self.root / "live"
        shutil.copytree(self.public, self.code)
        shutil.copytree(self.private, self.live)
        self.args = SimpleNamespace(music_public_checkout=self.public,
                                    music_private_checkout=self.private)

    def load(self, args=None, **options):
        with patch.dict(os.environ, ENV):
            return context.load(self.args if args is None else args,
                                code_root=options.get("code_root", self.code),
                                live_root=options.get("live_root", self.live))

    def test_isolated_writable_checkout_and_scoped_auth(self):
        # The normal intake checkout is dirty by design during discovery.
        (self.live / match.INTAKE_REGISTRY).write_text('{"new": "research"}')
        snapshot = self.load()
        self.assertEqual(snapshot.private, self.private)
        self.assertEqual(snapshot.public, self.public)
        with self.assertRaises(ValueError):
            self.load(live_root=self.private)
        with self.assertRaises(ValueError):
            self.load(SimpleNamespace(music_public_checkout=self.public,
                                      music_private_checkout=None))
        self.assertIsNone(self.load(SimpleNamespace(music_public_checkout=None,
                                                   music_private_checkout=None)))
        for key in ENV:
            with self.subTest(key=key), patch.dict(os.environ, {**ENV, key: ""}):
                with self.assertRaises(ValueError):
                    context.load(self.args, code_root=self.code, live_root=self.live)

    def test_live_base_must_equal_snapshot(self):
        import subprocess
        subprocess.run(["git", "-C", str(self.live), "commit", "--allow-empty",
                        "-m", "concurrent"], check=True, capture_output=True)
        with self.assertRaises(ValueError):
            self.load()
        self.assertEqual(self.f.reads, [])

    def test_outputs_never_write_into_authenticated_checkout(self):
        snapshot = self.load()
        for root in (self.public, self.private):
            with self.subTest(root=root), self.assertRaises(ValueError):
                context.assert_external_outputs(snapshot, root / "unsafe")
        context.assert_external_outputs(snapshot, self.root / "ephemeral.json")

    def test_preflight_cli_preview_then_local_apply_preserves_snapshot(self):
        from automation.concerts import approval_preflight
        before = self.live / "automation/concerts/approved.json"
        proposed = self.root / "proposed.json"
        proposed.write_text(json.dumps(self.f.f.proposed))
        report = self.root / "preflight.json"
        args = ["preflight", "--before", str(before), "--candidate", str(proposed),
                "--reference", str(self.code / "docs/grossesondes/concerts-reference.json"),
                "--catalogue", str(self.code / "docs/grossesondes/concerts.json"),
                "--report", str(report), "--music-public-checkout", str(self.public),
                "--music-private-checkout", str(self.private)]
        class FixedDatetime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.combine(replay.TODAY, dt.time(12), tzinfo=tz)
        with patch.dict(os.environ, ENV), patch.object(approval_preflight, "ROOT", self.code), \
                patch.object(approval_preflight.dt, "datetime", FixedDatetime):
            with patch("sys.argv", args):
                approval_preflight.main()
            self.assertFalse(json.loads(report.read_text())["applied"])
            self.assertEqual(json.loads(before.read_text()), self.f.f.original)
            with patch("sys.argv", args + ["--apply"]):
                approval_preflight.main()
            result = json.loads(report.read_text())
            self.assertTrue(result["applied"])
            self.assertTrue(result["musicAuthenticated"])
            self.assertEqual(result["musicSnapshotPrivateBase"], self.f.snapshot.private_base)
            self.assertEqual(result["musicSnapshotPublicBase"], self.f.snapshot.public_base)
            import hashlib
            self.assertEqual(result["musicApprovalDigest"], hashlib.sha256(
                context.storage.encode(json.loads(before.read_text()))).hexdigest())
            self.assertFalse(result["publicationAllowed"])
            self.assertEqual(json.loads(before.read_text()), self.f.f.proposed)
        self.assertEqual(self.f.snapshot.read_approvals(), self.f.f.original)
        self.assertEqual(self.f.git.priv.git("status", "--porcelain"), "")

    def test_opt_in_cli_keeps_private_snapshot_read_only(self):
        class FixedDatetime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.combine(replay.TODAY, dt.time(12), tzinfo=tz)
        before = self.root / "candidate.json"
        before.write_text(json.dumps(self.f.f.original))
        out, report = self.root / "output.json", self.root / "report.json"
        args = ["producer", "--registry", str(self.live / match.INTAKE_REGISTRY),
                "--catalogue", str(self.code / "docs/grossesondes/concerts.json"),
                "--candidate", str(before), "--output", str(out), "--report", str(report),
                "--limit", "1", "--music-public-checkout", str(self.public),
                "--music-private-checkout", str(self.private)]
        actual = producer.build
        def build(*args, **kwargs):
            return actual(*args, **kwargs, fetch=self.f.fetch)
        with patch.dict(os.environ, ENV), patch("sys.argv", args), \
                patch.object(producer, "ROOT", self.code), \
                patch.object(producer.dt, "datetime", FixedDatetime), \
                patch.object(producer, "build", side_effect=build):
            producer.main()
        self.assertEqual(len(json.loads(out.read_text())["approvals"]), 1)
        self.assertEqual(json.loads(report.read_text())["examined"], 1)
        self.assertEqual(json.loads(before.read_text()), self.f.f.original)
        self.assertEqual(self.f.git.priv.git("status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
