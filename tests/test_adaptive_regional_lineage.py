"""Offline regression: exact private lineage is not a publication reward."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"festival-automation"))
import adaptive_regional_lineage as lineage
from grossesondes_institutional_edition import private_proposal, PUBLISHED_CONFIDENCE, PUBLISHED_STATUS

INDEX="https://sortir.limoges.fr/agenda?keys=rock"
DETAIL="https://sortir.limoges.fr/agenda/festival-des-rivages-2027"
TITLE="Festival des Rivages 2027"
REGION="Nouvelle-Aquitaine"
SEEDS=[{"id":"na-limoges-rock","region":REGION,"url":INDEX}]
SOURCE={"url":DETAIL,"index_url":INDEX,"index_page":INDEX,"title":TITLE,"year":2027,"dossier_id":"fixture-2027"}
DAY="2026-12-31"
NEXT="2027-01-01"
DATES=("2027-07-02","2027-07-03")


def fixture(today=DAY, include=True):
    proposal=private_proposal(SOURCE,DATES,today)
    assert proposal is not None
    state={"schema":"grossesondes.source-watch.v1",
           "regional_festival_candidates_review_only":{DETAIL:{
               "candidate_url":DETAIL,"source_index":INDEX,"source_page":INDEX,"region":REGION,
               "title":TITLE,"status":"UNVERIFIED_THEME_LINK","publication_authorized":False,
               "firstSeen":"2026-12-29","lastSeen":today}},
           lineage.STATE_KEY:{DETAIL:{"digest":lineage.proof_digest(SOURCE,proposal),
                 "firstSeen":today,"lastSeen":today,"lastChecked":today}}}
    queue={"schema":"grossesondes.national-festival-discovery-private.v1","as_of":today,
           "publication_authorized":False,"safe_to_publish":False,"review_only":True,
           "dossiers":[{"id":"fixture-2027","publication_authorized":False,"safe_to_publish":False,
                  "edition_year_hint":2027,"normalized_name":"festival des rivages","region_hint":REGION,
                  "sources":[{"kind":"REGIONAL_INDEX_UNVERIFIED","publication_authorized":False,
                   "url":DETAIL,"discovered_via":INDEX,"firstSeen":"2026-12-29","lastSeen":today}]}]}
    patch={"schema":"grossesondes.patch.v1","generated_at":today,"safe_to_publish":False,
           "additions":[proposal] if include else []}
    return state,queue,patch,proposal


def public(proposal):
    return {**proposal,"sourceConfidence":PUBLISHED_CONFIDENCE,"verificationStatus":PUBLISHED_STATUS}


def catalog(snapshot_day,*rows):
    return {"schema":1,"generatedAt":snapshot_day,"festivals":list(rows)}


def build(previous=None,today=DAY,include=True,cat=None):
    state,queue,patch,_=fixture(today,include)
    return lineage.build(previous,state,queue,patch,cat or catalog(today),SEEDS,today)


class RegionalLineageTests(unittest.TestCase):
    def test_exact_private_preflight_replay(self):
        result=build()
        self.assertEqual(len(result["rows"]),1)
        self.assertEqual(result["rows"][0]["baseline"],"absent")
        self.assertEqual(result,build(result))
        self.assertNotIn(DETAIL,json.dumps(result))
        self.assertIsNone(result["latest"]["publicationsAttributed"])
        self.assertFalse(result["latest"]["publicationAllowed"])
        self.assertFalse(result["latest"]["snapshotSignatureChecked"])

    def test_later_public_snapshot_even_after_private_proposal_removed(self):
        before=build()
        p=fixture()[3]
        after=build(before,NEXT,False,catalog(NEXT,public(p)))
        self.assertEqual(after["rows"][0]["firstLaterMatch"],NEXT)
        self.assertEqual(after["latest"]["sources"]["festival:na-limoges-rock"]["laterSnapshotMatches"],1)
        self.assertIsNone(after["latest"]["sourceRewards"])
        self.assertEqual(after,build(after,NEXT,False,catalog(NEXT,public(p))))

    def test_same_day_is_not_a_later_snapshot(self):
        before=build()
        result=build(before,DAY,False,catalog(DAY,public(fixture()[3])))
        self.assertIsNone(result["rows"][0]["firstLaterMatch"])

    def test_preexisting_public_is_not_a_new_transition(self):
        p=public(fixture()[3])
        before=build(cat=catalog(DAY,p))
        self.assertEqual(before["rows"][0]["baseline"],"exact_match")
        after=build(before,NEXT,False,catalog(NEXT,p))
        self.assertIsNone(after["rows"][0]["firstLaterMatch"])

    def test_wrong_url_dates_or_markers_and_duplicates_not_matches(self):
        before=build()
        p=public(fixture()[3])
        for rows in ([{**p,"source":"https://example.org/"}],
                     [{**p,"startDate":"2027-07-01"}],
                     [{**p,"sourceConfidence":"unverified"}],
                     [{**p,"lastVerified":"2027-01-02"}],
                     [p,p]):
            result=build(before,NEXT,False,catalog(NEXT,*rows))
            self.assertIsNone(result["rows"][0]["firstLaterMatch"])
            self.assertEqual(result["latest"]["sources"]["festival:na-limoges-rock"]["conflicting"],1)

    def test_stale_digest_wrong_origin_and_duplicate_private_proposals(self):
        for mutate in [
            lambda s,q,p: s[lineage.STATE_KEY][DETAIL].update(digest="0"*64),
            lambda s,q,p: s[lineage.STATE_KEY][DETAIL].update(lastChecked="2026-12-30"),
            lambda s,q,p: q["dossiers"][0]["sources"][0].update(discovered_via="https://example.org/"),
            lambda s,q,p: p["additions"].append(deepcopy(p["additions"][0])),
            lambda s,q,p: q["dossiers"].append(deepcopy(q["dossiers"][0])),
            lambda s,q,p: p["additions"][0].update(showOnMap=True),
        ]:
            s,q,p,_=fixture();mutate(s,q,p)
            self.assertIsNone(lineage.build(None,s,q,p,catalog(DAY),SEEDS,DAY))

    def test_two_roots_for_same_edition_never_receive_exclusive_credit(self):
        other = "https://sortir.limoges.fr/agenda?keys=festival"
        seeds = SEEDS + [{"id":"na-limoges-festival","region":REGION,"url":other}]
        before=build()
        s,q,p,_=fixture(NEXT)
        src={**SOURCE,"index_url":other,"index_page":other}
        proposed=private_proposal(src,DATES,NEXT)
        s["regional_festival_candidates_review_only"][DETAIL].update(source_index=other,source_page=other)
        s[lineage.STATE_KEY][DETAIL]["digest"]=lineage.proof_digest(src,proposed)
        q["dossiers"][0]["sources"][0]["discovered_via"]=other
        p["additions"]=[proposed]
        result=lineage.build(before,s,q,p,catalog(NEXT,public(proposed)),seeds,NEXT)
        self.assertEqual(len(result["rows"]),2)
        self.assertTrue(all(r["firstLaterMatch"] is None for r in result["rows"]))
        self.assertEqual(sum(v["ambiguousLineages"] for v in result["latest"]["sources"].values()),2)

    def test_reversed_snapshot_and_unsafe_previous_rejected(self):
        before=build()
        with self.assertRaises(ValueError):
            build(before,NEXT,False,catalog("2026-12-30"))
        invalid=deepcopy(before);invalid["rows"][0]["firstLaterMatch"]="2027-01-03"
        with self.assertRaises(ValueError):
            build(invalid,NEXT,False,catalog(NEXT))

    def test_private_atomic_storage_rejects_bad_patch_without_overwrite(self):
        s,q,p,_=fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,obj in [("source-watch-state.json",s),("national-festival-discovery-review.json",q),
                             ("patch-"+DAY+".json",p)]:
                (root/name).write_text(json.dumps(obj))
            self.assertTrue(lineage.run(root,catalog(DAY),SEEDS,DAY))
            output=root/lineage.FILE; saved=output.read_bytes()
            p["safe_to_publish"]=True
            (root/("patch-"+DAY+".json")).write_text(json.dumps(p))
            with self.assertRaises(ValueError):
                lineage.run(root,catalog(DAY),SEEDS,DAY)
            self.assertEqual(output.read_bytes(),saved)

    def test_workflow_observation_only(self):
        content=(ROOT/".github/workflows/grossesondes-festivals-private-intake-on-public-runners.yml").read_text()
        self.assertLess(content.index("run_private generic_publisher_funnel"),content.index('if ! python "$ENGINE/adaptive_regional_lineage.py"'))
        self.assertIn("git add -- automation-intake/grossesondes/adaptive-regional-lineage.json",content)
        self.assertNotIn("git add -- automation-intake/grossesondes/adaptive-regional-lineage.json.lock",content)


if __name__=="__main__":
    unittest.main()
