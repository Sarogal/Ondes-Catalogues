"""Offline durable international artist admissions and revocations."""
import copy
import datetime as dt
import unittest

from scripts import music_international_admission_registry as reg
from scripts.concerts_cloud_sync import generic_publisher_genre_attested
from test_music_international_admission_contract import WD, MB, Q, M, external

DAY = dt.date(2026, 12, 2)
Q2 = "Q98765"
M2 = "12345678-1234-4234-8234-123456789abd"


def admit(state, wd=WD, mb=MB, **changes):
    kwargs = dict(expected_qid=Q, expected_mbid=M, today=DAY,
                  genre_attested=generic_publisher_genre_attested)
    kwargs.update(changes)
    return reg.admit(state, wd, mb, **kwargs)


def lookup(state, **changes):
    kwargs = dict(wikidata_id=Q, musicbrainz_id=M, official_artist_name="Example Band")
    kwargs.update(changes)
    return reg.lookup(state, **kwargs)


class DurableInternationalTests(unittest.TestCase):
    def test_admission_without_any_concert_and_no_expiration(self):
        state = admit(reg.empty())
        self.assertEqual(state["artists"][Q]["status"], "accepted")
        self.assertEqual(state["artists"][Q]["admittedAt"], DAY.isoformat())
        proof = lookup(state)
        self.assertFalse(proof["eventPublicationAllowed"])
        self.assertNotIn("genres", proof)
        self.assertEqual(admit(state, today=dt.date(2040, 1, 1)), state)

    def test_one_source_admission_is_durable_and_provenance_checked(self):
        state = admit(reg.empty(), mb=dict(MB, genres=[]))
        row = state["artists"][Q]
        self.assertEqual(row["genreConfidence"], "wikidata_only")
        self.assertEqual(row["genreEvidenceLicenses"], {"wikidata:P136": "CC0-1.0"})
        self.assertEqual(row["genreEvidenceBySource"], {"wikidata:P136": ["Q38848"]})
        self.assertFalse(lookup(state)["eventPublicationAllowed"])
        for field, value in (("genreConfidence", "shared_genre"),
                             ("genreEvidenceLicenses", {"musicbrainz:genre-associations": "CC0-1.0"}),
                             ("genreEvidenceBySource", {"wikidata:P136": ["Q3071"]})):
            bad = copy.deepcopy(state)
            bad["artists"][Q][field] = value
            with self.assertRaises(ValueError):
                reg.validate(bad)

    def test_revocation_is_sticky_for_both_ids(self):
        state = reg.revoke(admit(reg.empty()), wikidata_id=Q, musicbrainz_id=M)
        self.assertEqual(state["artists"], {})
        self.assertEqual(state["revokedWikidataIds"], [Q])
        self.assertEqual(state["revokedMusicBrainzIds"], [M])
        with self.assertRaises(ValueError):
            admit(state)
        with self.assertRaises(ValueError):
            lookup(state)

    def test_name_alone_or_wrong_identifier_does_not_authorize(self):
        state = admit(reg.empty())
        for changes in ({"musicbrainz_id": M2}, {"wikidata_id": Q2},
                        {"official_artist_name": "Example Band Tribute"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                lookup(state, **changes)

    def test_homonyms_are_separate_admissions_but_lookup_holds(self):
        state = admit(reg.empty())
        wd, mb = copy.deepcopy((WD, MB))
        wd["id"] = Q2
        wd["claims"]["P434"] = [external(M2)]
        mb["id"] = M2
        mb["relations"][0]["url"]["resource"] = "https://www.wikidata.org/wiki/" + Q2
        updated = admit(state, wd, mb, expected_qid=Q2, expected_mbid=M2)
        self.assertEqual(len(updated["artists"]), 2)
        with self.assertRaises(ValueError):
            lookup(updated)

    def test_no_silent_reassignment_or_private_report_admission(self):
        state = admit(reg.empty())
        wd, mb = copy.deepcopy((WD, MB))
        wd["claims"]["P434"] = [external(M2)]
        mb["id"] = M2
        with self.assertRaises(ValueError):
            admit(state, wd, mb, expected_mbid=M2)
        with self.assertRaises(ValueError):
            admit(state, {"status": "accepted"}, MB)

    def test_input_state_is_not_mutated_and_invalid_genre_receipts_rejected(self):
        state = reg.empty()
        before = copy.deepcopy((state, WD, MB))
        updated = admit(state)
        self.assertEqual((state, WD, MB), before)
        updated["artists"][Q]["genres"] = ["Jazz"]
        with self.assertRaises(ValueError):
            lookup(updated)


if __name__ == "__main__":
    unittest.main()
