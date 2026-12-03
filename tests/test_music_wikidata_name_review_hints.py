"""Targeted name lookup hints: no extra I/O and no admission authority."""
import copy
import datetime as dt
from pathlib import Path
import sys
import unittest

from scripts import music_wikidata_name_review_hints as hints
from test_music_international_admission_contract import WD,Q,M,item,external

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"automation/concerts"))
import open_world_wikidata as wd


class NameReviewHintsTests(unittest.TestCase):
    def test_strict_projection_preserves_identity_only_as_hint(self):
        raw=copy.deepcopy(WD)
        result=hints.project(raw,qid=Q,name="Example Band")
        self.assertEqual(result["musicbrainzIdHints"],[M])
        self.assertEqual(result["genreQidHints"],["Q38848"])
        self.assertEqual(result["artistTypeHint"],"Group")
        self.assertTrue(all(result[k] is False for k in (
            "identityAuthenticated","genreAuthenticated","eventPublicationAllowed")))
        self.assertEqual(raw,WD)

    def test_no_link_distinguished_from_invalid_or_multiple_links(self):
        raw=copy.deepcopy(WD)
        del raw["claims"]["P434"]
        self.assertEqual(hints.project(raw,qid=Q,name="Example Band")["musicbrainzIdHints"],[])
        raw["claims"]["P434"]=[external("invalid")]
        self.assertIsNone(hints.project(raw,qid=Q,name="Example Band"))
        raw["claims"]["P434"]=[external(M),external("12345678-1234-4234-8234-123456789abd")]
        self.assertIsNone(hints.project(raw,qid=Q,name="Example Band"))

    def test_refuse_wrong_identity_alias_only_and_unproved_person(self):
        self.assertIsNone(hints.project(WD,qid="Q9",name="Example Band"))
        self.assertIsNone(hints.project(WD,qid=Q,name="Other Band"))
        raw=copy.deepcopy(WD)
        raw["claims"]["P31"]=[item("P31","Q5")]
        self.assertIsNone(hints.project(raw,qid=Q,name="Example Band"))
        raw["claims"]["P106"]=[item("P106","Q639669")]
        self.assertEqual(hints.project(raw,qid=Q,name="Example Band")["artistTypeHint"],"Person")

    def test_hint_contract_rejects_authority_or_extra_data(self):
        valid=hints.project(WD,qid=Q,name="Example Band")
        for changed in (dict(valid,genreAuthenticated=True),
                        dict(valid,rawEntity=WD),
                        dict(valid,genreQidHints=["invalid"])):
            with self.assertRaises(ValueError):
                hints.validate(changed)

    def test_named_search_reuses_fetched_entity_without_extra_requests(self):
        calls=[]
        def request(params):
            calls.append(params["action"])
            if params["action"]=="wbsearchentities":
                return {"search":[{"id":Q,"label":"Example Band"}]}
            return {"entities":{Q:copy.deepcopy(WD)}}
        result=wd.research("Example Band",request)
        self.assertEqual(calls,["wbsearchentities","wbsearchentities","wbgetentities"])
        self.assertEqual(result["directoryReviewHints"],hints.project(WD,qid=Q,name="Example Band"))
        self.assertNotIn("genres",result)

    def test_migration_of_due_blocked_legacy_names_is_one_shot(self):
        day=dt.date(2026,12,3)
        reg={"schema":"grossesondes.concert.intake.v1","items":{
            "lead":{"status":"pending_review","candidate":{
                "officialArtistNames":["Example Band"],"date":"2027-02-10",
                "publicationAllowed":False,"reviewRequired":True,
                "reviewBucket":"genre_unknown"}}}}
        prior={"schema":wd.SCHEMA,"publicationAllowed":False,"approvalsProposed":0,
            "entries":{"example band":{"status":"hypothesis","artistName":"Example Band",
                "qid":Q,"homepageHints":[],"checkedAt":"2026-11-25",
                "identityVerified":False,"publicationAllowed":False}}}
        calls=[]
        def request(params):
            calls.append(params["action"])
            if params["action"]=="wbsearchentities":
                return {"search":[{"id":Q,"label":"Example Band"}]}
            return {"entities":{Q:copy.deepcopy(WD)}}
        result=wd.build(reg,day,prior=prior,request=request)
        self.assertEqual(result["namesChecked"],1)
        self.assertEqual(result["entries"]["example band"]["directoryReviewHints"]["musicbrainzIdHints"],[M])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(wd.build(reg,day+dt.timedelta(days=8),prior=result,
            request=lambda _:self.fail("normal 30-day cadence"))["namesChecked"],0)
        self.assertEqual(len(calls),3)
