"""Offline synthetic coverage of the common musical lookup."""
import copy
import unittest

import music_encyclopedia_navigation as common


def fixtures():
    return (
        {"schema": "grossesondes.concert.artist-encyclopedia.v1",
         "publicationAllowed": False, "approvalsProposed": 0, "artists": {
             "a": {"artistId": "a", "name": "BAND", "aliases": ["The Band"],
                   "publicationAllowed": False, "status": "catalogue_identity"},
             "b": {"artistId": "b", "name": "Retired", "aliases": [],
                   "publicationAllowed": False, "status": "retired"}}},
        {"schema": "grossesondes.music.festival-wikidata-research.v1",
         "publicationAllowed": False, "approvalsProposed": 0, "festivalNames": {
             "f": {"festivalNameId": "f", "observedNames": ["Band"],
                   "archived": False, "publicationAllowed": False}}},
        {"schema": "grossesondes.music.international-admissions.v1",
         "eventPublicationAllowed": False, "revokedWikidataIds": [],
         "revokedMusicBrainzIds": [], "artists": {
             "Q1": {"wikidataId": "Q1", "musicbrainzId": "mbid1",
                    "name": "Band", "scope": "artist_music_only",
                    "eventPublicationAllowed": False, "status": "accepted"}}})


class CommonNameIndexTests(unittest.TestCase):
    def test_exact_overlap_keeps_three_distinct_references(self):
        inputs = fixtures()
        original = copy.deepcopy(inputs)
        index = common.build(*inputs)
        result = common.lookup(index, "  ＢＡＮＤ ")
        self.assertEqual(len(result["references"]), 3)
        self.assertTrue(result["requiresDisambiguation"])
        self.assertFalse(result["identityResolved"])
        self.assertFalse(result["genreAuthenticated"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(index["counts"]["multiReferenceNames"], 1)
        self.assertEqual(inputs, original)

    def test_alias_exact_only_and_no_resolution_even_for_one_match(self):
        index = common.build(*fixtures())
        self.assertEqual(common.lookup(index, "The Band")["references"],
                         [{"source": "concert", "reference": "a"}])
        self.assertFalse(common.lookup(index, "The Band")["identityResolved"])
        self.assertEqual(common.lookup(index, "Ban")["references"], [])
        self.assertEqual(common.lookup(index, "Retired")["references"], [])

    def test_archived_and_revoked_entries_not_returned(self):
        c, f, i = fixtures()
        f["festivalNames"]["f"]["archived"] = True
        i["revokedMusicBrainzIds"] = ["mbid1"]
        self.assertEqual(common.lookup(common.build(c, f, i), "Band")["references"],
                         [{"source": "concert", "reference": "a"}])

    def test_editorial_archive_name_is_searchable_without_identity(self):
        c, f, i = fixtures()
        f["festivalNames"]["f"].update(archived=True, futureConcertResearchEnabled=True)
        result = common.lookup(common.build(c, f, i), "Band")
        self.assertIn({"source": "festival_name", "reference": "f"}, result["references"])
        self.assertFalse(result["identityResolved"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_reject_approval_or_bad_source_schema(self):
        c, f, i = fixtures()
        c["approvalsProposed"] = 1
        with self.assertRaises(ValueError):
            common.build(c, f, i)
        c, f, i = fixtures()
        i["eventPublicationAllowed"] = True
        with self.assertRaises(ValueError):
            common.build(c, f, i)

    def test_returned_references_do_not_mutate_index(self):
        index = common.build(*fixtures())
        found = common.lookup(index, "Band")
        found["references"][0]["reference"] = "changed"
        self.assertNotEqual(common.lookup(index, "Band")["references"][0]["reference"],
                            "changed")


if __name__ == "__main__":
    unittest.main()
