import unittest
from unittest.mock import Mock,patch
from radio_production_github_executor import execute_initial,exact_args
from radio_daily_git_lab_transport import ZERO,LocalGitLabTransport
from radio_production_github_readback import REF

ROOT="1"*40
FINAL="2"*40

class ProductionExecutorTests(unittest.TestCase):
    def test_no_authorization_no_adapter(self):
        with patch("radio_production_github_executor.transfer_initial") as transfer:
            with self.assertRaisesRegex(ValueError,"authorization"):
                execute_initial(None,b"",b"",None,anchor={},resource_commit=ROOT,
                    final_commit=FINAL,read_head=Mock(),read_tree=Mock(),write_token="dummy")
            transfer.assert_not_called()

    def test_explicit_lease_only(self):
        args=exact_args(ZERO,ROOT)
        self.assertIn("--force-with-lease="+REF+":",args)
        self.assertEqual(args[-1],ROOT+":"+REF)
        self.assertIn("--force-with-lease="+REF+":"+ROOT,exact_args(ROOT,FINAL))
        with self.assertRaises(ValueError):
            exact_args(ROOT,ROOT)

    def test_reject_other_command_before_process(self):
        source=Mock(spec=LocalGitLabTransport)
        def call(*a,**kw):
            kw["execute"](("push","origin","main"))
        with patch("radio_production_github_executor.transfer_initial",side_effect=call), patch("radio_production_github_executor._run") as run:
            with self.assertRaisesRegex(ValueError,"unexpected"):
                execute_initial(source,b"",b"",None,anchor={},resource_commit=ROOT,
                    final_commit=FINAL,read_head=Mock(),read_tree=Mock(),write_token="dummy",authorized=True)
            run.assert_not_called()
