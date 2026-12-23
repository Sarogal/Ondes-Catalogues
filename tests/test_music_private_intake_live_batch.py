"""One real review window: preserve ordinary leads and signed baseline."""
import copy
import unittest
from unittest.mock import patch

from automation.concerts import dynamic_osm_official_proposals as producer
from automation.concerts import approval_preflight as preflight
from scripts import concert_dynamic_existing_venue as dynamic
from scripts import musicbrainz_match_storage as match
from scripts import music_publisher_registry_git as storage
import test_music_private_intake_rehearsal as rehearsal_fixture
import test_music_publisher_encyclopedia_event_replay as replay
import test_concerts_osm_official_single_source as intake


class LiveMusicBatchTests(unittest.TestCase):
    def setUp(self):
        self.f = rehearsal_fixture.PrivateIntakeRehearsalTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.snapshot = self.f.snapshot
        self.original = self.f.f.original
        self.registry = storage.decode(match.committed_bytes(
            self.snapshot.private, self.snapshot.private_base, match.INTAKE_REGISTRY))
        self.pages = {replay.EVENT: self.f.f.fixture.f.body}
        self.reads = []

    def add(self, key, *, tagged, name, date):
        url = replay.EVENT + key
        entry = intake.registry(bucket="genre_tag_review" if tagged else "genre_unknown",
                                url=url)["items"]["new-unique"]
        entry["candidate"].update(candidateId=key, name=name, leadArtist=name, date=date)
        self.registry["items"][key] = entry
        if tagged:
            self.pages[url] = replay.page(url, names=[name]).replace("2027-03-05", date)
        else:
            self.pages[url] = self.pages[replay.EVENT].replace(replay.EVENT, url).replace(
                "2027-03-05", date)
        return url

    def fetch(self, url, cache):
        self.reads.append(url)
        return self.pages[url]

    def build(self, before=None, *, strict=False, limit=3):
        return producer.build(self.registry, replay.BASE,
                              self.original if before is None else before,
                              replay.TODAY, slot=0, limit=limit, fetch=self.fetch,
                              music_snapshot=self.snapshot,
                              music_signed_baseline=None if strict else self.original)

    def test_one_window_preserves_new_ordinary_lead_and_holds_uncommitted_musical_lead(self):
        ordinary = self.add("ordinary", tagged=True, name="Ordinary Metal Band", date="2027-03-06")
        fresh = self.add("fresh", tagged=False, name="New Band", date="2027-03-07")
        proposals, review = self.build()
        self.assertEqual(review["examined"], 3)
        self.assertEqual(review["reviewBudget"], 3)
        self.assertEqual(review["stateCounts"], {
            "independently_verified_proposal": 2, "held_event_or_source_not_verified": 1})
        self.assertEqual({a["event"]["officialUrl"] for a in proposals["approvals"]},
                         {replay.EVENT, ordinary})
        self.assertIn(fresh, self.reads)
        with patch.object(dynamic, "safe_fetch", side_effect=self.fetch):
            stats, selected, rejected = preflight.select_authenticated_preview(
                self.original, proposals, replay.BASE, replay.BASE, replay.TODAY,
                music_snapshot=self.snapshot)
        self.assertEqual(stats["newApprovals"], 2)
        self.assertEqual(selected, proposals)
        self.assertEqual(rejected, [])
        self.assertFalse(stats["applied"])
        self.assertEqual(self.snapshot.read_approvals(), self.original)

    def test_strict_path_rejects_live_registry_and_prospective_mode_preserves_prior_proposals(self):
        self.add("ordinary", tagged=True, name="Ordinary Metal Band", date="2027-03-06")
        with self.assertRaises(ValueError):
            self.build(strict=True)
        self.assertEqual(self.reads, [])
        earlier = copy.deepcopy(self.f.f.proposed)
        event = earlier["approvals"][0]["event"]
        event.update(id="go-c-20270308-earlier", date="2027-03-08",
                     officialUrl=event["officialUrl"] + "earlier")
        earlier["approvals"][0]["officialEvidence"][0]["url"] = event["officialUrl"]
        saved = copy.deepcopy(earlier)
        result, review = self.build(before=earlier, limit=2)
        self.assertEqual(earlier, saved)
        self.assertEqual(result["approvals"][:1], saved["approvals"])
        self.assertEqual(review["examined"], 2)
        self.assertEqual(self.snapshot.read_approvals(), self.original)

    def test_changed_candidate_identity_or_false_signed_baseline_does_not_get_scope(self):
        self.registry["items"]["new-unique"]["candidate"]["name"] = "Untrusted alternate title"
        proposals, review = self.build(limit=1)
        self.assertEqual(review["examined"], 1)
        self.assertEqual(proposals, self.original)
        bad = copy.deepcopy(self.original)
        bad["newMetadata"] = True
        self.reads.clear()
        with self.assertRaises(ValueError):
            producer.build(self.registry, replay.BASE, bad, replay.TODAY,
                           music_snapshot=self.snapshot, music_signed_baseline=bad,
                           fetch=self.fetch, limit=1)
        self.assertEqual(self.reads, [])


if __name__ == "__main__":
    unittest.main()
