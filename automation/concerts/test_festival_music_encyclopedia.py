"""Offline regression tests for shared Concerts/Festivals musical research."""
import datetime as dt
import json
from pathlib import Path
import unittest

import festival_music_encyclopedia as m

TODAY = dt.date(2026, 11, 30)
BASE = {"schema": m.ENCYCLOPEDIA, "publicationAllowed": False, "approvalsProposed": 0,
        "artists": {"a1": {"artistId": "a1", "name": "Arc", "aliases": ["The Arc"],
                            "status": "catalogue_identity"},
                    "a2": {"artistId": "a2", "name": "ARC", "aliases": [],
                            "status": "catalogue_identity"},
                    "a3": {"artistId": "a3", "name": "Archive", "aliases": [],
                            "status": "archived"}}}
FEST = {"schema": 1, "generatedAt": "2026-11-30", "festivals": [
    {"slug": "one", "lineup": ["Arc", "New Band", "Mötör"]},
    {"slug": "two", "lineup": ["ARC", "New Band"]}]}
MBID1 = "9e46b72e-49d5-4c54-9001-68c15dfebc2e"
MBID2 = "b9de176b-43a6-4278-b158-911a5b749604"


def binding(value, typ="literal"):
    return {"type": typ, "value": value}


class FestivalWikidataTests(unittest.TestCase):
    def test_seed_does_not_merge_homonyms_or_inherit_genre(self):
        result = m.build(BASE, FEST, TODAY)
        self.assertEqual(result["counts"]["currentFestivalNames"], 3)
        self.assertEqual(result["counts"]["festivalNamesWithConcertNameMatch"], 1)
        arc = result["festivalNames"][m.stable_name_key("Arc")]
        self.assertEqual(arc["possibleConcertArtistIds"], ["a1", "a2"])
        self.assertEqual(arc["festivalSlugs"], ["one", "two"])
        self.assertFalse(arc["identityAuthenticated"])
        self.assertFalse(arc["genreAuthenticated"])
        self.assertFalse(arc["concertVerified"])
        self.assertFalse(result["publicationAllowed"])

    def test_history_kept_when_festival_lineup_disappears(self):
        old = m.build(BASE, FEST, TODAY)
        removed = {"schema": 1, "generatedAt": "2026-12-01",
                   "festivals": [{"slug": "one", "lineup": ["Arc"]}]}
        result = m.build(BASE, removed, TODAY + dt.timedelta(days=1), prior=old)
        self.assertEqual(result["counts"]["currentFestivalNames"], 1)
        self.assertEqual(result["counts"]["archivedFestivalNames"], 2)
        row = result["festivalNames"][m.stable_name_key("New Band")]
        self.assertTrue(row["archived"])
        self.assertEqual(row["firstSeen"], TODAY.isoformat())
        self.assertEqual(row["lastSeen"], TODAY.isoformat())

    def test_wikidata_is_only_research_and_conflicts_are_held(self):
        rows = [{"item": binding("http://www.wikidata.org/entity/Q123", "uri"),
                 "itemLabel": binding("Arc"),
                 "mbid": binding(MBID1),
                 "officialWebsite": binding("https://arc.example.org/"),
                 "genreLabel": binding("Hard Rock")},
                {"item": binding("https://www.wikidata.org/entity/Q123", "uri"),
                 "itemLabel": binding("ARC"), "mbid": binding(MBID2)}]
        report = m.build(BASE, FEST, TODAY, wikidata={"results": {"bindings": rows}})
        row = report["wikidataCandidates"]["Q123"]
        self.assertEqual(row["musicbrainzIdHints"], [MBID1, MBID2])
        self.assertTrue(row["identifierConflict"])
        self.assertEqual(row["possibleConcertArtistIds"], ["a1", "a2"])
        self.assertEqual(row["possibleFestivalNameIds"], [m.stable_name_key("Arc")])
        self.assertEqual(row["genreHints"], ["Hard Rock"])
        self.assertFalse(row["identityAuthenticated"])
        self.assertFalse(row["genreAuthenticated"])
        self.assertFalse(row["officialWebsiteAuthenticated"])
        self.assertFalse(row["concertVerified"])
        self.assertEqual(report["approvalsProposed"], 0)

    def test_retains_old_candidates_does_not_accept_credentials_or_bad_qids(self):
        first = m.build(BASE, FEST, TODAY, wikidata={"results": {"bindings": [
            {"item": binding("http://www.wikidata.org/entity/Q999", "uri"),
             "itemLabel": binding("New Band"), "officialWebsite": binding("https://user:pass@bad.example/")},
            {"item": binding("http://www.wikidata.org/entity/Q0", "uri"),
             "itemLabel": binding("Fake")}]}})
        later = m.build(BASE, FEST, TODAY + dt.timedelta(days=1), prior=first)
        self.assertEqual(list(later["wikidataCandidates"]), ["Q999"])
        self.assertEqual(later["wikidataCandidates"]["Q999"]["websiteHints"], [])
        self.assertEqual(later["wikidataCandidates"]["Q999"]["possibleFestivalNameIds"],
                         [m.stable_name_key("New Band")])

    def test_batch_size_and_contract_must_be_bounded(self):
        with self.assertRaises(ValueError):
            m.build(BASE, FEST, TODAY, wikidata={"results": {"bindings": [{}] * 5001}})
        with self.assertRaises(ValueError):
            m.build(dict(BASE, publicationAllowed=True), FEST, TODAY)
        with self.assertRaises(ValueError):
            m.build(BASE, dict(FEST, schema=99), TODAY)

    def test_real_catalogues_are_seeded_offline(self):
        root = Path(__file__).resolve().parents[2]
        concerts = json.loads((root / "docs/grossesondes/concerts.json").read_text("utf-8"))
        festivals = json.loads((root / "docs/grossesondes/festivals.json").read_text("utf-8"))
        base = dict(BASE, artists={a["id"]: {"artistId": a["id"], "name": a["name"],
            "aliases": a.get("aliases", []), "status": "catalogue_identity"}
            for a in concerts["artists"]})
        report = m.build(base, festivals, TODAY)
        self.assertGreaterEqual(report["counts"]["currentFestivalNames"], 700)
        self.assertGreaterEqual(report["counts"]["festivalNamesWithConcertNameMatch"], 90)
        self.assertEqual(report["wikidataCandidates"], {})
        self.assertEqual(report["approvalsProposed"], 0)


    def test_shared_mbid_across_qids_requires_review_of_both(self):
        rows = [{"item": binding("http://www.wikidata.org/entity/Q123", "uri"),
                 "itemLabel": binding("Arc"), "mbid": binding(MBID1)}]
        old = m.build(BASE, FEST, TODAY, wikidata={"results": {"bindings": rows}})
        self.assertFalse(old["wikidataCandidates"]["Q123"]["identifierConflict"])
        rows = [{"item": binding("http://www.wikidata.org/entity/Q456", "uri"),
                 "itemLabel": binding("Different band"), "mbid": binding(MBID1)}]
        new = m.build(BASE, FEST, TODAY + dt.timedelta(days=1), prior=old,
                      wikidata={"results": {"bindings": rows}})
        self.assertEqual(len(new["wikidataCandidates"]), 2)
        for qid in ("Q123", "Q456"):
            item = new["wikidataCandidates"][qid]
            self.assertEqual(item["sharedMusicbrainzIds"], [MBID1])
            self.assertTrue(item["identifierConflict"])
            self.assertTrue(item["identityReviewRequired"])
            self.assertFalse(item["identityAuthenticated"])
        self.assertEqual(new["counts"]["wikidataSharedMusicbrainzIds"], 1)
        self.assertEqual(new["counts"]["wikidataIdentifierConflicts"], 2)

    def test_homonyms_remain_distinct_even_with_different_mbids(self):
        rows = [{"item": binding("http://www.wikidata.org/entity/" + qid, "uri"),
                 "itemLabel": binding(label), "mbid": binding(mbid)}
                for qid, label, mbid in (("Q123", "Arc", MBID1), ("Q456", "ARC", MBID2))]
        report = m.build(BASE, FEST, TODAY, wikidata={"results": {"bindings": rows}})
        self.assertEqual(report["counts"]["wikidataAmbiguousNames"], 2)
        for row in report["wikidataCandidates"].values():
            self.assertTrue(row["externalNameAmbiguous"])
            self.assertTrue(row["localNameAmbiguous"])
            self.assertTrue(row["identityReviewRequired"])
            self.assertFalse(row["identifierConflict"])
            self.assertFalse(row["identityAuthenticated"])

    def test_archived_festival_associations_survive_removal_and_return(self):
        initial = m.build(BASE, FEST, TODAY)
        empty = dict(FEST, festivals=[])
        old = m.build(BASE, empty, TODAY + dt.timedelta(days=1), prior=initial)
        fid = m.stable_name_key("Arc")
        self.assertEqual(old["festivalNames"][fid]["festivalSlugs"], [])
        self.assertEqual(old["festivalNames"][fid]["historicalFestivalSlugs"], ["one", "two"])
        self.assertTrue(old["festivalNames"][fid]["archived"])
        renewed = dict(FEST, festivals=[{"slug": "three", "lineup": ["Arc"]}])
        latest = m.build(BASE, renewed, TODAY + dt.timedelta(days=2), prior=old)
        row = latest["festivalNames"][fid]
        self.assertEqual(row["festivalSlugs"], ["three"])
        self.assertEqual(row["historicalFestivalSlugs"], ["one", "three", "two"])
        self.assertEqual(row["observedNames"], ["ARC", "Arc"])
        self.assertFalse(row["archived"])
        self.assertEqual(row["firstSeen"], TODAY.isoformat())
        self.assertEqual(row["lastSeen"], (TODAY + dt.timedelta(days=2)).isoformat())

    def test_invalid_prior_dates_and_names_are_not_inherited(self):
        old = m.build(BASE, FEST, TODAY)
        fid = m.stable_name_key("Arc")
        old["festivalNames"][fid]["firstSeen"] = "2028-01-01"
        old["festivalNames"][fid]["observedNames"].append("Unrelated")
        old["festivalNames"][fid]["historicalFestivalSlugs"].append("untrusted")
        new = m.build(BASE, FEST, TODAY + dt.timedelta(days=1), prior=old)
        row = new["festivalNames"][fid]
        self.assertEqual(row["firstSeen"], (TODAY + dt.timedelta(days=1)).isoformat())
        self.assertNotIn("Unrelated", row["observedNames"])
        self.assertNotIn("untrusted", row["historicalFestivalSlugs"])


if __name__ == "__main__":
    unittest.main()
