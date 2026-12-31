"""Regression tests for the regional pre-observation reference."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import adaptive_regional_comparison as comparison
import adaptive_regional_checkpoint as checkpoint
from automation.common import adaptive_source_shadow as shadow
from test_adaptive_regional_checkpoint import fixture, row, SEEDS, NOW

A="festival:aaaaa"
B="festival:bbbbb"
C="festival:ccccc"
POOL={A:{"method":comparison.ROOT,"group":"A","mandatory":False},
      B:{"method":comparison.ROOT,"group":"B","mandatory":False},
      C:{"method":comparison.ROOT,"group":"B","mandatory":False}}
NOW2=datetime(2026,12,31,9,tzinfo=timezone.utc)

def attempt(source, when, status="read", requests=2, method="regional_index_root:urllib"):
    return shadow.observation(source,method,when,status,requests=requests,elapsed_ms=20,
                              pages_read=1 if status=="read" else None,raw_leads=99)

def earlier():
    return [attempt(A,"2026-12-30T06:00:00+00:00"),attempt(B,"2026-12-30T07:00:00+00:00"),
            attempt(C,"2026-12-30T08:00:00+00:00")]

def prior():
    return {"ledger":{"rows":earlier()},"comparisonRegistryDigest":comparison.digest(POOL)}

def latest(prev, incoming, unknown=None, pool=POOL):
    return comparison.compare(prev,incoming,unknown or {},pool,NOW2)["cycles"][-1]

class ComparisonTests(unittest.TestCase):
    def test_pre_observation_reference_vs_actual_no_counterfactual(self):
        actual=[attempt(A,"2026-12-31T08:00:00+00:00","error",3)]
        result=latest(prior(),actual)
        self.assertEqual(result["proposedRoots"],[A])
        self.assertEqual(result["observedMeasuredRoots"],[A])
        self.assertEqual(result["overlapRootTransport"]["errors"],1)
        self.assertEqual(result["overlapRootTransport"]["requests"],3)
        self.assertIsNone(result["causalGain"])
        self.assertIsNone(result["sourceRewards"])
        self.assertIsNone(result["verifiedYieldPerRequest"])
        self.assertFalse(result["selectionApplied"])
        # If current A were included in ranking, B would be oldest instead.
        post=shadow.ranking({"rows":[{**r,"method":comparison.ROOT} for r in earlier()+actual]},
                            POOL,1,NOW2.date())
        self.assertEqual(post["optionalProposed"],[B])

    def test_disjoint_proposal_does_not_invent_zero_cost_or_outcome(self):
        result=latest(prior(),[attempt(B,"2026-12-31T08:00:00+00:00")])
        self.assertEqual(result["proposedCoverage"],{"A":1})
        self.assertEqual(result["observedCoverage"],{"B":1})
        self.assertEqual(result["overlapRootTransport"]["attempts"],0)
        self.assertIsNone(result["overlapRootTransport"]["requests"])
        self.assertIsNone(result["unvisitedProposalOutcome"])

    def test_partial_and_registry_change_hold(self):
        current=[attempt(A,"2026-12-31T08:00:00+00:00")]
        self.assertEqual(latest(prior(),current,{"unmeasured":1})["heldReason"],"partial_or_unmeasured")
        changed=deepcopy(POOL);changed[A]["group"]="X"
        self.assertEqual(latest(prior(),current,pool=changed)["heldReason"],"no_prior_registry_baseline")
        self.assertEqual(latest(None,current)["heldReason"],"no_prior_registry_baseline")

    def test_nonchronological_and_partial_replay(self):
        current=[attempt(A,"2026-12-31T08:00:00+00:00")]
        p=prior();p["ledger"]["rows"].append(attempt(B,"2026-12-31T08:30:00+00:00"))
        self.assertEqual(latest(p,current)["heldReason"],"nonchronological")
        p["ledger"]["rows"]+=current
        self.assertEqual(latest(p,current)["heldReason"],"replayed_or_overlapping_attempts")

    def test_duplicate_roots_are_not_comparable(self):
        self.assertEqual(latest(prior(),[attempt(A,"2026-12-31T07:00:00+00:00"),
                                        attempt(A,"2026-12-31T08:00:00+00:00")])["heldReason"],"duplicate_root")

    def test_pagination_not_an_independent_root_or_cost(self):
        root=attempt(A,"2026-12-31T08:00:00+00:00")
        page=attempt(A,"2026-12-31T08:01:00+00:00",requests=8,method="regional_index_pagination:urllib:"+"a"*64)
        result=latest(prior(),[root,page])
        self.assertEqual(result["observedRootTransport"]["requests"],2)
        self.assertEqual(result["observedMeasuredRoots"],[A])
        self.assertEqual(comparison.compare(prior(),[page],{},POOL,NOW2)["cycles"],[])

    def test_idempotent_retry_preserves_original_reference(self):
        current=[attempt(A,"2026-12-31T08:00:00+00:00")]
        p=prior();original=comparison.compare(p,current,{},POOL,NOW2)
        p["comparisonHistory"]=original;p["ledger"]["rows"]+=current
        self.assertEqual(original,comparison.compare(p,current,{},POOL,NOW2))

    def test_retention_and_duplicate_history(self):
        current=[attempt(A,"2026-12-31T08:00:00+00:00")]
        p=prior();history=comparison.compare(p,current,{},POOL,NOW2)
        history["cycles"][0]["day"]="2026-09-01"
        p["comparisonHistory"]=history
        self.assertEqual(comparison.compare(p,[],{},POOL,NOW2)["cycles"],[])
        history["cycles"][0]["day"]="2026-12-30"
        history["cycles"].append(history["cycles"][0])
        with self.assertRaises(ValueError):
            comparison.compare(p,current,{},POOL,NOW2)

    def test_checkpoint_persists_reference_and_replay(self):
        report,state=fixture(row())
        first=checkpoint.build(None,report,state,SEEDS,NOW,())
        self.assertEqual(first["comparisonHistory"]["cycles"][0]["heldReason"],"no_prior_registry_baseline")
        report,state=fixture(row(when="2026-12-31T08:30:00+00:00"))
        second=checkpoint.build(first,report,state,SEEDS,NOW,())
        self.assertEqual(len(second["comparisonHistory"]["cycles"]),2)
        eligible=[r for r in second["comparisonHistory"]["cycles"] if r["heldReason"] is None]
        self.assertEqual(len(eligible),1)
        self.assertEqual(eligible[0]["proposedRoots"],["festival:na-limoges-rock"])
        self.assertEqual(second,checkpoint.build(second,report,state,SEEDS,NOW,()))
        self.assertIsNone(second["latest"]["sourceRewards"])

if __name__=="__main__":
    unittest.main()
