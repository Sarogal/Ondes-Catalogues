"""Real Git fixture and real producer -> real Publisher, no live websites."""
import unittest
from unittest.mock import patch

from automation.concerts import dynamic_osm_official_proposals as producer
from scripts import music_private_intake_rehearsal as rehearsal
from scripts import concert_dynamic_existing_venue as dynamic
from scripts import musicbrainz_match_storage as match
import test_music_publisher_private_preflight as fixture
import test_music_publisher_encyclopedia_event_replay as replay
import test_concerts_osm_official_single_source as intake


class PrivateIntakeRehearsalTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.AuthenticatedPrivatePreflightTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.git = self.f.git
        registry = intake.registry(bucket="genre_unknown")
        candidate = registry["items"]["new-unique"]["candidate"]
        candidate.update(name="New Band", leadArtist="New Band")
        self.git.priv.put(match.INTAKE_REGISTRY, registry)
        self.git.private_base = self.git.priv.commit()
        self.snapshot = self.git.load()
        self.reads = []
        guard = patch.object(producer.official_source, "official_origin",
                             return_value="https://nouveau-domaine-independant.fr/")
        guard.start()
        self.addCleanup(guard.stop)

    def fetch(self, url, cache):
        self.assertEqual(url, replay.EVENT)
        self.reads.append(url)
        return self.f.fixture.f.body

    def execute(self, limit=1, max_seconds=240):
        return rehearsal.rehearse(self.snapshot, replay.TODAY, slot=0,
                                  limit=limit, max_seconds=max_seconds,
                                  fetch=self.fetch)

    def test_exact_bounded_event_reaches_unsigned_preflight(self):
        with patch.object(dynamic, "safe_fetch", side_effect=self.fetch):
            result = self.execute()
        self.assertEqual(result["examined"], 1)
        self.assertEqual(result["proposed"], 1)
        self.assertEqual(result["prevalidated"], 1)
        self.assertEqual(result["rejected"], 0)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["privateApprovalApplied"])
        self.assertFalse(result["reviewMemoryPersisted"])
        self.assertEqual(set(self.reads), {replay.EVENT})
        self.assertEqual(self.snapshot.read_approvals(), self.f.original)
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")

    def test_existing_rotation_memory_loaded_without_mutation(self):
        registry = rehearsal.storage.decode(match.committed_bytes(
            self.git.priv.root, self.git.private_base, match.INTAKE_REGISTRY))
        row = producer.eligible(registry, replay.BASE, replay.TODAY)[0]
        memory = {"schema": producer.SCHEMA, "publicationAllowed": False,
                  "privateApprovalApplied": False,
                  "recentReviewKeys": [producer._review_key(row)]}
        self.git.priv.put(rehearsal.REVIEW, memory)
        self.git.private_base = self.git.priv.commit()
        self.snapshot = self.git.load()
        path = self.git.priv.root / rehearsal.REVIEW
        before = path.read_bytes()
        with patch.object(dynamic, "safe_fetch", side_effect=self.fetch):
            result = self.execute()
        self.assertEqual(result["previouslyReviewed"], 1)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")

    def test_cli_writes_only_exclusive_external_aggregate(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import os
        args = ["rehearsal", "--public-repo", str(self.git.pub.root),
                "--private-repo", str(self.git.priv.root), "--scan-slot", "0",
                "--confirm-read-only"]
        summary = {"publicationAllowed": False, "privateApprovalApplied": False}
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        with TemporaryDirectory() as temp, patch.object(rehearsal, "rehearse",
                                                         return_value=summary) as run:
            report = Path(temp) / "report.json"
            with patch("sys.argv", args + ["--report", str(report)]):
                self.assertEqual(rehearsal.main(), 0)
                self.assertEqual(json.loads(report.read_text()), summary)
                self.assertEqual(rehearsal.main(), 1)
            private = self.git.priv.root / "should-not-write.json"
            with patch("sys.argv", args + ["--report", str(private)]):
                self.assertEqual(rehearsal.main(), 1)
            self.assertFalse(private.exists())
            self.assertEqual(run.call_count, 1)

    def test_stale_private_or_bad_budget_refuses_without_event_fetch(self):
        with self.assertRaises(ValueError):
            self.execute(limit=producer.MAX_REVIEW_CHECKS + 1)
        with self.assertRaises(ValueError):
            self.execute(max_seconds=producer.MAX_REVIEW_SECONDS + 1)
        self.assertEqual(self.reads, [])
        self.git.priv.put("changed.json", {"revocation": True})
        self.git.priv.commit()
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.reads, [])

    def test_dirty_registry_cannot_supply_a_new_candidate(self):
        path = self.git.priv.root / match.INTAKE_REGISTRY
        path.write_text('{"items": {}}')
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.reads, [])

    def test_no_genre_without_matching_admission_is_held(self):
        self.f.fixture.f.body = self.f.fixture.f.body.replace(
            replay.WD_URL, "https://www.wikidata.org/wiki/Q8")
        result = self.execute()
        self.assertEqual(result["examined"], 1)
        self.assertEqual(result["proposed"], 0)
        self.assertEqual(result["prevalidated"], 0)
        self.assertFalse(result["publicationAllowed"])


if __name__ == "__main__":
    unittest.main()
