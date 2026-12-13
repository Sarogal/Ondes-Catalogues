"""Real protected replay using existing synthetic directory transcripts."""
import copy
import unittest
from unittest.mock import patch

from scripts import music_targeted_visual_replay as bridge
from scripts import music_visual_encyclopedia as visual
from scripts import music_wikidata_protected_targeted as targeted
from scripts import music_publisher_admission_registry as historical
from test_music_targeted_single_source_review import inputs,directory,fresh
from test_music_targeted_admission_plan import DAY
from test_music_wikidata_remote_lease import NOW
from test_music_international_admission_contract import WD,Q
from test_music_visual_encyclopedia import claim
from test_music_common_name_index import CAT


class TargetedVisualReplayTests(unittest.TestCase):
    def setUp(self):
        self.args=inputs()
        self.current=copy.deepcopy(CAT)
        self.history=historical.advance(historical.empty(),CAT,genre_attested=targeted.genre)

    def transcript(self,raw):
        request,calls=directory(raw)
        result=targeted.collect(self.args,today=DAY,request=request)
        self.assertEqual(len(calls),3)
        return result

    def preview(self,transcript,state=None):
        state=visual.empty() if state is None else state
        before=copy.deepcopy((self.args,transcript,state,self.current,self.history))
        target=targeted.planner.plan(*self.args,today=DAY,limit=1,
                                    route="wikidata_only")["candidates"][0]
        expected=targeted.replay(self.args,transcript,today=DAY,target=target,now=NOW)
        with patch("socket.create_connection",side_effect=AssertionError):
            musical,delay,proposal,report=bridge.preview(self.args,transcript,state,
                     current=self.current,history=self.history,today=DAY,now=NOW)
        self.assertEqual((musical,delay),expected)
        self.assertEqual((self.args,transcript,state,self.current,self.history),before)
        self.assertEqual(report["additionalNetworkRequests"],0)
        self.assertEqual(report["productionWrites"],0)
        self.assertFalse(report["publicationAllowed"])
        self.assertNotIn("Fixture logo",repr(report))
        return proposal,report

    def test_existing_replayed_entity_can_enrich_new_admission(self):
        raw=fresh()
        raw["lastrevid"]=101
        raw["claims"]["P154"]=[claim("Fixture logo.svg")]
        proposal,r=self.preview(self.transcript(raw))
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual(r["visualObserved"],1)
        self.assertEqual(proposal["artists"]["wikidata:"+Q]["files"],["Fixture logo.svg"])
        self.assertEqual(r["inventory"]["newLogoAssociations"],1)

    def test_missing_revision_does_not_change_musical_admission(self):
        raw=fresh()
        raw.pop("lastrevid",None)
        proposal,r=self.preview(self.transcript(raw))
        self.assertEqual(r["musicalOutcome"],"admission_proposed")
        self.assertEqual(r["status"],"revision_unavailable")
        self.assertEqual(proposal,visual.empty())

    def test_visual_fault_is_separate_from_music_result(self):
        raw=fresh()
        raw["lastrevid"]=101
        raw["claims"]["P154"]=[claim("../unsafe.svg")]
        proposal,r=self.preview(self.transcript(raw))
        self.assertEqual(r["musicalOutcome"],"admission_proposed")
        self.assertEqual(r["status"],"visual_held")
        self.assertEqual(proposal,visual.empty())

    def test_nonadmitted_music_never_creates_visual_record(self):
        raw=copy.deepcopy(WD)
        raw["lastrevid"]=101
        raw["claims"]["P154"]=[claim("Fixture logo.svg")]
        proposal,r=self.preview(self.transcript(raw))
        self.assertEqual(r["musicalOutcome"],"reciprocal_required")
        self.assertEqual(r["status"],"not_applicable")
        self.assertEqual(proposal,visual.empty())

    def test_transcript_tampering_refused_before_visual_preview(self):
        transcript=self.transcript(fresh())
        transcript["rows"][0]["params"]["search"]="Another artist"
        with patch.object(bridge.inventory,"preview") as inventory:
            with self.assertRaises(ValueError):
                bridge.preview(self.args,transcript,visual.empty(),current=self.current,
                               history=self.history,today=DAY,now=NOW)
            inventory.assert_not_called()

    def test_revision_opt_in_requests_same_three_calls_and_exact_replay(self):
        raw=fresh()
        raw["lastrevid"]=101
        raw["claims"]["P154"]=[claim("Fixture logo.svg")]
        req,calls=directory(raw)
        transcript=targeted.collect(self.args,today=DAY,request=req,include_revision=True)
        self.assertEqual(len(calls),3)
        self.assertEqual(calls[-1]["props"],"labels|aliases|claims|info")
        target=targeted.planner.plan(*self.args,today=DAY,limit=1,
                                    route="wikidata_only")["candidates"][0]
        with self.assertRaises(ValueError):
            targeted.replay(self.args,transcript,today=DAY,target=target,now=NOW)
        legacy=targeted.replay(self.args,self.transcript(raw),today=DAY,target=target,now=NOW)
        musical,delay,proposal,r=bridge.preview(self.args,transcript,visual.empty(),
                    current=self.current,history=self.history,today=DAY,now=NOW,
                    include_revision=True)
        self.assertEqual((musical,delay),legacy)
        self.assertEqual(r["status"],"simulated")
        self.assertEqual(proposal["artists"]["wikidata:"+Q]["revision"],101)
        self.assertEqual(r["additionalNetworkRequests"],0)

    def test_legacy_and_revision_transcripts_are_not_interchangeable(self):
        raw=fresh()
        legacy=self.transcript(raw)
        with self.assertRaises(ValueError):
            bridge.preview(self.args,legacy,visual.empty(),current=self.current,
                           history=self.history,today=DAY,now=NOW,include_revision=True)
