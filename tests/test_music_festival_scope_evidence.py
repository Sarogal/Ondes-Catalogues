"""Offline performer evidence tests; no source or identity trust by name."""
import copy
import datetime as dt
import unittest

from scripts import music_festival_scope_evidence as evidence
from test_music_festival_trust_policy import fixture
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre

TODAY = dt.date(2026, 12, 17)
MBID = "12345678-1234-1234-1234-123456789abc"


def inputs(index=2):
    policy = fixture()
    edition = policy["editions"][index]
    festival = dict(edition, status="Confirmé")
    artist = {"@type":"MusicGroup", "name":"Example Band",
              "sameAs":["https://musicbrainz.org/artist/"+MBID], "genre":"black metal"}
    raw = {"@type":"MusicEvent", "url":edition["reviewUrl"],
           "startDate":edition["startDate"], "endDate":edition["endDate"],
           "eventStatus":"https://schema.org/EventScheduled", "performer":[artist]}
    entity = {"id":MBID, "name":"Example Band", "type":"Group", "genres":[]}
    return policy, festival, raw, entity


def verify(args):
    return evidence.verify(*args, actual_url=args[2]["url"], expected_mbid=MBID,
                           expected_name="Example Band", today=TODAY, genre_attested=genre)


class FestivalScopeEvidenceTests(unittest.TestCase):
    def test_explicit_individual_genre_and_no_authority(self):
        for index in (0, 2):
            r = verify(inputs(index))
            self.assertEqual(r["outcome"], "individual_genre_corroborated")
            self.assertEqual(r["genres"], ["black metal"])
            self.assertFalse(r["admissionAllowed"])
            self.assertFalse(r["eventPublicationAllowed"])
            self.assertTrue(r["requiresEditorialAdmission"])

    def test_specialized_scope_never_invents_genre(self):
        for index, expected in ((0,"individual_genre_required"),
                                (2,"specialized_scope_review_required")):
            a = inputs(index)
            del a[2]["performer"][0]["genre"]
            a[2]["genre"] = "black metal"
            r = verify(a)
            self.assertEqual(r["outcome"], expected)
            self.assertEqual(r["genres"], [])

    def test_name_only_and_wrong_identity_rejected(self):
        for change in ({"sameAs":[]}, {"sameAs":["https://musicbrainz.org/artist/wrong"]},
                       {"@type":"Person"}):
            a = inputs()
            a[2]["performer"][0].update(change)
            with self.assertRaises(ValueError):
                verify(a)
        a = inputs()
        a[3]["name"] = "Other Band"
        with self.assertRaises(ValueError):
            verify(a)

    def test_edition_source_and_cancellation(self):
        for change in ({"startDate":"2027-01-01"}, {"url":"https://example.org"},
                       {"eventStatus":"https://schema.org/EventCancelled"}):
            a = inputs()
            a[2].update(change)
            with self.assertRaises(ValueError):
                verify(a)

    def test_homonyms_never_admitted(self):
        a = inputs()
        a[2]["performer"].append(dict(a[2]["performer"][0], name="Exámple Band"))
        with self.assertRaises(ValueError):
            verify(a)

    def test_out_of_scope_explicit_genre_and_electronic_conflict(self):
        a = inputs()
        a[2]["performer"][0]["genre"] = "classical music"
        with self.assertRaises(ValueError):
            verify(a)
        a = inputs()
        a[3]["genres"] = [{"name":"hardcore techno", "count":2}]
        with self.assertRaises(ValueError):
            verify(a)

    def test_immutable_inputs(self):
        a = inputs()
        old = copy.deepcopy(a)
        verify(a)
        self.assertEqual(a, old)


if __name__ == "__main__":
    unittest.main()
