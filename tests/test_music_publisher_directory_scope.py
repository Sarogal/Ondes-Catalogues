"""Offline Publisher scope reuse, never event authority."""
import copy
import datetime as dt
import unittest

from scripts import music_publisher_directory_scope as bridge
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as reciprocal
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_contract import WD, MB, Q, M

DAY = dt.date(2026, 12, 4)
WD_URL = "https://www.wikidata.org/wiki/"+Q
MB_URL = "https://musicbrainz.org/artist/"+M


def person(*links, **updates):
    return dict({"@type":"MusicGroup", "name":"Example Band",
                 "sameAs":list(links)}, **updates)


def wd_state():
    raw = copy.deepcopy(WD)
    raw["claims"].pop("P434")
    return single.admit_wikidata(single.empty(),raw,expected_qid=Q,
                     expected_name="Example Band",today=DAY,genre_attested=genre)


def reciprocal_state():
    return reciprocal.admit(reciprocal.empty(),WD,MB,expected_qid=Q,
                            expected_mbid=M,today=DAY,genre_attested=genre)


def verify(p, ss=None, rs=None, others=()):
    return bridge.performer_scope(p, wd_state() if ss is None else ss,
                     reciprocal.empty() if rs is None else rs,
                     other_known_names=others,genre_attested=genre)


class PublisherDirectoryScopeTests(unittest.TestCase):
    def test_explicit_wikidata_performer_link_scope_only(self):
        state = wd_state()
        before = copy.deepcopy(state)
        result = verify(person(WD_URL),ss=state)
        self.assertEqual(result,{"scope":"artist_music_only","source":"wikidata",
                         "eventPublicationAllowed":False,"genreMetadataCopied":False})
        self.assertEqual(state,before)

    def test_name_only_and_wrong_artist_never_authorize(self):
        for p in (person(), person(WD_URL,name="Other Band"),
                  person(WD_URL,**{"@type":"Organization"}),
                  person(WD_URL,**{"@type":"Person"})):
            with self.assertRaises(ValueError):
                verify(p)

    def test_spoofed_or_conflicting_links_refused(self):
        for links in ((WD_URL+"?x=1",), ("https://www.wikidata.org.evil.example/wiki/"+Q,),
                      (WD_URL,"https://www.wikidata.org/wiki/Q8"),
                      (WD_URL,MB_URL)):
            with self.assertRaises(ValueError):
                verify(person(*links))

    def test_reciprocal_requires_both_event_attributed_ids(self):
        state = reciprocal_state()
        result = verify(person(WD_URL,MB_URL),ss=single.empty(),rs=state)
        self.assertEqual(result["source"],"reciprocal")
        for url in (WD_URL,MB_URL):
            with self.assertRaises(ValueError):
                verify(person(url),ss=single.empty(),rs=state)

    def test_known_homonym_and_cross_registry_conflict_refused(self):
        with self.assertRaises(ValueError):
            verify(person(WD_URL),others=["Example Bánd"])
        with self.assertRaises(ValueError):
            verify(person(WD_URL,MB_URL),rs=reciprocal_state())

    def test_revocation_in_either_registry_blocks(self):
        ss = single.revoke(wd_state(),source="wikidata",identifier=Q)
        with self.assertRaises(ValueError):
            verify(person(WD_URL),ss=ss)
        rs = reciprocal.revoke(reciprocal_state(),wikidata_id=Q,musicbrainz_id=M)
        with self.assertRaises(ValueError):
            verify(person(WD_URL),rs=rs)

    def test_musicbrainz_single_source_does_not_copy_metadata(self):
        ss = single.admit_musicbrainz(single.empty(),dict(MB,relations=[]),
                   expected_mbid=M,expected_name="Example Band",today=DAY,genre_attested=genre)
        result = verify(person(MB_URL),ss=ss)
        self.assertEqual(result["source"],"musicbrainz")
        self.assertFalse(result["genreMetadataCopied"])
