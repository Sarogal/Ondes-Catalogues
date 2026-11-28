import unittest
from unittest.mock import Mock, patch
from radio_production_github_transfer import transfer_initial
from radio_production_github_readback import REF
from radio_daily_github_transfer_contract import DESTINATION
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO

ROOT="1"*40
FINAL="2"*40
OTHER="3"*40
ASSETS={"releases/"+"a"*64+".json":b"body"}
VISIBLE=dict(ASSETS,**{"pointer.json":b"pointer","history/10.json":b"pointer"})


class ProductionTransportTests(unittest.TestCase):
    def setUp(self):
        self.source=Mock(spec=LocalGitLabTransport)
        self.source._git.side_effect=lambda *a: ((ROOT if a[-1]==ROOT else FINAL+" "+ROOT)+"\n").encode()
        self.current=ZERO
        self.pushes=[]
        self.files={ROOT:ASSETS,FINAL:VISIBLE}
        self.mock=patch("radio_production_github_transfer.public_files",
                        return_value=(ASSETS,VISIBLE,{"sequence":10,"publication_allowed":False}))
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def read_head(self,dest,ref):
        self.assertEqual((dest,ref),(DESTINATION,REF))
        return self.current

    def read_tree(self,dest,commit):
        self.assertEqual(dest,DESTINATION)
        return self.files[commit]

    def execute(self,args):
        old=self.current
        self.assertIn("--force-with-lease="+REF+":"+("" if old==ZERO else old),args)
        new=args[-1].split(":")[0]
        self.pushes.append(new)
        self.current=new

    def run_transfer(self,**kwargs):
        return transfer_initial(self.source,b"pointer",b"body",None,anchor={},
             resource_commit=ROOT,final_commit=FINAL,read_head=self.read_head,
             read_tree=self.read_tree,execute=kwargs.pop("execute",self.execute),**kwargs)

    def test_resource_first_and_exact_leases(self):
        result=self.run_transfer()
        self.assertEqual(self.pushes,[ROOT,FINAL])
        self.assertTrue(result["adapter_readback_verified"])
        self.assertFalse(result["deployment_verified"])

    def test_resource_retry(self):
        self.current=ROOT
        self.assertTrue(self.run_transfer()["resumed"])
        self.assertEqual(self.pushes,[FINAL])

    def test_final_retry(self):
        self.current=FINAL
        self.assertTrue(self.run_transfer()["resumed"])
        self.assertEqual(self.pushes,[])

    def test_bad_resources_prevent_pointer(self):
        self.files[ROOT]={}
        with self.assertRaisesRegex(ValueError,"readback"):
            self.run_transfer()
        self.assertEqual(self.pushes,[ROOT])

    def test_concurrent_ref_refused(self):
        self.current=OTHER
        with self.assertRaisesRegex(ValueError,"concurrency"):
            self.run_transfer()
        self.assertEqual(self.pushes,[])

    def test_lost_acknowledgement(self):
        def lose(args):
            self.execute(args)
            raise RuntimeError("lost acknowledgement")
        self.run_transfer(execute=lose)
        self.assertEqual(self.current,FINAL)

    def test_interruption_after_resources(self):
        def stop(phase):
            if phase=="after_resources":
                raise RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):
            self.run_transfer(checkpoint=stop)
        self.assertEqual(self.current,ROOT)
        self.run_transfer()
        self.assertEqual(self.pushes,[ROOT,FINAL])

    def test_wrong_ancestry_refused(self):
        self.source._git.return_value=b""
        self.source._git.side_effect=None
        with self.assertRaisesRegex(ValueError,"root"):
            self.run_transfer()
        self.assertEqual(self.pushes,[])
