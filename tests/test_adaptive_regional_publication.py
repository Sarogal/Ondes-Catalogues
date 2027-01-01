"""Reconcile private lineage only with pinned, actually deployed public receipts."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import adaptive_regional_publication as observation
import adaptive_regional_lineage as lineage
from grossesondes_institutional_receipts import KEY, advance, accepted_proof
from test_adaptive_regional_lineage import fixture, public, catalog, SEEDS, DAY, NEXT, INDEX


def encode(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode()


def head_for(doc,data):
    return {"schema":"grossesondes.published-head.v1","genesisBlobSha":observation.GENESIS_BLOB_SHA,
            "currentBlobSha":observation.git_blob(data),"calendarCount":len(doc["festivals"]),
            "generatedAt":doc["generatedAt"]}


def inputs():
    state,queue,private_patch,p=fixture()
    old=catalog(DAY)
    private=lineage.build(None,state,queue,private_patch,old,SEEDS,DAY)
    row=public(p)
    new=catalog(NEXT,row)
    data=encode(new)
    oldhead=head_for(old,encode(old))
    head=head_for(new,data)
    head[KEY]=advance(oldhead,head,old,new,[accepted_proof(p,row)])
    assert len(head[KEY]["receipts"])==1
    return private,new,data,head


def build(previous=None, today=NEXT):
    private,new,data,head=inputs()
    return observation.build(previous,private,new,new,data,head,SEEDS,today)


class RegionalPublishedObservationTests(unittest.TestCase):
    def test_exact_published_receipt_and_private_proof_with_no_score(self):
        result=build()
        self.assertEqual(len(result["rows"]),1)
        self.assertEqual(result["latest"]["current"]["exactPublishedMatches"],1)
        self.assertEqual(result["latest"]["current"]["declaredMapVisible"],0)
        self.assertEqual(result["latest"]["exactPublishedMatchesBySource"],{"festival:na-limoges-rock":1})
        self.assertTrue(result["latest"]["pagesAndGitAndPinnedHeadMatched"])
        self.assertFalse(result["latest"]["causalityProven"])
        self.assertFalse(result["latest"]["selectionApplied"])
        self.assertIsNone(result["latest"]["sourceRewards"])
        self.assertNotIn(INDEX,json.dumps(result))
        self.assertEqual(result,build(result))

    def test_git_pages_or_checkout_mismatch_held(self):
        private,new,data,head=inputs()
        changed=deepcopy(new);changed["festivals"][0]["city"]="unbound"
        for pages,git,raw,record in [
            (changed,new,data,head),(new,changed,data,head),
            (new,new,encode(changed),head),(new,new,data,{**head,"currentBlobSha":"f"*40}),
            (new,new,data,{**head,"genesisBlobSha":"f"*40}),
            (new,new,data+b"\n",head),
        ]:
            with self.assertRaises(ValueError):
                observation.build(None,private,pages,git,raw,record,SEEDS,NEXT)

    def test_missing_receipt_journal_does_not_infer_publication(self):
        private,new,data,head=inputs()
        del head[KEY]
        self.assertIsNone(observation.build(None,private,new,new,data,head,SEEDS,NEXT))

    def test_tampered_or_stale_journal_held(self):
        private,new,data,head=inputs()
        for change in ("anchor","hash","duplicate"):
            invalid=deepcopy(head)
            if change=="anchor":invalid[KEY]["headBlobSha"]="f"*40
            elif change=="hash":invalid[KEY]["receipts"][0]["pageDigest"]="f"*64
            else:invalid[KEY]["receipts"].append(invalid[KEY]["receipts"][0])
            with self.assertRaises(ValueError):
                observation.build(None,private,new,new,data,invalid,SEEDS,NEXT)

    def test_no_private_match_no_credit(self):
        private,new,data,head=inputs()
        private["rows"]=[]
        result=observation.build(None,private,new,new,data,head,SEEDS,NEXT)
        self.assertEqual(result["latest"]["current"]["privateProofMissing"],1)
        self.assertEqual(result["rows"],[])

    def test_mismatched_page_source_or_preexisting_baseline_no_credit(self):
        private,new,data,head=inputs()
        for mutate in [
            lambda row:row.update(pageDigest="f"*64),
            lambda row:row.update(baseline="exact_match"),
            lambda row:row.update(source="festival:unknown-root"),
        ]:
            changed=deepcopy(private);mutate(changed["rows"][0])
            result=observation.build(None,changed,new,new,data,head,SEEDS,NEXT)
            self.assertEqual(result["latest"]["current"]["provenanceMismatchOrUncertainOrder"],1)
            self.assertEqual(result["rows"],[])

    def test_ambiguous_lineages_no_credit(self):
        private,new,data,head=inputs()
        private["rows"].append({**private["rows"][0],"pageDigest":"f"*64})
        result=observation.build(None,private,new,new,data,head,SEEDS,NEXT)
        self.assertEqual(result["latest"]["current"]["ambiguous"],1)
        self.assertEqual(result["rows"],[])

    def test_currently_changed_or_removed_edition_not_counted(self):
        initial=build()
        private,new,data,head=inputs()
        later_day="2027-01-02"
        for new_rows in ([],[{**new["festivals"][0],"status":"Annulé"}]):
            later=catalog(later_day,*new_rows)
            later_data=encode(later)
            later_head=head_for(later,later_data)
            later_head[KEY]=advance(head,later_head,new,later,[])
            result=observation.build(initial,private,later,later,later_data,later_head,SEEDS,later_day)
            self.assertEqual(result["latest"]["current"]["publicRowChangedOrMissing"],1)
            self.assertEqual(result["rows"],initial["rows"])
            self.assertEqual(result["latest"]["exactPublishedMatchesBySource"],{})

    def test_duplicate_private_or_retained_history_held(self):
        private,new,data,head=inputs()
        invalid=deepcopy(private);invalid["rows"].append(invalid["rows"][0])
        with self.assertRaises(ValueError):
            observation.build(None,invalid,new,new,data,head,SEEDS,NEXT)
        previous=build();previous["rows"].append(previous["rows"][0])
        with self.assertRaises(ValueError):
            observation.build(previous,private,new,new,data,head,SEEDS,NEXT)

    def test_private_atomic_storage_and_stale_checkout_keeps_previous(self):
        private,new,data,head=inputs()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);checkout=root/"app";folder=root/"private";folder.mkdir()
            (checkout/"docs/grossesondes").mkdir(parents=True)
            (checkout/"reviews").mkdir()
            (checkout/"docs/grossesondes/festivals.json").write_bytes(data)
            (checkout/"reviews/grossesondes-published-head.json").write_text(json.dumps(head))
            (folder/lineage.FILE).write_text(json.dumps(private))
            before=(folder/lineage.FILE).read_bytes()
            with patch.object(observation,"load_indexes",return_value=SEEDS):
                self.assertTrue(observation.save(folder,new,new,NEXT,checkout=checkout))
                target=folder/observation.FILE; saved=target.read_bytes()
                changed=deepcopy(new);changed["festivals"][0]["name"]="other"
                with self.assertRaises(ValueError):
                    observation.save(folder,new,changed,NEXT,checkout=checkout)
                self.assertEqual(target.read_bytes(),saved)
                self.assertEqual((folder/lineage.FILE).read_bytes(),before)

    def test_observer_after_real_reference_verification_and_private_stage(self):
        official=(ROOT/"festival-automation/official_watch.py").read_text()
        workflow=(ROOT/".github/workflows/grossesondes-festivals-private-intake-on-public-runners.yml").read_text()
        self.assertLess(official.index("reference = verify_references(pages, git, origin)"),
                        official.index("save_publication_observation(folder, pages, git, today)"))
        self.assertIn("if download_json is get_json and download_origin is load_verified_origin:",official)
        self.assertIn("git add -- automation-intake/grossesondes/adaptive-regional-publication.json",workflow)
        self.assertNotIn("git add -- automation-intake/grossesondes/adaptive-regional-publication.json.lock",workflow)


if __name__=="__main__":
    unittest.main()
