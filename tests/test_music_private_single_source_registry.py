"""Offline single-source durable registry tests."""
import copy
import datetime as dt
import unittest
from scripts import music_private_single_source_registry as reg
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_contract import WD, MB, Q, M

DAY = dt.date(2026, 12, 2)


class PrivateSingleSourceRegistryTests(unittest.TestCase):
    def wd(self, state, today=DAY):
        entity = copy.deepcopy(WD)
        del entity["claims"]["P434"]
        return reg.admit_wikidata(state, entity, expected_qid=Q,
               expected_name="Example Band", today=today, genre_attested=genre)

    def mb(self, state):
        return reg.admit_musicbrainz(state, dict(MB, relations=[]), expected_mbid=M,
                expected_name="Example Band", today=DAY, genre_attested=genre)

    def test_persistent_and_idempotent(self):
        old = reg.empty()
        result = self.wd(old)
        self.assertEqual(old, reg.empty())
        row = result["artists"]["wikidata:"+Q]
        self.assertEqual(row["admittedAt"], DAY.isoformat())
        self.assertEqual(row["genreEvidenceLicense"], "CC0-1.0")
        self.assertEqual(self.wd(result, DAY+dt.timedelta(days=365)), result)
        self.assertFalse(reg.lookup(result, source="wikidata", identifier=Q,
                         official_artist_name="Example Band")["eventPublicationAllowed"])

    def test_distinct_ids_same_name_never_merge_or_authorize(self):
        result = self.mb(self.wd(reg.empty()))
        self.assertEqual(len(result["artists"]), 2)
        with self.assertRaises(ValueError):
            reg.lookup(result, source="wikidata", identifier=Q,
                       official_artist_name="Example Band")

    def test_external_homonym_and_wrong_name_block_lookup(self):
        result = self.wd(reg.empty())
        for name, others in (("Other Band", []), ("Example Band", ["Example Band"])):
            with self.assertRaises(ValueError):
                reg.lookup(result, source="wikidata", identifier=Q,
                           official_artist_name=name, other_known_names=others)

    def test_revocation_is_sticky(self):
        result = reg.revoke(self.wd(reg.empty()), source="wikidata", identifier=Q)
        self.assertEqual(result["artists"], {})
        with self.assertRaises(ValueError):
            self.wd(result)

    def test_provenance_and_authority_tampering_refused(self):
        result = self.mb(reg.empty())
        for field, value in (("genreEvidenceLicense","CC0-1.0"),
                             ("eventPublicationAllowed",True),
                             ("sourceUrl","https://other.example/"),
                             ("commercialReuseCleared",True)):
            bad = copy.deepcopy(result)
            bad["artists"]["musicbrainz:"+M][field] = value
            with self.assertRaises(ValueError):
                reg.validate(bad)

    def test_site_only_persistent_with_url_bound_identifier(self):
        source = {"sourceRole":"artist_official","enabled":True,
                  "artistId":"local-1","url":"https://band.example/"}
        cat = {"artists":[{"id":"local-1","name":"Example Band","artistType":"Group"}]}
        html = "<head><title>Example Band</title></head><body><p>Example Band is a death metal band.</p></body>"
        state = reg.admit_official_site(reg.empty(), source, cat, html, source["url"],
                                        today=DAY, genre_attested=genre)
        row = next(iter(state["artists"].values()))
        self.assertEqual(row["source"], "official_site")
        self.assertEqual(row["genres"], ["Death Metal"])
        self.assertFalse(reg.lookup(state, source="official_site",
                         identifier=row["sourceIdentifier"],
                         official_artist_name="Example Band")["eventPublicationAllowed"])
