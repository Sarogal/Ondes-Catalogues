"""Measured discovery -> exact validated institutional private proof."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
import json
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import adaptive_regional_lineage as lineage
import adaptive_regional_proof_attempts as binding
import adaptive_regional_checkpoint as checkpoint
import adaptive_regional_discovery_links as links
from regional_source_diagnostics import record_regional_diagnostics
from regional_festival_discovery import APPROVED, permitted_url
from test_adaptive_regional_checkpoint import row
from test_adaptive_regional_lineage import fixture, catalog, SEEDS, INDEX, DETAIL, TITLE, REGION, DAY, NEXT

FIRST="2026-12-29"

def measured(title=TITLE, detail=DETAIL, first=FIRST):
    when=first+"T08:00:00+00:00"
    now=datetime.fromisoformat(first+"T09:00:00+00:00")
    outcomes=[row(when=when)]
    report={"schema":"grossesondes.source-watch-report.v1","date":first,
            "regional_festival_publications":0,"regional_festival_configured_sources_review_only":1,
            checkpoint.REPORT_KEY:outcomes}
    state={"schema":"grossesondes.source-watch.v1"}
    record_regional_diagnostics(state,outcomes,APPROVED,first,permitted_url)
    entry={"candidate_url":detail,"title":title,"source_index":INDEX,"source_page":INDEX,"region":REGION,
           "firstSeen":first,"lastSeen":first,"status":"UNVERIFIED_THEME_LINK",
           "publication_authorized":False,"date_verified":False}
    report[links.REPORT]=[{**entry,"new_this_pass":True}]
    state[links.PENDING]={detail:entry}
    return checkpoint.build(None,report,state,SEEDS,now,())

def build(previous=None, cp=None, today=DAY, include=True, cat=None):
    state,queue,patch,_=fixture(today,include)
    return lineage.build(previous,state,queue,patch,cat or catalog(today),SEEDS,today,checkpoint=cp)

class ProofAttemptTests(unittest.TestCase):
    def test_exact_first_attempt_and_private_preflight(self):
        cp=measured()
        result=build(cp=cp)
        side=result["attemptLinks"]
        record=side["rows"][0]
        self.assertEqual(side["eligibleLineageKeys"],[lineage.row_key(result["rows"][0])])
        self.assertEqual(record["when"],cp["discoveryLinks"]["rows"][0]["when"])
        self.assertEqual(record["proofDigest"],fixture()[0][lineage.STATE_KEY][DETAIL]["digest"])
        self.assertEqual(record["firstProofDay"],DAY)
        self.assertIsNone(side["sourceRewards"])
        self.assertFalse(side["publicationAllowed"])
        self.assertEqual(result,build(result,cp))

    def test_no_retroactive_link_for_legacy_lineage(self):
        old=build()
        self.assertEqual(build(old,measured())["attemptLinks"]["rows"],[])

    def test_title_detail_or_first_date_mismatch_not_linked(self):
        for cp in (measured(title="Other festival 2027"), measured(detail=DETAIL+"-other"),
                   measured(first="2026-12-30")):
            self.assertEqual(build(cp=cp)["attemptLinks"]["rows"],[])

    def test_baseline_preexisting_cannot_be_eligible(self):
        from test_adaptive_regional_lineage import public
        result=build(cp=measured(),cat=catalog(DAY,public(fixture()[3])))
        self.assertEqual(len(result["attemptLinks"]["rows"]),1)
        self.assertEqual(result["attemptLinks"]["eligibleLineageKeys"],[])

    def test_missing_checkpoint_preserves_history_but_holds_current(self):
        cp=measured();before=build(cp=cp)
        later=build(before,None,NEXT,False)
        self.assertEqual(later["attemptLinks"]["rows"],before["attemptLinks"]["rows"])
        self.assertEqual(later["attemptLinks"]["eligibleLineageKeys"],[])
        self.assertFalse(later["attemptLinks"]["checkedAgainstDiscoveryLedger"])
        restored=build(later,cp,NEXT,False)
        self.assertEqual(restored["attemptLinks"]["eligibleLineageKeys"],before["attemptLinks"]["eligibleLineageKeys"])

    def test_second_discovery_is_ambiguous_and_retains_conflict(self):
        cp=measured();before=build(cp=cp)
        cp2=measured(first="2026-12-30")
        combined=deepcopy(cp)
        combined["ledger"]=checkpoint.shadow.merge(cp["ledger"],cp2["ledger"]["rows"],datetime(2026,12,30).date())
        combined["discoveryLinks"]["rows"]+=cp2["discoveryLinks"]["rows"]
        ambiguous=build(before,combined,NEXT,False)
        self.assertEqual(ambiguous["attemptLinks"]["eligibleLineageKeys"],[])
        self.assertEqual(len(ambiguous["attemptLinks"]["conflictedLineageKeys"]),1)
        self.assertEqual(build(ambiguous,cp,NEXT,False)["attemptLinks"]["eligibleLineageKeys"],[])
        self.assertEqual(build(cp=combined)["attemptLinks"]["rows"],[])

    def test_production_reader_uses_existing_private_checkpoint(self):
        cp=measured();state,queue,patch,_=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,obj in [("source-watch-state.json",state),("national-festival-discovery-review.json",queue),
                             ("patch-"+DAY+".json",patch),(checkpoint.FILE,cp)]:
                (root/name).write_text(json.dumps(obj))
            prior=(root/checkpoint.FILE).read_bytes()
            self.assertTrue(lineage.run(root,catalog(DAY),SEEDS,DAY))
            result=json.loads((root/lineage.FILE).read_text())
            self.assertEqual(len(result["attemptLinks"]["eligibleLineageKeys"]),1)
            self.assertEqual((root/checkpoint.FILE).read_bytes(),prior)

    def test_receipt_without_measured_attempt_rejected(self):
        cp=measured()
        cp["ledger"]["rows"]=[]
        with self.assertRaises(ValueError):build(cp=cp)

    def test_retained_duplicate_or_conflicting_proof_rejected(self):
        cp=measured();before=build(cp=cp)
        bad=deepcopy(before);bad["attemptLinks"]["rows"].append(bad["attemptLinks"]["rows"][0])
        with self.assertRaises(ValueError):build(bad,cp)
        bad=deepcopy(before);bad["attemptLinks"]["rows"][0]["editionDigest"]="a"*64
        with self.assertRaises(ValueError):build(bad,cp)

    def test_changed_witness_permanently_holds_eligibility(self):
        cp=measured();before=build(cp=cp)
        current={lineage.row_key(r):r for r in before["rows"]}
        w=before["attemptLinks"]["rows"][0]
        witness={k:w[k] for k in ("detailDigest","titleDigest","firstSeen","proofDigest")}
        witness["proofDigest"]="a"*64
        after=binding.bind(before["attemptLinks"],current,{w["lineageKey"]:witness},set(),
                           cp,{w["source"]},NEXT)
        self.assertEqual(after["eligibleLineageKeys"],[])
        self.assertEqual(after["conflictedLineageKeys"],[w["lineageKey"]])
        self.assertEqual(binding.bind(after,current,{},set(),cp,{w["source"]},NEXT)["eligibleLineageKeys"],[])

if __name__=="__main__":
    unittest.main()
