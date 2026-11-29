import unittest
from unittest.mock import Mock,patch
from radio_production_github_executor import execute_successor,exact_args
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO

OLD="1"*40
RESOURCES="2"*40
FINAL="3"*40

class ProductionSuccessorExecutorTests(unittest.TestCase):
    def execute(self,authorized=False):
        return execute_successor(Mock(spec=LocalGitLabTransport),{},b"",b"",None,
            accepted_commit=OLD,resource_commit=RESOURCES,final_commit=FINAL,
            read_head=Mock(),read_tree=Mock(),write_token="dummy",authorized=authorized,
            old_anchor={},new_anchor={},bootstrap_sequence=10,bootstrap_sha="a"*64)
    def test_no_authorization(self):
        with patch("radio_production_successor_transfer.transfer_successor") as transfer:
            with self.assertRaisesRegex(ValueError,"authorization"):
                self.execute()
            transfer.assert_not_called()
    def test_only_exact_reviewed_leases(self):
        with patch("radio_production_github_executor._executor",return_value=Mock()) as make, patch("radio_production_successor_transfer.transfer_successor") as transfer:
            self.execute(True)
            self.assertEqual(make.call_args.kwargs["leases"],((OLD,RESOURCES),(RESOURCES,FINAL)))
            self.assertEqual(transfer.call_args.kwargs["accepted_commit"],OLD)
    def test_initial_creation_forbidden(self):
        def attempt(*a,**kw):
            kw["execute"](exact_args(ZERO,RESOURCES))
        with patch("radio_production_successor_transfer.transfer_successor",side_effect=attempt),patch("radio_production_github_executor._run") as run:
            with self.assertRaisesRegex(ValueError,"unexpected"):
                self.execute(True)
            run.assert_not_called()
    def test_unreviewed_target_forbidden(self):
        def attempt(*a,**kw):
            kw["execute"](exact_args(OLD,"f"*40))
        with patch("radio_production_successor_transfer.transfer_successor",side_effect=attempt),patch("radio_production_github_executor._run") as run:
            with self.assertRaisesRegex(ValueError,"unexpected"):
                self.execute(True)
            run.assert_not_called()
