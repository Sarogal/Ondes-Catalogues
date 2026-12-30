"""The user-approved scope rule stays independent of identity and events."""
import datetime as dt
import json
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo
from unittest.mock import patch

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial

ROOT = Path(__file__).resolve().parents[1]
TODAY = max(dt.date(2026, 12, 20), dt.datetime.now(ZoneInfo("Europe/Paris")).date())
ENC = {"schema": seed.ENCYCLOPEDIA, "publicationAllowed": False,
       "approvalsProposed": 0, "artists": {}}
FEST = {"schema": 1, "festivals": []}


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def archive():
    paths = {"licensedHistoricalReview": "hellfest-2006-2009",
             "licensedHistoricalReview2010s": "hellfest-2010-2019",
             "licensedHistoricalReview2020s": "hellfest-2022-2026",
             "licensedMotocultorReview": "motocultor-2023-2025",
             "licensedMotocultorAnnualReview": "motocultor-2010-2019-2022"}
    fixture = {"schema": 2, "knownFestivals": [
        {"slug": "hellfest", "startDate": "2010-06-01", "endDate": "2010-06-02",
         "source": "https://example.org/", "lineup": ["Unreviewed Example"]}],
        **{k: read(f"reviews/grossesondes-music-{v}-cc-by-sa.json") for k,v in paths.items()},
        "manualEditorialProfiles": read("reviews/grossesondes-music-manual-editorial-profiles.json"),
        "manualEditorialAdmissions": read("reviews/grossesondes-music-manual-editorial-admissions.json")}
    # This fixture deliberately includes only the original French archive scope.
    # Expanded archive profiles are exercised independently with their pinned rows.
    members = editorial.membership(fixture, TODAY)
    doc = fixture["manualEditorialProfiles"]
    fixture["manualEditorialProfiles"] = dict(
        doc, profiles={k: v for k, v in doc["profiles"].items() if k in members})
    return fixture


class EditorialProfiles(unittest.TestCase):
    def test_exact_reviewed_scope(self):
        a = archive()
        report = seed.build(ENC, FEST, TODAY, archive=a)
        names = report["festivalNames"]
        members = {k for k,v in names.items() if v.get("futureConcertResearchEnabled") is True}
        expected = editorial.membership(a, TODAY)
        self.assertEqual(members, set(expected))
        self.assertEqual(len(members), 1886)
        self.assertEqual(sum(v["membership"]["basis"] == "validated_festival_archives"
                             for v in expected.values()), 1882)
        self.assertEqual({v["name"] for v in expected.values()
                          if v["membership"]["basis"] == "manual_editorial_decision"},
                         {"ParaVerse", "CVLWR", "UDDU", "Minnesänger"})
        self.assertNotIn(seed.stable_name_key("Unreviewed Example"), members)
        self.assertNotIn(seed.stable_name_key("Temple Of Ball"), members)
        self.assertTrue(all(not names[k]["identityAuthenticated"] and not names[k]["genreAuthenticated"]
                            and not names[k]["concertVerified"] and not names[k]["publicationAllowed"]
                            for k in members))
        self.assertEqual(report["approvalsProposed"], 0)

    def test_manual_provenance_preserved_by_automatic_hints(self):
        a = archive()
        old = seed.build(ENC, FEST, TODAY, archive=a)
        ident = seed.stable_name_key("Agnostic Front")
        fact = old["festivalNames"][ident]["manualProfile"]
        self.assertEqual(fact["facts"]["genres"]["value"], ["Hardcore punk", "New York hardcore"])
        hints = {"results": {"bindings": [{"item": {"type":"uri", "value":"https://www.wikidata.org/entity/Q123"},
            "itemLabel":{"type":"literal","value":"Agnostic Front"},
            "genreLabel":{"type":"literal","value":"Unrelated genre"}}]}}
        for current in (a, None):
            fresh = seed.build(ENC, FEST, TODAY, prior=old, archive=current, wikidata=hints)
            self.assertEqual(fresh["festivalNames"][ident]["manualProfile"], fact)
            self.assertTrue(fresh["festivalNames"][ident]["futureConcertResearchEnabled"])
            self.assertFalse(fresh["festivalNames"][ident]["genreAuthenticated"])
            for profile_id, profile in a["manualEditorialProfiles"]["profiles"].items():
                self.assertEqual(fresh["festivalNames"][profile_id]["manualProfile"], profile)
        self.assertEqual(old["counts"]["manuallyEnrichedFestivalNames"], len(a["manualEditorialProfiles"]["profiles"]))

    def test_december_28_reviewed_genres_and_countries_survive_refresh(self):
        day = max(TODAY, dt.date(2026, 12, 28))
        a = archive()
        current = seed.build(ENC, FEST, day, archive=a)
        refreshed = seed.build(ENC, FEST, day, prior=current)
        for label, country, genre in (
            ("Greenleaf", "Sweden", "Stoner rock"),
            ("The Ocean", "Germany", "Post-metal"),
            ("Ultra Vomit", "France", "Comedy metal"),
            ("Burning Heads", "France", "Punk rock"),
            ("Tagada Jones", "France", "Hardcore punk"),
            ("Mass Hysteria", "France", "Metal"),
        ):
            ident = seed.stable_name_key(label)
            row = refreshed["festivalNames"][ident]
            facts = row["manualProfile"]["facts"]
            self.assertEqual(facts["country"]["value"], country)
            self.assertIn(genre, facts["genres"]["value"])
            self.assertEqual(facts["country"]["reviewedAt"], "2026-12-28")
            self.assertTrue(row["futureConcertResearchEnabled"])
            self.assertFalse(row["genreAuthenticated"])
            self.assertFalse(row["publicationAllowed"])
            self.assertEqual(row["manualProfile"], current["festivalNames"][ident]["manualProfile"])

    def test_multiple_sourced_styles_survive_offline_refresh(self):
        a = archive()
        ident = seed.stable_name_key("Blind Guardian")
        first = seed.build(ENC, FEST, TODAY, archive=a)
        refreshed = seed.build(ENC, FEST, TODAY, prior=first)
        row = refreshed["festivalNames"][ident]
        genres = row["manualProfile"]["facts"]["genres"]
        self.assertTrue({"Power metal", "Speed metal"} <= set(genres["value"]))
        self.assertGreaterEqual(len(genres["sources"]), 2)
        self.assertTrue(row["futureConcertResearchEnabled"])
        self.assertFalse(row["publicationAllowed"])

    def test_invalid_manual_fact_fails_closed(self):
        a = archive()
        fact = a["manualEditorialProfiles"]["profiles"][seed.stable_name_key("Agnostic Front")]["facts"]["genres"]
        fact["sources"] = []
        with self.assertRaises(ValueError):
            seed.build(ENC, FEST, TODAY, archive=a)

    def test_only_dedicated_registry_can_remove_manual_fact(self):
        a = archive()
        old = seed.build(ENC, FEST, TODAY, archive=a)
        expected_profiles = a.pop("manualEditorialProfiles")["profiles"]
        self.assertEqual(seed.build(ENC, FEST, TODAY, archive=a, prior=old)["counts"]["manuallyEnrichedFestivalNames"], len(expected_profiles))
        a["manualEditorialProfiles"] = {"schema": editorial.SCHEMA, "profiles": {}}
        report = seed.build(ENC, FEST, TODAY, archive=a, prior=old)
        self.assertEqual(report["counts"]["manuallyEnrichedFestivalNames"], 0)
        self.assertEqual(report["counts"]["editoriallyIncludedFestivalNames"], 1886)

    def test_rotation_covers_all_without_genre_or_identity(self):
        names = editorial.search_names(archive(), TODAY)
        self.assertEqual(len(names), 1886)
        seen = set()
        for ordinal in range((len(names)+17)//18):
            for slot in range(3):
                selected = editorial.rotating_names(names, TODAY+dt.timedelta(days=ordinal), slot)
                self.assertLessEqual(len(selected), 6)
                seen.update(selected)
        self.assertEqual(seen, set(names))

if __name__ == "__main__":
    unittest.main()
