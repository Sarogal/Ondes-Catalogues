"""Offline decision and workflow-boundary tests for the dormant scheduler."""
import copy
from pathlib import Path
import unittest
import yaml
from radio_daily_git_lab_transport import ZERO
from radio_production_scheduler import decision,COLLECT,PUBLISH,INITIAL
from radio_production_scheduler_cli import inventory

DAY="2026-11-29"
SHA="a"*40
PARENT="b"*40
RESOURCE="c"*40
FINAL="d"*40
BRANCH="feature/radio-production-controller-20261129"

def run(i,*,status="completed",success=False,sha=SHA,day=DAY):
    return dict(id=i,status=status,qualified_success=success,head_sha=sha,
                created_at=day+"T07:00:00Z")

class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.doc=dict(accepted=dict(commit=PARENT),pending=None)
        self.runs={COLLECT:[],PUBLISH:[],INITIAL:[]}

    def choose(self,head=PARENT):
        return decision(self.doc,head,self.runs,day=DAY,reviewed_sha=SHA)

    def test_new_day(self):
        self.assertEqual(self.choose(),dict(action="dispatch",workflow=COLLECT,reason="daily_collection_missing"))
    def test_collect_then_publish(self):
        self.runs[COLLECT]=[run(1,success=True)]
        self.assertEqual(self.choose()["workflow"],PUBLISH)
        self.runs[PUBLISH]=[run(2,success=True)]
        self.assertEqual(self.choose()["reason"],"daily_cycle_complete")
    def test_previous_publisher_does_not_complete_new_collection(self):
        self.runs[COLLECT]=[run(3,success=True)]
        self.runs[PUBLISH]=[run(2,success=True)]
        self.assertEqual(self.choose()["workflow"],PUBLISH)
    def test_skipped_does_not_count(self):
        self.runs[COLLECT]=[run(1)]
        self.assertEqual(self.choose()["workflow"],COLLECT)
        self.runs[COLLECT]=[run(1,success=True)]
        self.runs[PUBLISH]=[run(2)]
        self.assertEqual(self.choose()["workflow"],PUBLISH)
    def test_pending_first(self):
        self.doc["pending"]=dict(parent=PARENT,resource_commit=RESOURCE,release=dict(commit=FINAL))
        self.runs[COLLECT]=[run(1,success=True)]
        self.runs[PUBLISH]=[run(2,success=True)]
        for head in (PARENT,RESOURCE,FINAL):
            self.assertEqual(self.choose(head),dict(action="dispatch",workflow=PUBLISH,reason="recover_pending_successor"))
        with self.assertRaisesRegex(ValueError,"unrecognized"):
            self.choose("e"*40)
    def test_pending_no_initial_dispatch(self):
        self.doc=dict(accepted=None,pending=dict(parent=ZERO))
        self.assertEqual(self.choose(ZERO)["reason"],"initial_recovery_requires_owner")
        self.doc["pending"]=None
        self.assertEqual(self.choose(ZERO)["reason"],"initial_cutover_not_accepted")
        with self.assertRaisesRegex(ValueError,"without accepted"):
            self.choose(PARENT)
    def test_active_prior_day_blocks(self):
        self.runs[INITIAL]=[run(1,status="waiting",day="2026-11-28")]
        self.assertEqual(self.choose()["reason"],"workflow_active")
    def test_retry_limit_and_next_day(self):
        self.runs[COLLECT]=[run(1),run(2),run(3)]
        self.assertEqual(self.choose()["reason"],"daily_attempt_limit")
        tomorrow=decision(self.doc,PARENT,self.runs,day="2026-11-30",reviewed_sha=SHA)
        self.assertEqual(tomorrow["workflow"],COLLECT)
    def test_unreviewed_and_mismatch(self):
        self.runs[COLLECT]=[run(1,sha="e"*40)]
        with self.assertRaisesRegex(ValueError,"unreviewed"):
            self.choose()
        self.runs[COLLECT]=[]
        with self.assertRaisesRegex(ValueError,"head mismatch"):
            self.choose(FINAL)
    def test_complete_inventory_required(self):
        del self.runs[INITIAL]
        with self.assertRaisesRegex(ValueError,"complete"):
            self.choose()
    def test_job_inventory_distinguishes_skipped_and_no_change(self):
        jobs={
            1:{"collect":"skipped","checkpoint":"skipped","checkpoint-readback":"skipped"},2:{"collect":"success","checkpoint":"success","checkpoint-readback":"success"},
            3:dict(prepare="success",requalify="skipped",sign="skipped",transport="skipped",readback="skipped",finalize="skipped"),
            4:dict(prepare="skipped",requalify="skipped",sign="skipped",transport="skipped",readback="skipped",finalize="skipped"),
            5:dict(prepare="success",requalify="skipped",sign="skipped",transport="success",readback="success",finalize="success")}
        def api(path):
            if "/jobs?" in path:
                i=int(path.split("/")[2])
                values=[dict(name=n,conclusion=c) for n,c in jobs[i].items()]
                return dict(total_count=len(values),jobs=values)
            workflow=path.split("/")[2]
            ids={COLLECT:[1,2],PUBLISH:[3,4,5],INITIAL:[]}[workflow]
            rows=[dict(run(i),head_repository=dict(id=1438875064),head_branch=BRANCH,
                      event="workflow_dispatch",path=".github/workflows/"+workflow,conclusion="success") for i in ids]
            return dict(total_count=len(rows),workflow_runs=rows)
        result=inventory(api,BRANCH,DAY)
        self.assertEqual([r["qualified_success"] for r in result[COLLECT]],[False,True])
        self.assertEqual([r["qualified_success"] for r in result[PUBLISH]],[True,False,True])
    def test_workflow_boundaries(self):
        wf=yaml.load(Path(".github/workflows/radio-production-scheduler.yml").read_text(),Loader=yaml.BaseLoader)
        self.assertEqual(set(wf["on"]),{"schedule","workflow_dispatch"})
        self.assertEqual(wf["permissions"],{"contents":"read","actions":"write"})
        self.assertIn("refs/heads/main",wf["jobs"]["dispatch"]["if"])
        self.assertIn("RADIO_PROD_SCHEDULER_ENABLED == 'true'",wf["jobs"]["dispatch"]["if"])
        self.assertNotIn("secrets.",str(wf))

if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(SchedulerTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    print("RADIO_PRODUCTION_SCHEDULER_QUALIFIED",result.testsRun,"tests; no dispatch or remote writes")
