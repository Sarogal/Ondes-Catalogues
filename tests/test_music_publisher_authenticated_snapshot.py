"""Publisher snapshot boundary tested using real committed Git objects."""
import copy
import unittest
from unittest.mock import patch

from scripts import music_publisher_authenticated_snapshot as snapshot
from scripts import music_international_admission_scheduler as scheduler
from test_music_publisher_registry_git import GitStorageTests, CAT, ROTATED
from test_music_publisher_directory_scope import wd_state, person, WD_URL

URL = "https://venue.example/concert"


class PublisherAuthenticatedSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.pub, self.priv = GitStorageTests(), GitStorageTests()
        for fixture in (self.pub,self.priv):
            fixture.setUp()
            self.addCleanup(fixture.doCleanups)
        self.pub.git("remote","add","origin","https://github.com/Sarogal/Ondes-Catalogues.git")
        self.priv.git("remote","add","origin","https://github.com/Sarogal/GrossesOndes.git")
        self.pub.put(snapshot.storage.STATE_PATH,self.pub.prepare(bootstrap=True))
        self.pub.put(snapshot.preflight.publisher.STATE_PATH,scheduler.empty())
        self.public_base = self.pub.commit()
        self.priv.put(snapshot.memories.SINGLE_TARGET,wd_state())
        self.private_base = self.priv.commit()
        # Real Git trees and clean checkout checks; simulate only ls-remote.
        p = patch.object(snapshot.remote,"remote_head",side_effect=lambda repo:
                         self.pub.git("rev-parse","refs/remotes/origin/main")
                         if repo==self.pub.root else
                         self.priv.git("rev-parse","refs/remotes/origin/main"))
        p.start()
        self.addCleanup(p.stop)

    def load(self):
        return snapshot.Snapshot(self.pub.root,self.public_base,self.priv.root,self.private_base)

    def event(self,*people):
        return {"@type":"MusicEvent","url":URL,"performer":list(people)}

    def test_committed_performer_scope_does_not_authorize_event(self):
        s = self.load()
        report = s.verify_bill(self.event(person(WD_URL)),official_url=URL,
                               independently_resolved_ids=["a"])
        self.assertEqual(report["coveredPerformers"],1)
        self.assertTrue(report["allPerformersCovered"])
        self.assertFalse(report["eventPublicationAllowed"])
        self.assertEqual(self.pub.git("status","--porcelain"),"")
        self.assertEqual(self.priv.git("status","--porcelain"),"")

    def test_no_name_only_identity_or_untrusted_local_id(self):
        s = self.load()
        for p,aid in ((person(),"a"),(person(WD_URL),None)):
            result = s.verify_bill(self.event(p),official_url=URL,independently_resolved_ids=[aid])
            self.assertEqual(result["coveredPerformers"],0)
        with self.assertRaises(ValueError):
            s.verify_bill(self.event(person(WD_URL)),official_url=URL,
                          independently_resolved_ids=["not-a-known-id"])

    def test_archived_artist_name_collision_survives_catalogue_rotation(self):
        self.pub.put(snapshot.storage.CATALOGUE_PATH,ROTATED)
        self.public_base = self.pub.commit()
        s = self.load()
        result = s.verify_bill(self.event(person(WD_URL)),official_url=URL,
                               independently_resolved_ids=[None])
        self.assertEqual(result["coveredPerformers"],0)

    def test_stale_snapshot_and_dirty_registry_refused(self):
        s = self.load()
        self.priv.put("changed.json",{})
        self.priv.commit()
        with self.assertRaises(ValueError):
            s.verify_bill(self.event(person(WD_URL)),official_url=URL,
                          independently_resolved_ids=["a"])
        self.private_base = self.priv.git("rev-parse","HEAD")
        self.priv.put(snapshot.memories.SINGLE_TARGET,{})
        with self.assertRaises(ValueError):
            self.load()

    def test_remote_revision_change_is_not_an_editorial_rejection(self):
        for changed, expected in ((self.pub.root, "public"), (self.priv.root, "private")):
            with self.subTest(repository=expected):
                s = self.load()
                # Only the remote head moves; local checkout and refs stay pinned.
                with patch.object(snapshot.remote, "remote_head", side_effect=lambda repo:
                        "0" * 40 if repo == changed else
                        self.public_base if repo == self.pub.root else self.private_base):
                    with self.assertRaisesRegex(ValueError,
                            "Authenticated music snapshot stale: " + expected + " main changed"):
                        s.check_heads()
                s.check_heads()

    def test_bill_identity_and_source_url_must_remain_exact(self):
        s = self.load()
        for raw,ids in ((self.event(person(WD_URL),person(WD_URL)),["a",None]),
                        (self.event(person(WD_URL,name="Other Band")),["a"]),
                        (dict(self.event(person(WD_URL)),url="https://other.example/"),["a"])):
            with self.assertRaises(ValueError):
                s.verify_bill(raw,official_url=URL,independently_resolved_ids=ids)

    def test_committed_archives_feed_both_engines_and_withdrawal_is_immediate(self):
        import datetime as dt
        import json
        from pathlib import Path
        from scripts import music_blocked_candidate_coverage as coverage
        from scripts import music_festival_lineup_discovery as festivals
        from automation.concerts.festival_music_encyclopedia import stable_name_key

        day = dt.date(2026, 12, 19)
        root = Path(__file__).resolve().parents[1]
        self.pub.put(snapshot.storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": [
            {"slug": "hellfest", "lineup": ["Ordinary Candidate"]}]})
        paths = (snapshot.storage.LICENSED_HELLFEST_PATH,
                 snapshot.storage.LICENSED_MOTOCULTOR_PATH)
        for path in paths:
            self.pub.put(path, json.loads((root / path).read_text(encoding="utf-8")))
        self.public_base = self.pub.commit()
        index = self.load().name_index(today=day)
        names = ["Alice in Chains", "Angelus Apatrida"]
        for name, slug in zip(names, ["hellfest", "motocultor-festival"]):
            result = index.lookup(name)
            self.assertEqual(result["status"], "accepted_identity_candidate")
            self.assertEqual(result["identityKey"], "archive:" + stable_name_key(name))
            self.assertIn(slug, result["archiveFestivals"])
            self.assertTrue(result["requiresIndependentEventIdentity"])
            self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(index.lookup("Ordinary Candidate")["status"], "unknown")
        leads = {"schema": "grossesondes.concert.intake.v1", "items": {
            "one": {"status": "pending_review", "candidate": {
                "officialArtistNames": ["Unknown Opener", names[0]],
                "leadArtist": names[0], "date": "2027-03-01", "reviewBucket": "genre_unknown",
                "publicationAllowed": False, "reviewRequired": True}}}}
        counts, queue = coverage.analyze(leads, index, today=day)
        self.assertEqual(counts["reviewQueueRecords"], 1)
        self.assertFalse(queue[0]["eventPublicationAllowed"])
        plan = festivals.plan({"schema": 1, "festivals": [{
            "slug": "example", "lineup": names, "endDate": "2027-07-01",
            "source": "https://example.org/programme", "status": "Confirmé",
            "styles": "Metal"}]}, index, today=day)
        self.assertEqual(plan["statusCounts"]["accepted_identity_candidate"], 2)
        self.assertFalse(plan["eventPublicationAllowed"])
        for path in paths:
            (self.pub.root / path).unlink()
        self.public_base = self.pub.commit()
        after = self.load().name_index(today=day)
        self.assertEqual(after.counts()["archiveAdmissionReferences"], 0)
        self.assertEqual(after.lookup(names[0])["status"], "unknown")
