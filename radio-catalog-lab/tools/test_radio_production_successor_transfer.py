import unittest
from radio_daily_git_lab_transport import LocalGitLabTransport
from radio_production_successor_stage import stage_successor,successor_files
from radio_production_successor_transfer import transfer_successor
from radio_production_github_readback import REF
from radio_daily_github_transfer_contract import DESTINATION
from test_radio_production_successor_stage import ProductionSuccessorTests

class ProductionSuccessorTransferTests(unittest.TestCase):
    def setUp(self):
        ProductionSuccessorTests.setUp(self)
        self.accepted,self.p,self.b,self.anchors=ProductionSuccessorTests.materials(self)
        self.source=LocalGitLabTransport(self.repo)
        self.old=self.source._stage(self.accepted,"0"*40)
        self.resources,self.final=successor_files(self.accepted,self.p,self.b,self.objects,**self.anchors)
        self.root,self.new=stage_successor(self.source,self.old,self.accepted,self.p,self.b,self.objects,**self.anchors)
        self.files={self.old:self.accepted,self.root:self.resources,self.new:self.final}
        self.current=self.old
        self.pushes=[]
    def read_head(self,dest,ref):
        self.assertEqual((dest,ref),(DESTINATION,REF))
        return self.current
    def read_tree(self,dest,commit):
        self.assertEqual(dest,DESTINATION)
        return self.files[commit]
    def execute(self,args):
        self.assertIn("--force-with-lease="+REF+":"+self.current,args)
        self.assertEqual(args[-2],DESTINATION)
        self.current=args[-1].split(":")[0]
        self.pushes.append(self.current)
    def transfer(self,**kw):
        return transfer_successor(self.source,self.accepted,self.p,self.b,self.objects,
            accepted_commit=self.old,resource_commit=self.root,final_commit=self.new,
            read_head=self.read_head,read_tree=self.read_tree,execute=kw.pop("execute",self.execute),
            **self.anchors,**kw)
    def test_deterministic_retry(self):
        self.assertEqual(stage_successor(self.source,self.old,self.accepted,self.p,self.b,self.objects,**self.anchors),(self.root,self.new))
    def test_both_leases_and_old_pointer(self):
        def checkpoint(phase):
            if phase=="after_resources":
                self.assertEqual(self.files[self.current]["pointer.json"],self.pointer)
        r=self.transfer(checkpoint=checkpoint)
        self.assertEqual(self.pushes,[self.root,self.new])
        self.assertTrue(r["adapter_readback_verified"])
        self.assertFalse(r["publication_allowed"])
    def test_resume_after_resources(self):
        def stop(phase):
            if phase=="after_resources":
                raise RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):
            self.transfer(checkpoint=stop)
        self.assertEqual(self.current,self.root)
        self.assertTrue(self.transfer()["resumed"])
        self.assertEqual(self.pushes,[self.root,self.new])
    def test_final_retry_no_push(self):
        self.current=self.new
        self.assertTrue(self.transfer()["resumed"])
        self.assertEqual(self.pushes,[])
    def test_lost_acknowledgement(self):
        def lost(args):
            self.execute(args)
            raise RuntimeError("lost")
        self.transfer(execute=lost)
        self.assertEqual(self.current,self.new)
    def test_wrong_remote_resources_hold_pointer(self):
        self.current=self.root
        self.files[self.root]={}
        with self.assertRaisesRegex(ValueError,"readback"):
            self.transfer()
        self.assertEqual(self.pushes,[])
    def test_concurrent_ref_not_overwritten(self):
        self.current="f"*40
        with self.assertRaisesRegex(ValueError,"concurrency"):
            self.transfer()
        self.assertEqual(self.pushes,[])
    def test_unaccepted_old_snapshot_not_overwritten(self):
        self.files[self.old]={}
        with self.assertRaisesRegex(ValueError,"readback"):
            self.transfer()
        self.assertEqual(self.pushes,[])
