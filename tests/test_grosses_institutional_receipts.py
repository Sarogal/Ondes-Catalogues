"""Offline publication receipt contracts; no fetch and no publication."""
import copy
from pathlib import Path
import sys
import json
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from grossesondes_institutional_receipts import (
    KEY, advance, accepted_proof, digest, edition_digest,
)
from grossesondes_institutional_edition import private_proposal, validate_independent

TODAY="2026-12-31"
NEXT="2027-01-01"
INDEX="https://agenda.montpellier.fr/"
DETAIL="https://agenda.montpellier.fr/evenement/metal-des-garrigues-2027"
TITLE="Festival Metal des Garrigues 2027"


def fixture():
    proposal=private_proposal({"index_url":INDEX,"index_page":INDEX,"url":DETAIL,
                               "title":TITLE,"year":2027},("2027-06-04","2027-06-05"),TODAY)
    row=validate_independent(proposal,"<main><h1>"+TITLE+"</h1><p>Les 4 et 5 juin 2027, festival de métal.</p></main>",TODAY)
    assert row is not None
    return proposal,row,accepted_proof(proposal,row)


def calendar(day,*rows):
    return {"schema":1,"generatedAt":day,"festivals":list(rows)}


def head(doc,blob):
    return {"currentBlobSha":blob*40,"generatedAt":doc["generatedAt"],"calendarCount":len(doc["festivals"])}


def first():
    p,row,proof=fixture()
    old=calendar("2026-12-30")
    new=calendar(TODAY,row)
    oldhead=head(old,"a")
    newhead=head(new,"b")
    result=advance(oldhead,newhead,old,new,[proof])
    return old,new,oldhead,newhead,result,proof


class InstitutionalReceiptsTests(unittest.TestCase):
    def test_exact_binding_uses_same_private_lineage_hashes(self):
        p,row,proof=fixture()
        sys.path.insert(0,str(ROOT/"festival-automation"))
        from adaptive_regional_lineage import edition_digest as private_digest, digest as private_hash
        self.assertEqual(proof["editionDigest"],private_digest(p))
        self.assertEqual(proof["editionDigest"],edition_digest(row))
        self.assertEqual(proof["pageDigest"],private_hash(INDEX))
        self.assertEqual(proof["rootDigest"],private_hash(INDEX))
        self.assertNotIn(INDEX,json.dumps(proof))
        self.assertNotIn(DETAIL,json.dumps(proof))

    def test_receipt_is_bound_to_changed_generation(self):
        _,new,oldhead,newhead,result,proof=first()
        self.assertEqual(len(result["receipts"]),1)
        receipt=result["receipts"][0]
        self.assertEqual(receipt["publishedBlobSha"],newhead["currentBlobSha"])
        self.assertEqual(receipt["previousBlobSha"],oldhead["currentBlobSha"])
        self.assertEqual(receipt["publishedAt"],TODAY)
        self.assertEqual(receipt["editionDigest"],proof["editionDigest"])
        self.assertEqual(result["headBlobSha"],newhead["currentBlobSha"])
        self.assertEqual(receipt["receiptId"],digest({k:v for k,v in receipt.items() if k!="receiptId"}))

    def test_unaccepted_or_already_published_row_not_credited(self):
        old,new,oldhead,newhead,_,proof=first()
        self.assertEqual(advance(oldhead,newhead,old,new,[])["receipts"],[])
        old=calendar("2026-12-30",new["festivals"][0])
        self.assertEqual(advance(head(old,"a"),newhead,old,new,[proof])["receipts"],[])

    def test_held_or_modified_final_candidate_never_credited(self):
        old,new,oldhead,_,_,proof=first()
        for candidate in (calendar(TODAY),calendar(TODAY,{**new["festivals"][0],"endDate":"2027-06-06"}),
                          calendar(TODAY,{**new["festivals"][0],"status":"Annulé"}),
                          calendar(TODAY,{**new["festivals"][0],"source":"https://other.example.org/"})):
            self.assertEqual(advance(oldhead,head(candidate,"b"),old,candidate,[proof])["receipts"],[])

    def test_ambiguous_proofs_are_not_credited(self):
        old,new,oldhead,newhead,_,proof=first()
        self.assertEqual(advance(oldhead,newhead,old,new,[proof,proof])["receipts"],[])

    def test_carry_forward_without_recredit_and_expire(self):
        _,new,_,newhead,result,proof=first()
        newhead[KEY]=result
        later=calendar(NEXT,*new["festivals"])
        nexthead=head(later,"c")
        later_result=advance(newhead,nexthead,new,later,[proof])
        self.assertEqual(later_result["receipts"],result["receipts"])
        self.assertEqual(later_result["headBlobSha"],"c"*40)
        nexthead[KEY]=later_result
        expired=calendar("2027-04-01",*later["festivals"])
        self.assertEqual(advance(nexthead,head(expired,"d"),later,expired,[])["receipts"],[])

    def test_reappearance_is_not_a_second_credit(self):
        _,new,_,newhead,result,proof=first()
        newhead[KEY]=result
        removed=calendar(NEXT)
        removed_head=head(removed,"c")
        removed_head[KEY]=advance(newhead,removed_head,new,removed,[])
        later=calendar("2027-01-02",*new["festivals"])
        journal=advance(removed_head,head(later,"d"),removed,later,[proof])
        self.assertEqual(journal["receipts"],result["receipts"])

    def test_corrupted_journal_or_wrong_head_is_held(self):
        _,new,_,newhead,result,_=first()
        later=calendar(NEXT,*new["festivals"])
        for corrupt in ("head","receipt","duplicate"):
            invalid=copy.deepcopy(result)
            if corrupt=="head":invalid["headBlobSha"]="f"*40
            elif corrupt=="receipt":invalid["receipts"][0]["publishedAt"]="2027-01-02"
            else:invalid["receipts"].append(invalid["receipts"][0])
            with self.assertRaises(ValueError):
                advance({**newhead,KEY:invalid},head(later,"c"),new,later,[])

    def test_unchanged_blob_and_wrong_calendar_metadata_rejected(self):
        old,new,oldhead,newhead,_,proof=first()
        with self.assertRaises(ValueError):
            advance(oldhead,{**newhead,"currentBlobSha":"a"*40},old,new,[proof])
        with self.assertRaises(ValueError):
            advance(oldhead,{**newhead,"calendarCount":2},old,new,[proof])

    def test_stage_and_authorized_commit_boundary(self):
        stage=(ROOT/"scripts/grossesondes_stage.py").read_text()
        sync=(ROOT/"scripts/grossesondes_cloud_sync.py").read_text()
        workflow=(ROOT/".github/workflows/grossesondes-cloud-sync.yml").read_text()
        self.assertLess(stage.index("proposed = validate_institutional_independent("),
                        stage.index("proof = accepted_proof(e, proposed)"))
        self.assertLess(sync.index('institutional_proofs = report.pop("institutional_accepted_proofs", [])'),
                        sync.index('Path("/tmp/grossesondes_cloud/report.json").write_text'))
        self.assertLess(sync.index('if args.mode=="publish" and report["changed"]:'),
                        sync.index('record_published_head(out,head,previous_calendar='))
        self.assertIn("git add -- docs/grossesondes/festivals.json reviews/grossesondes-published-head.json",workflow)
        self.assertIn("git push origin HEAD:main",workflow)


if __name__=="__main__":
    unittest.main()
