"""Single-source qualification, no network or publication authority."""
import copy
import datetime as dt
import unittest

from scripts import music_independent_source_evidence as single
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_contract import WD, MB, Q, M, item

DAY = dt.date(2026, 12, 2)


class IndependentSourceTests(unittest.TestCase):
    def wd(self, entity):
        return single.wikidata(entity, expected_qid=Q, expected_name="Example Band",
                               today=DAY, genre_attested=genre)

    def mb(self, entity):
        return single.musicbrainz(entity, expected_mbid=M, expected_name="Example Band",
                                  today=DAY, genre_attested=genre)

    def test_wikidata_only_group_no_mbid_required(self):
        wd = copy.deepcopy(WD)
        del wd["claims"]["P434"]
        result = self.wd(wd)
        self.assertEqual(result["sourceIdentifier"], Q)
        self.assertEqual(result["genres"], ["heavy metal"])
        self.assertEqual(result["genreEvidenceLicense"], "CC0-1.0")
        self.assertTrue(result["requiresEditorialAdmission"])
        self.assertFalse(result["eventPublicationAllowed"])

    def test_wikidata_human_requires_explicit_musical_occupation(self):
        wd = copy.deepcopy(WD)
        del wd["claims"]["P434"]
        wd["claims"]["P31"] = [item("P31", "Q5")]
        with self.assertRaises(ValueError):
            self.wd(wd)
        wd["claims"]["P106"] = [item("P106", "Q639669")]
        self.assertEqual(self.wd(wd)["artistType"], "Person")

    def test_musicbrainz_only_no_qid_required_mixed_styles_allowed(self):
        mb = dict(MB, relations=[], genres=[{"name":"heavy metal","count":2},
                                           {"name":"reggae","count":3}])
        result = self.mb(mb)
        self.assertEqual(result["sourceIdentifier"], M)
        self.assertEqual(result["genres"], ["heavy metal"])
        self.assertEqual(result["genreEvidenceLicense"], "CC-BY-NC-SA-3.0")
        self.assertFalse(result["commercialReuseCleared"])

    def test_existing_crosslinks_do_not_bypass_reciprocal_review(self):
        with self.assertRaises(ValueError):
            self.wd(WD)
        with self.assertRaises(ValueError):
            self.mb(MB)

    def test_tags_wrong_name_or_unknown_genre_are_not_enough(self):
        for mb in (dict(MB, relations=[], genres=[], tags=MB["genres"]),
                   dict(MB, relations=[], name="Other Band"),
                   dict(MB, relations=[], genres=[{"name":"hardcore techno","count":2}]),
                   dict(MB, relations=[], genres=[{"name":"heavy metal","count":True}])):
            with self.assertRaises(ValueError):
                self.mb(mb)

    def test_official_site_only_fresh_direct_description(self):
        source = {"sourceRole":"artist_official", "enabled":True,
                  "artistId":"local-1", "url":"https://band.example/"}
        cat = {"artists":[{"id":"local-1","name":"Example Band","artistType":"Group"}]}
        html = "<head><title>Example Band</title></head><body><p>Example Band is a death metal band.</p></body>"
        result = single.official_site(source, cat, html, source["url"],
                                      today=DAY, genre_attested=genre)
        self.assertEqual(result["source"], "official_site")
        self.assertEqual(result["genres"], ["Death Metal"])
        self.assertFalse(result["eventPublicationAllowed"])
        for src, url, page in ((dict(source, sourceRole="promoter_official"), source["url"], html),
                               (source, "https://other.example/", html),
                               (source, source["url"], html.replace("is a death metal band","is influenced by death metal"))):
            with self.assertRaises(ValueError):
                single.official_site(src, cat, page, url, today=DAY, genre_attested=genre)
