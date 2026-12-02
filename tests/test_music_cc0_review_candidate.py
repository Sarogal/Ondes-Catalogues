import copy
import unittest

from scripts import music_cc0_review_candidate as cc0
from test_music_international_admission_contract import WD, Q, M, item, external

IDENTITY = {"wikidataId": Q, "musicbrainzId": M,
            "name": "Example Band", "artistType": "Group"}


def candidate(wd=WD, identity=IDENTITY):
    return cc0.candidate(wd, identity, expected_qid=Q, expected_mbid=M)


class CC0ReviewCandidateTests(unittest.TestCase):
    def test_strict_core_projection_has_no_authority(self):
        before = copy.deepcopy((WD, IDENTITY))
        result = candidate()
        self.assertEqual(result["genreQidHints"], ["Q38848"])
        self.assertEqual(result["genreSource"], "wikidata:P136")
        self.assertEqual(result["sourceLicense"], "CC0-1.0")
        for key in ("identityAuthenticated", "genreAuthenticated", "eventPublicationAllowed"):
            self.assertFalse(result[key])
        self.assertTrue(result["requiresIndependentMusicalEvidence"])
        self.assertTrue(result["requiresEditorialAdmission"])
        self.assertEqual((WD, IDENTITY), before)

    def test_supplementary_musicbrainz_fields_refused(self):
        for key in ("genres", "tags", "rating", "annotation"):
            with self.assertRaises(ValueError):
                candidate(identity=dict(IDENTITY, **{key: []}))

    def test_reciprocity_name_and_type_still_required(self):
        for row in (dict(IDENTITY, wikidataId="Q9"),
                    dict(IDENTITY, name="Other Band"),
                    dict(IDENTITY, artistType="Person")):
            with self.assertRaises(ValueError):
                candidate(identity=row)
        wd = copy.deepcopy(WD)
        wd["claims"]["P434"] = [external("11111111-2222-4333-8444-555555555555")]
        with self.assertRaises(ValueError):
            candidate(wd=wd)

    def test_genre_hint_must_be_explicit_reviewed_and_nondeprecated(self):
        for genres in ([], [item("P136", "Q1")],
                       [item("P136", "Q38848", rank="deprecated")]):
            wd = copy.deepcopy(WD)
            wd["claims"]["P136"] = genres
            with self.assertRaises(ValueError):
                candidate(wd=wd)
        wd = copy.deepcopy(WD)
        wd["claims"]["P136"].append(item("P136", "Q1"))
        self.assertEqual(candidate(wd=wd)["genreQidHints"], ["Q38848"])
