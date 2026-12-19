import copy
import datetime as dt
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation/concerts"))

from festival_music_encyclopedia import stable_name_key
from music_admission_authority import build, navigation
from test_music_encyclopedia_navigation import fixtures

sys.path.pop(0)

DAY = dt.date(2026, 12, 19)


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.args = fixtures()
        self.local, self.research, self.active = self.args
        self.row = self.research["festivalNames"].pop("f")
        self.key = stable_name_key("Band")
        self.research["festivalNames"][self.key] = self.row
        self.row.update(festivalNameId=self.key, archived=True,
                        universeMembership={"basis": "validated_festival_archives",
                                            "status": "included", "festivals": ["hellfest"]},
                        archiveObservations=[{"slug": "hellfest", "source": "https://example.org",
                                              "startDate": "2019-06-21", "endDate": "2019-06-23"}])

    def view(self):
        return build(*self.args, today=DAY, revoked_events={"removed"}, revoked_artists=set())

    def test_archive_without_genre_or_identifier_and_homonym(self):
        original = copy.deepcopy(self.args)
        view = self.view()
        match = navigation.lookup(view["nameIndex"], "band")
        self.assertEqual(len(match["references"]), 2)
        self.assertTrue(match["requiresDisambiguation"])
        self.assertFalse(match["eventPublicationAllowed"])
        self.assertFalse(match["identityResolved"])
        self.assertEqual(view["counts"]["concertResearchEligibleReferences"], 2)
        self.assertEqual(view["counts"]["referencesWithGenre"], 0)
        self.assertEqual(original, self.args)

    def test_unqualified_and_revoked_stay_out(self):
        self.active["revokedMusicBrainzIds"] = ["mbid1"]
        self.row.update(archived=False, futureConcertResearchEnabled=True)
        for change in ({"universeMembership": {}}, {"archiveObservations": []},
                       {"observedNames": ["Other"]}):
            with self.subTest(change=change):
                row = dict(self.row, **change)
                self.research["festivalNames"][self.key] = row
                self.assertEqual(self.view()["nameIndex"]["nameBuckets"], {})

    def test_existing_local_decision_requires_evidence(self):
        row = self.local["artists"]["a"]
        decision = row["editorialEligibility"] = dict(
            status="accepted", scope="artist_music_only", eventPublicationAllowed=False,
            basis=["confirmed_published_solo_bill"])
        self.assertEqual(self.view()["counts"]["admittedReferences"], 2)
        decision["publishedSoloEventIds"] = ["removed"]
        self.assertEqual(self.view()["counts"]["admittedReferences"], 2)
        decision["publishedSoloEventIds"].append("event")
        self.assertEqual(self.view()["counts"]["admittedReferences"], 3)
        decision["status"] = "pending"
        self.assertEqual(self.view()["counts"]["pendingConcertReferences"], 1)
        self.assertEqual(self.view()["counts"]["admittedReferences"], 2)
