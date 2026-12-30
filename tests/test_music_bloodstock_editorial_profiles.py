"""Real Bloodstock profiles must retain reviewed facts without event authority."""
import datetime as dt
import unittest

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial
from test_music_editorial_profiles import archive, ENC, FEST, read
from test_music_admission_authority import build

DAY = dt.date(2026, 12, 30)
EXPECTED = {
    "200 Stab Wounds": ("United States", "Death metal"),
    "A Forest of Stars": ("United Kingdom", "Black metal"),
    "Absolva": ("United Kingdom", "Melodic metal"),
    "Acid Reign": ("United Kingdom", "Thrash metal"),
}


class BloodstockEditorialProfiles(unittest.TestCase):
    def test_full_registry_preserved_with_reviewed_archive(self):
        a = archive()
        a["knownFestivals"].extend(
            row for row in read("reviews/grossesondes-music-historical-editions.json")["editions"]
            if row["slug"] == "bloodstock-open-air")
        a["manualEditorialProfiles"] = read("reviews/grossesondes-music-manual-editorial-profiles.json")
        members = editorial.membership(a, DAY)
        profiles = editorial.manual_profiles(a, members, DAY)
        first = seed.build(ENC, FEST, DAY, archive=a)
        fresh = seed.build(ENC, FEST, DAY, prior=first)
        self.assertEqual(len(profiles), len(a["manualEditorialProfiles"]["profiles"]))
        for name, (country, genre) in EXPECTED.items():
            key = editorial.stable_name_key(name)
            with self.subTest(name=name):
                self.assertIn("bloodstock-open-air", members[key]["membership"]["festivals"])
                row = fresh["festivalNames"][key]
                self.assertEqual(row["manualProfile"], profiles[key])
                self.assertEqual(row["manualProfile"], first["festivalNames"][key]["manualProfile"])
                self.assertEqual(row["manualProfile"]["facts"]["country"]["value"], country)
                self.assertIn(genre, row["manualProfile"]["facts"]["genres"]["value"])
                self.assertTrue(row["futureConcertResearchEnabled"])
                self.assertFalse(row["concertVerified"])
                self.assertFalse(row["publicationAllowed"])
                for fact in profiles[key]["facts"].values():
                    self.assertTrue(fact["sources"])
                    self.assertEqual(fact["reviewedAt"], DAY.isoformat())
        active = {"schema": "grossesondes.music.international-admissions.v1",
                  "eventPublicationAllowed": False, "artists": {},
                  "revokedWikidataIds": [], "revokedMusicBrainzIds": []}
        projection = build(ENC, fresh, active, today=DAY,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], len(members))
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], len(members))
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
