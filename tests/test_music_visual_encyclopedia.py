"""Offline common visual metadata state, never real logo images."""
import copy
import datetime as dt
import unittest

from scripts import music_visual_encyclopedia as visual
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_common_name_index import CAT
from test_music_publisher_directory_scope import wd_state,reciprocal_state
from test_music_international_admission_contract import WD,Q,M

TODAY=dt.date(2026,12,8)


def claim(name,rank="normal"):
    return {"rank":rank,"mainsnak":{"property":"P154","datatype":"commonsMedia",
                "snaktype":"value","datavalue":{"type":"string","value":name}}}


def entity(*claims,revision=100,reciprocal=False):
    raw=copy.deepcopy(WD)
    if not reciprocal:
        raw["claims"].pop("P434")
    raw["lastrevid"]=revision
    raw["claims"]["P154"]=list(claims)
    return raw


class MusicVisualEncyclopediaTests(unittest.TestCase):
    def setUp(self):
        self.current=copy.deepcopy(CAT)
        self.history=historical.advance(historical.empty(),CAT,genre_attested=genre)
        self.ss=wd_state()
        self.rs=international.empty()
        self.key="wikidata:"+Q

    def observe(self,state,raw,today=TODAY):
        before=copy.deepcopy((state,self.current,self.history,self.ss,self.rs))
        result=visual.observe(state,raw,identity_key=self.key,current=self.current,
                history=self.history,single_state=self.ss,international_state=self.rs,
                genre_attested=genre,today=today)
        self.assertEqual((state,self.current,self.history,self.ss,self.rs),before)
        self.assertFalse(result["eventPublicationAllowed"])
        return result

    def test_multiple_variants_and_missing_logo_do_not_change_admission(self):
        state=self.observe(visual.empty(),entity(claim("Fixture_logo.svg","preferred"),
                    claim("Fixture old.png"),claim("Deprecated.png","deprecated")))
        row=state["artists"][self.key]
        self.assertEqual(row["files"],["Fixture logo.svg","Fixture old.png"])
        for flag in visual.FLAGS:
            self.assertFalse(row[flag])
        self.assertEqual(visual.counts(state)["verifiedVisualReferences"],0)
        empty=self.observe(visual.empty(),entity())
        self.assertEqual(visual.counts(empty)["identitiesObserved"],1)
        self.assertEqual(visual.counts(empty)["activeFileCandidates"],0)

    def test_revision_and_withdrawal_history(self):
        state=self.observe(visual.empty(),entity(claim("Fixture logo.svg")))
        self.assertEqual(self.observe(state,entity(claim("Fixture logo.svg"))),state)
        new=self.observe(state,entity(claim("Fixture alternate.png"),revision=101))
        self.assertEqual(new["artists"][self.key]["withdrawnFiles"],["Fixture logo.svg"])
        with self.assertRaises(ValueError):
            self.observe(new,entity(claim("Fixture logo.svg")))
        with self.assertRaises(ValueError):
            self.observe(new,entity(claim("Changed.png"),revision=101))

    def test_filename_and_claim_type_rejected(self):
        for name in ("../escape.png","https://example.invalid/logo.png",
                     "fixture.svg?x=1","File:Logo.svg","bad.exe","bad\u202e.png"):
            with self.subTest(name=name),self.assertRaises(ValueError):
                self.observe(visual.empty(),entity(claim(name)))
        bad=claim("Fixture.png")
        bad["mainsnak"]["datatype"]="string"
        with self.assertRaises(ValueError):
            self.observe(visual.empty(),entity(bad))

    def test_reciprocal_binding_and_homonym(self):
        self.rs=reciprocal_state()
        with self.assertRaises(ValueError):
            self.observe(visual.empty(),entity(claim("Fixture.png")))
        self.ss=single.empty()
        self.key="reciprocal:"+Q
        state=self.observe(visual.empty(),entity(claim("Fixture.png"),reciprocal=True))
        self.assertEqual(visual.counts(state)["activeFileCandidates"],1)
        with self.assertRaises(ValueError):
            self.observe(state,entity(claim("Fixture.png")))

    def test_revocation_and_wrong_entity_block_enrichment(self):
        self.ss=single.revoke(self.ss,source="wikidata",identifier=Q)
        with self.assertRaises(ValueError):
            self.observe(visual.empty(),entity(claim("Fixture.png")))
        self.ss=wd_state()
        bad=entity(claim("Fixture.png"))
        bad["id"]="Q9999999"
        with self.assertRaises(ValueError):
            self.observe(visual.empty(),bad)
