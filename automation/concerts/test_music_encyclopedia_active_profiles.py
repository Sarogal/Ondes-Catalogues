"""Private profile projection, with real admission schema and independent hints."""
import copy
import datetime as dt
import unittest

import music_encyclopedia_active_profiles as view
from test_music_visual_library_view import fixtures, Q, M, DAY


def data():
    e, _, _, a = fixtures()
    e["artists"]["band"].update(name="Group", aliases=[])
    d = {"schema": "grossesondes.music.wikidata-cycle.v1",
         "publicationAllowed": False, "approvalsProposed": 0,
         "research": {"schema": "grossesondes.music.festival-wikidata-research.v1",
                      "publicationAllowed": False, "approvalsProposed": 0,
                      "festivalNames": {},
                      "wikidataCandidates": {Q: {"qid": Q, "publicationAllowed": False,
                          "identifierConflict": False, "musicbrainzIdHints": [M],
                          "lastObserved": DAY.isoformat(),
                          "websiteHints": ["https://band.example.org/"]}}}}
    return e, a, d


class ActiveProfileTests(unittest.TestCase):
    def test_project_cc0_genres_and_exact_id_site_hint(self):
        args = data()
        before = copy.deepcopy(args)
        result = view.build(*args, today=DAY)
        p = result["internationalProfiles"][Q]
        self.assertEqual(p["wikidataGenres"], ["heavy metal"])
        self.assertEqual(p["websiteHints"], ["https://band.example.org/"])
        self.assertFalse(p["officialWebsiteAuthenticated"])
        self.assertFalse(p["eventPublicationAllowed"])
        self.assertEqual(result["counts"]["groupsWithWebsiteHints"], 1)
        self.assertTrue(view.navigation.lookup(result["nameIndex"], "Group")["requiresDisambiguation"])
        self.assertEqual(args, before)

    def test_mismatch_and_conflict_do_not_transfer_website(self):
        for changes in ({"identifierConflict":True}, {"musicbrainzIdHints":[]},
                        {"musicbrainzIdHints":[M,"other"]}, {"lastObserved":"2027-01-01"},
                        {"qid":"Q999"}, {"websiteHints":["http://band.example.org/"]}):
            e,a,d = data()
            d["research"]["wikidataCandidates"][Q].update(changes)
            self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"][Q]["websiteHints"], [])

    def test_revoke_removes_profile_and_future_admission_not_visible(self):
        e,a,d = data()
        a["admissions"]["artists"] = {}
        self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"], {})
        e,a,d = data()
        a["admissions"]["artists"][Q]["admittedAt"] = "2027-01-01"
        self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"], {})

    def test_legacy_genres_do_not_claim_cc0_provenance(self):
        e,a,d = data()
        p = a["admissions"]["artists"][Q]
        for field in ("genreEvidenceBySource", "genreEvidenceLicenses", "genreConfidence", "commercialReuseCleared"):
            p.pop(field,None)
        self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"][Q]["wikidataGenres"], [])


if __name__ == "__main__":
    unittest.main()
