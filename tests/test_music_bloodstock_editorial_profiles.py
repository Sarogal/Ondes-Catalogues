"""Real Bloodstock profiles must retain reviewed facts without event authority."""
import datetime as dt
import unittest

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts.wikidata_music_cycle import committed_seed_archive
from test_music_editorial_profiles import ROOT, ENC, FEST, TODAY, read
from automation.concerts.music_admission_authority import build

DAY = dt.date(2026, 12, 30)
EXPECTED = {
    "200 Stab Wounds": ("United States", "Death metal"),
    "A Forest of Stars": ("United Kingdom", "Black metal"),
    "Absolva": ("United Kingdom", "Melodic metal"),
    "Acid Reign": ("United Kingdom", "Thrash metal"),
}


class BloodstockEditorialProfiles(unittest.TestCase):
    def test_full_registry_preserved_with_reviewed_archive(self):
        # Exercise the complete committed archive, not the deliberately French-only
        # fixture. New profiles may belong to any reviewed festival.
        a = committed_seed_archive(ROOT)
        self.assertEqual(a["manualEditorialProfiles"],
                         read("reviews/grossesondes-music-manual-editorial-profiles.json"))
        # Explicitly exercise a rebuild after the pinned Bloodstock review day.
        # Never pass a future-dated prior state to the historical validator.
        today = max(TODAY, DAY + dt.timedelta(days=1))
        next_day = today + dt.timedelta(days=1)
        members = editorial.membership(a, today)
        profiles = editorial.manual_profiles(a, members, today)
        first = seed.build(ENC, FEST, today, archive=a)
        fresh = seed.build(ENC, FEST, next_day, prior=first)
        self.assertEqual(len(profiles), len(a["manualEditorialProfiles"]["profiles"]))
        for key, profile in profiles.items():
            self.assertEqual(first["festivalNames"][key]["manualProfile"], profile)
            self.assertEqual(fresh["festivalNames"][key]["manualProfile"], profile)
        # Orphan facts must still fail closed, even in the full registry.
        with self.assertRaisesRegex(ValueError, "Invalid manual artist reference"):
            editorial.manual_profiles(a, {k: v for k, v in members.items()
                                           if k != editorial.stable_name_key("200 Stab Wounds")}, today)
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
        projection = build(ENC, fresh, active, today=next_day,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], len(members))
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], len(members))
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
