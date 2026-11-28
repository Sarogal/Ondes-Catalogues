import unittest
from radio_production_collection_source import *

class ProductionCollectionSourceTests(unittest.TestCase):
    def run_row(self,rid=BOOTSTRAP_RUN,sha=BOOTSTRAP_SHA,**kw):
        return dict(dict(id=rid,head_sha=sha,workflow_id=WORKFLOW_ID,path=PATH,
            head_branch=BRANCH,head_repository={"id":REPO_ID},status="completed",conclusion="success"),**kw)
    def choose(self,rows):
        return select_run(rows,current_run=BOOTSTRAP_RUN+100,current_sha="a"*40)
    def test_latest_success(self):
        self.assertEqual(self.choose([self.run_row(),self.run_row(BOOTSTRAP_RUN+1,"a"*40)])["id"],BOOTSTRAP_RUN+1)
    def test_failed_and_current_ignored(self):
        self.assertEqual(self.choose([self.run_row(),self.run_row(BOOTSTRAP_RUN+1,conclusion="failure"),self.run_row(BOOTSTRAP_RUN+100,"a"*40)])["id"],BOOTSTRAP_RUN)
    def test_unreviewed_latest_refused(self):
        with self.assertRaisesRegex(ValueError,"unreviewed"):
            self.choose([self.run_row(),self.run_row(BOOTSTRAP_RUN+1,"b"*40)])
    def test_foreign_run_refused(self):
        with self.assertRaisesRegex(ValueError,"no successful"):
            self.choose([self.run_row(head_repository={"id":1})])
    def artifact(self,**kw):
        return dict(dict(id=BOOTSTRAP_ARTIFACT,name=NAME,digest=BOOTSTRAP_DIGEST,
            workflow_run={"id":BOOTSTRAP_RUN},expired=False,size_in_bytes=645718),**kw)
    def test_exact_bootstrap(self):
        self.assertEqual(select_artifact(self.run_row(),[self.artifact()])["id"],BOOTSTRAP_ARTIFACT)
    def test_expired_refused(self):
        with self.assertRaisesRegex(ValueError,"expired"):
            select_artifact(self.run_row(),[self.artifact(expired=True)])
    def test_changed_bootstrap_refused(self):
        with self.assertRaisesRegex(ValueError,"changed"):
            select_artifact(self.run_row(),[self.artifact(digest="sha256:"+"a"*64)])
    def test_duplicate_artifact_refused(self):
        with self.assertRaisesRegex(ValueError,"one exact"):
            select_artifact(self.run_row(),[self.artifact(),self.artifact()])
