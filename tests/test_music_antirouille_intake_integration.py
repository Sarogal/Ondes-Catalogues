"""Cross-branch P0 regression: editorial admissions through authenticated intake."""
import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from automation.concerts import approval_preflight
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import dynamic_osm_official_proposals as producer
from scripts import concert_dynamic_existing_venue as validator
from scripts import concerts_cloud_sync as publisher
from scripts import music_private_intake_finalize as finalizer
from scripts import music_publisher_registry_git as storage
from scripts import musicbrainz_match_storage as match
import test_music_private_intake_context as fixture
import test_music_publisher_encyclopedia_event_replay as replay
import test_concerts_osm_official_single_source as intake

ROOT = Path(__file__).resolve().parents[1]
DAY = dt.date(2026, 12, 20)
NAMES = ("ParaVerse", "CVLWR", "UDDU", "Minnesänger")


class AntirouilleIntakeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.RunnerContextTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.git = self.f.f.git
        self.original = self.f.f.f.original
        self.git.pub.put(storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": []})
        for path in (storage.MANUAL_EDITORIAL_ADMISSIONS_PATH,
                     storage.MANUAL_EDITORIAL_PROFILES_PATH):
            doc = json.loads((ROOT / path).read_text())
            field = "admissions" if path == storage.MANUAL_EDITORIAL_ADMISSIONS_PATH else "profiles"
            keys = {editorial.stable_name_key(name) for name in NAMES}
            self.git.pub.put(path, dict(doc, **{field: {k: doc[field][k] for k in keys}}))
        self.git.public_base = self.git.pub.commit()
        self.registry = intake.registry(bucket="genre_unknown")
        self.registry["items"]["new-unique"]["candidate"].update(
            name="UDDU", leadArtist="UDDU")
        self.git.priv.put(match.INTAKE_REGISTRY, self.registry)
        self.git.private_base = self.git.priv.commit()
        for source, target in ((self.f.public, self.f.code), (self.f.private, self.f.live)):
            shutil.rmtree(target)
            shutil.copytree(source, target)
        self.snapshot = self.f.load()
        self.names = ["UDDU", "ParaVerse", "Unknown Opener"]
        self.body = replay.page(replay.EVENT, names=self.names, genres=False)
        self.verified_body = self.body
        for name, site in (("UDDU", "https://uddu.bandcamp.com/"),
                           ("ParaVerse", "https://paraverse.bandcamp.com/")):
            raw = {"@type": "MusicGroup", "name": name}
            self.verified_body = self.verified_body.replace(
                json.dumps(raw), json.dumps(dict(raw, url=site)))

    def produce(self, body):
        return producer.build(self.registry, replay.BASE, self.original, DAY,
                              slot=0, limit=1, fetch=lambda *_: body,
                              music_snapshot=self.snapshot,
                              music_signed_baseline=self.original)

    def test_manual_membership_to_committed_private_approval_then_publisher(self):
        idx = self.snapshot.name_index(today=DAY)
        for name in NAMES:
            row = idx.lookup(name)
            self.assertEqual(row["status"], "accepted_identity_candidate")
            self.assertTrue(row["requiresIndependentEventIdentity"])
        self.assertEqual(idx.lookup("Civil War")["status"], "unknown")
        proposed, report = self.produce(self.verified_body)
        self.assertEqual(report["examined"], 1)
        self.assertEqual(len(proposed["approvals"]), 1, report.get("rejectionReasons"))
        approval = proposed["approvals"][0]
        self.assertEqual(approval["event"]["genres"], [])
        self.assertEqual(approval["officialEvidence"][0]["officialArtistNames"], self.names)
        self.assertEqual(approval["officialEvidence"][0]["encyclopediaGenreSource"],
                         validator.EDITORIAL_SOURCE)
        ledger = self.f.live / finalizer.LEDGER
        report_path = self.f.live / finalizer.REPORT
        report_path.parent.mkdir(parents=True, exist_ok=True)
        proposal_path = self.f.root / "proposal.json"
        proposal_path.write_text(json.dumps(proposed))
        selection = self.f.root / "selected.json"
        argv = ["preflight", "--before", str(ledger), "--candidate", str(proposal_path),
                "--reference", str(self.f.code / "docs/grossesondes/concerts-reference.json"),
                "--catalogue", str(self.f.code / "docs/grossesondes/concerts.json"),
                "--report", str(report_path), "--music-public-checkout", str(self.f.public),
                "--music-private-checkout", str(self.f.private),
                "--music-selected-output", str(selection)]
        class FixedDatetime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.combine(DAY, dt.time(12), tzinfo=tz)
        with patch.dict("os.environ", fixture.ENV), patch("sys.argv", argv), \
                patch.object(approval_preflight, "ROOT", self.f.code), \
                patch.object(approval_preflight.dt, "datetime", FixedDatetime), \
                patch.object(validator, "safe_fetch", return_value=self.verified_body):
            approval_preflight.main()
        self.assertEqual(json.loads(ledger.read_text()), self.original)
        self.assertFalse(json.loads(report_path.read_text())["applied"])
        self.assertTrue(finalizer.finalize(self.snapshot, code=self.f.code, live=self.f.live,
                                          selection=selection, today=DAY))
        self.assertEqual(json.loads(ledger.read_text()), proposed)
        subprocess.run(["git", "-C", str(self.f.live), "add", "."], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(self.f.live), "commit", "-m", "fixture review"],
                       check=True, capture_output=True)
        finalizer.before_push(self.snapshot, code=self.f.code, live=self.f.live, today=DAY)
        self.assertEqual(self.snapshot.read_approvals(), self.original)
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
        # Replay the approval only after it becomes a committed ledger in the fixture.
        self.git.priv.put(finalizer.LEDGER, proposed)
        self.git.private_base = self.git.priv.commit()
        signed_snapshot = self.git.load()
        with patch.object(validator, "safe_fetch", return_value=self.verified_body):
            result, stats = publisher.merge(replay.BASE, replay.BASE, proposed, DAY,
                                            music_snapshot=signed_snapshot)
        self.assertEqual(stats["newEvents"], 1, stats.get("held"))
        self.assertEqual(result["events"][-1]["artistIds"], approval["event"]["artistIds"])
        self.assertEqual(result["events"][-1]["genres"], [])

    def test_membership_alone_cannot_authorize_an_event(self):
        for body in (self.body, self.verified_body.replace("2027-03-05", "2027-03-06"),
                     self.verified_body.replace("https://uddu.bandcamp.com/", "https://wrong.example/")
                     .replace("https://paraverse.bandcamp.com/", "https://wrong.example/")):
            with self.subTest(body=body[:150]):
                proposal, report = self.produce(body)
                self.assertEqual(report["examined"], 1)
                self.assertEqual(proposal, self.original)
                self.assertFalse(report["publicationAllowed"])


if __name__ == "__main__":
    unittest.main()
