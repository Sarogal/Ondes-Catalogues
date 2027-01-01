"""End-to-end offline discovery, private proof, publisher receipt and Pages."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
import tempfile
import json
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import adaptive_regional_publication as observation
import adaptive_regional_discovery_links as discovery
import adaptive_regional_lineage as lineage
from grossesondes_institutional_edition import private_proposal
from grossesondes_institutional_receipts import KEY, advance, accepted_proof
from test_adaptive_regional_lineage import fixture, public, catalog, SEEDS, SOURCE, DETAIL, TITLE, DATES, DAY, NEXT
from test_adaptive_regional_publication import encode, head_for
from test_adaptive_regional_proof_attempts import measured


def inputs(two=False):
    state,queue,patch,p=fixture()
    cp=measured()
    proposals=[p]
    if two:
        detail=DETAIL.replace("rivages","vallees")
        title=TITLE.replace("Rivages","Vallees")
        source={**SOURCE,"url":detail,"title":title,"dossier_id":"fixture-vallees-2027"}
        p2=private_proposal(source,DATES,DAY)
        assert p2 is not None
        state[discovery.PENDING][detail]={**state[discovery.PENDING][DETAIL],"candidate_url":detail,"title":title}
        state[lineage.STATE_KEY][detail]={**state[lineage.STATE_KEY][DETAIL],
                                        "digest":lineage.proof_digest(source,p2)}
        q2=deepcopy(queue["dossiers"][0]);q2.update(id=source["dossier_id"],normalized_name="festival des vallees")
        q2["sources"][0]["url"]=detail;queue["dossiers"].append(q2)
        patch["additions"].append(p2);proposals.append(p2)
        second={**cp["discoveryLinks"]["rows"][0],"detailDigest":discovery.digest(detail),
                "titleDigest":discovery.digest(title)}
        cp["discoveryLinks"]["rows"].append(second)
    old=catalog(DAY)
    private=lineage.build(None,state,queue,patch,old,SEEDS,DAY,checkpoint=cp)
    new=catalog(NEXT,*map(public,proposals));data=encode(new)
    head=head_for(new,data)
    head[KEY]=advance(head_for(old,encode(old)),head,old,new,
                      [accepted_proof(p,public(p)) for p in proposals])
    return cp,private,new,data,head


def build(cp,private,new,data,head,previous=None,today=NEXT):
    return observation.build(previous,private,new,new,data,head,SEEDS,today,checkpoint=cp)


class PublicationAttemptTests(unittest.TestCase):
    def test_exact_published_receipt_to_measured_attempt(self):
        cp,private,new,data,head=inputs()
        result=build(cp,private,new,data,head)
        linked=result["attemptMatches"]
        self.assertEqual(linked["status"],"observed")
        self.assertEqual(len(linked["matchedReceipts"]),1)
        self.assertEqual(linked["matchedReceipts"][0]["receiptId"],head[KEY]["receipts"][0]["receiptId"])
        self.assertEqual(len(linked["matchedAttempts"]),1)
        self.assertEqual(linked["matchedAttempts"][0]["discoveryRequests"],2)
        self.assertIsNone(linked["verifiedYieldPerRequest"])
        self.assertIsNone(linked["sourceRewards"])
        self.assertFalse(linked["causalityProven"])
        self.assertEqual(result,build(cp,private,new,data,head,result))

    def test_multiple_publications_same_attempt_cost_counted_once(self):
        cp,private,new,data,head=inputs(two=True)
        result=build(cp,private,new,data,head)
        linked=result["attemptMatches"]
        self.assertEqual(len(linked["matchedReceipts"]),2)
        self.assertEqual(len(linked["matchedAttempts"]),1)
        self.assertEqual(len(linked["matchedAttempts"][0]["receiptIds"]),2)
        self.assertEqual(linked["observedTransportBySourceMethod"][0]["observedDiscoveryRequests"],2)
        self.assertEqual(linked["observedTransportBySourceMethod"][0]["currentReceiptMatches"],2)

    def test_missing_checkpoint_not_false_zero_or_lost_publication(self):
        cp,private,new,data,head=inputs()
        result=build(None,private,new,data,head)
        self.assertEqual(result["latest"]["current"]["exactPublishedMatches"],1)
        linked=result["attemptMatches"]
        self.assertEqual(linked["status"],"missing_private_linkage")
        self.assertIsNone(linked["unmatchedAttemptOutcome"])
        self.assertEqual(linked["matchedReceipts"],[])

    def test_changed_public_edition_loses_current_match_not_history(self):
        cp,private,new,data,head=inputs()
        initial=build(cp,private,new,data,head)
        later=catalog("2027-01-02",{**new["festivals"][0],"status":"Annulé"})
        raw=encode(later);later_head=head_for(later,raw)
        later_head[KEY]=advance(head,later_head,new,later,[])
        result=build(cp,private,later,raw,later_head,initial,"2027-01-02")
        self.assertEqual(result["rows"],initial["rows"])
        self.assertEqual(result["attemptMatches"]["matchedReceipts"],[])
        self.assertIsNone(result["attemptMatches"]["observedTransportBySourceMethod"][0]["remainingAttemptOutcomes"])

    def test_new_conflict_overrides_previous_eligible_key(self):
        cp,private,new,data,head=inputs()
        private["attemptLinks"]["conflictedLineageKeys"]=private["attemptLinks"]["eligibleLineageKeys"]
        result=build(cp,private,new,data,head)
        self.assertEqual(result["latest"]["current"]["exactPublishedMatches"],1)
        self.assertEqual(result["attemptMatches"]["matchedReceipts"],[])
        self.assertEqual(result["attemptMatches"]["unmatchedCurrentReceipts"],{"no_exclusive_current_attempt":1})

    def test_malformed_transport_does_not_invalidate_real_deployment(self):
        cp,private,new,data,head=inputs()
        cp["ledger"]["rows"]=[]
        result=build(cp,private,new,data,head)
        self.assertEqual(result["attemptMatches"]["status"],"invalid_private_linkage")
        self.assertEqual(result["latest"]["current"]["exactPublishedMatches"],1)

    def test_origin_detail_must_match_public_source(self):
        cp,private,new,data,head=inputs()
        cp["discoveryLinks"]["rows"][0]["detailDigest"]="a"*64
        private["attemptLinks"]["rows"][0]["detailDigest"]="a"*64
        result=build(cp,private,new,data,head)
        self.assertEqual(result["attemptMatches"]["matchedReceipts"],[])
        self.assertEqual(result["attemptMatches"]["unmatchedCurrentReceipts"],{"receipt_origin_mismatch":1})

    def test_live_observer_reuses_private_checkpoint_without_mutation(self):
        cp,private,new,data,head=inputs()
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/"private";folder.mkdir();checkout=Path(tmp)/"checkout"
            (checkout/"docs/grossesondes").mkdir(parents=True)
            (checkout/"reviews").mkdir()
            (checkout/"docs/grossesondes/festivals.json").write_bytes(data)
            (checkout/"reviews/grossesondes-published-head.json").write_text(json.dumps(head))
            (folder/lineage.FILE).write_text(json.dumps(private))
            transport=folder/observation.TRANSPORT_FILE;transport.write_text(json.dumps(cp));before=transport.read_bytes()
            with patch.object(observation,"load_indexes",return_value=SEEDS):
                self.assertTrue(observation.save(folder,new,new,NEXT,checkout=checkout))
            result=json.loads((folder/observation.FILE).read_text())
            self.assertEqual(len(result["attemptMatches"]["matchedReceipts"]),1)
            self.assertEqual(transport.read_bytes(),before)

    def test_unmatched_recorded_attempt_is_not_editorial_failure(self):
        cp,private,new,data,head=inputs()
        r=deepcopy(cp["ledger"]["rows"][0]);r["when"]="2026-12-29T08:30:00+00:00"
        cp["ledger"]["rows"].append(r)
        result=build(cp,private,new,data,head)
        stats=result["attemptMatches"]["observedTransportBySourceMethod"][0]
        self.assertEqual(stats["observedAttempts"],2)
        self.assertEqual(stats["observedDiscoveryRequests"],4)
        self.assertEqual(stats["attemptsWithCurrentReceiptMatch"],1)
        self.assertIsNone(stats["remainingAttemptOutcomes"])
        self.assertIsNone(stats["verifiedYieldPerRequest"])

if __name__=="__main__":
    unittest.main()
