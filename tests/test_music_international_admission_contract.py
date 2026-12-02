"""Offline reciprocal external identity and musical evidence tests."""
import copy
import unittest

from scripts import music_international_admission_contract as contract
from scripts.concerts_cloud_sync import generic_publisher_genre_attested

Q = "Q12345"
M = "12345678-1234-4234-8234-123456789abc"


def item(prop, value, rank="normal"):
    return {"rank": rank, "mainsnak": {"property": prop, "snaktype": "value",
            "datatype": "wikibase-item", "datavalue": {"type": "wikibase-entityid",
            "value": {"entity-type": "item", "id": value}}}}


def external(value):
    return {"rank": "normal", "mainsnak": {"property": "P434", "snaktype": "value",
            "datatype": "external-id", "datavalue": {"type": "string", "value": value}}}


WD = {"id": Q, "type": "item", "labels": {"en": {"value": "Example Band"}},
      "claims": {"P434": [external(M)], "P31": [item("P31", "Q215380")],
                 "P136": [item("P136", "Q38848")]}}
MB = {"id": M, "name": "Example Band", "type": "Group",
      "relations": [{"type": "wikidata", "target-type": "url",
                     "url": {"resource": contract.WIKIDATA + Q}}],
      "genres": [{"name": "heavy metal", "count": 2}]}


def verify(wd=WD, mb=MB, **changes):
    kwargs = dict(expected_qid=Q, expected_mbid=M,
                  genre_attested=generic_publisher_genre_attested)
    kwargs.update(changes)
    return contract.verify(wd, mb, **kwargs)


class InternationalAdmissionTests(unittest.TestCase):
    def test_reciprocal_artist_and_genre_without_concert(self):
        before = copy.deepcopy((WD, MB))
        result = verify()
        self.assertEqual(result["genres"], ["heavy metal"])
        self.assertEqual(result["genreEvidenceLicenses"], {
            "wikidata:P136": "CC0-1.0", "musicbrainz:genre-associations": "CC-BY-NC-SA-3.0"})
        self.assertFalse(result["commercialReuseCleared"])
        self.assertEqual(result["wikidataId"], Q)
        self.assertEqual(result["musicbrainzId"], M)
        self.assertTrue(result["requiresEditorialAdmission"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(before, (WD, MB))

    def test_same_name_without_reciprocal_ids_is_not_enough(self):
        for scenario in ("missing_wd", "missing_mb", "wrong", "multiple", "ended"):
            with self.subTest(scenario=scenario):
                wd, mb = copy.deepcopy((WD, MB))
                if scenario == "missing_wd":
                    wd["claims"].pop("P434")
                elif scenario == "missing_mb":
                    mb["relations"] = []
                elif scenario == "wrong":
                    mb["relations"][0]["url"]["resource"] = contract.WIKIDATA + "Q9"
                elif scenario == "multiple":
                    wd["claims"]["P434"].append(external("12345678-1234-4234-8234-123456789abd"))
                else:
                    mb["relations"][0]["ended"] = True
                with self.assertRaises(ValueError):
                    verify(wd, mb)

    def test_wrong_identity_type_or_label_rejected(self):
        for changes in ({"name": "Other Band"}, {"type": "Other"}, {"type": "Person"}):
            mb = dict(MB, **changes)
            with self.assertRaises(ValueError):
                verify(WD, mb)
        with self.assertRaises(ValueError):
            verify(expected_qid="Q9")

    def test_single_source_and_different_supported_genres(self):
        for genres, level in (([], "wikidata_only"),
                              ([{"name":"death metal","count":2}], "compatible_genres")):
            result = verify(WD, dict(MB, genres=genres))
            self.assertEqual(result["genreConfidence"], level)
            self.assertIn("Q38848", result["genreQids"])
        wd = copy.deepcopy(WD)
        wd["claims"].pop("P136")
        result = verify(wd, MB)
        self.assertEqual(result["genreConfidence"], "musicbrainz_only")
        self.assertEqual(set(result["genreEvidenceLicenses"]), {"musicbrainz:genre-associations"})
        result = verify(WD, dict(MB, genres=[]))
        self.assertEqual(set(result["genreEvidenceLicenses"]), {"wikidata:P136"})
        self.assertEqual(result["genreEvidenceBySource"], {"wikidata:P136": ["Q38848"]})

    def test_conflict_invalid_or_no_supported_genre_remain_unconfirmed(self):
        for genres in ([{"name": "Jazz", "count": 5}],
                       [{"name": "heavy metal", "count": 0}],
                       [{"name": "heavy metal", "count": 1}, {"name": "hardcore techno", "count": 1}]):
            with self.subTest(genres=genres):
                with self.assertRaises(ValueError):
                    verify(WD, dict(MB, genres=genres))
        wd = copy.deepcopy(WD)
        wd["claims"]["P136"] = [item("P136", "Q38848", rank="deprecated")]
        self.assertEqual(verify(wd, MB)["genreConfidence"], "musicbrainz_only")
        with self.assertRaises(ValueError):
            verify(wd, dict(MB, genres=[]))
        with self.assertRaises(ValueError):
            verify(genre_attested=lambda labels: False)

    def test_private_summary_and_spoofed_relation_rejected(self):
        with self.assertRaises(ValueError):
            verify({"status": "accepted", "qid": Q}, MB)
        mb = copy.deepcopy(MB)
        mb["relations"][0]["url"]["resource"] = "https://www.wikidata.org.example/wiki/" + Q
        with self.assertRaises(ValueError):
            verify(WD, mb)


if __name__ == "__main__":
    unittest.main()
