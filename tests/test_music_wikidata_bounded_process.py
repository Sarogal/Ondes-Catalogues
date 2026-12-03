"""Offline hard deadline and receipt binding tests."""
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_wikidata_bounded_process as bounded


class BoundedMusicProcessTests(unittest.TestCase):
    def test_lane_budgets_leave_completion_margin(self):
        self.assertEqual(bounded.budget("discovery", remaining=3600), 75)
        self.assertEqual(bounded.budget("name_research", remaining=3600), 180)
        self.assertEqual(bounded.budget("batch_qualification", remaining=150), 30)
        for lane, remaining in (("unknown", 3600), ("discovery", 120),
                                ("discovery", True)):
            with self.assertRaises(ValueError):
                bounded.budget(lane, remaining=remaining)

    def test_success_and_failure_output_stays_private(self):
        with tempfile.TemporaryFile() as output:
            bounded.run([sys.executable, "-c", "print('private fixture')"],
                        cwd=None, output=output, timeout=5)
            output.seek(0)
            self.assertEqual(output.read(), b"private fixture\n")
            with self.assertRaises(ValueError):
                bounded.run([sys.executable, "-c", "raise SystemExit(2)"],
                            cwd=None, output=output, timeout=5)

    def test_timeout_kills_process_group(self):
        with tempfile.TemporaryFile() as output:
            with patch.object(bounded.os, "killpg", wraps=bounded.os.killpg) as kill:
                with self.assertRaises(subprocess.TimeoutExpired):
                    bounded.run([sys.executable, "-c", "import time; time.sleep(60)"],
                                cwd=None, output=output, timeout=1)
                kill.assert_called_once()
                self.assertEqual(kill.call_args.args[1], bounded.signal.SIGKILL)

    def test_timeout_does_not_read_result_or_complete_receipt(self):
        class Receipt:
            _ticket = {"lane": "discovery", "reservedAt": 1000}
            completed = False
            def execute(self, callback, *, clock):
                result = callback()
                self.completed = True
                return result
        receipt = Receipt()
        with patch.object(bounded, "run", side_effect=subprocess.TimeoutExpired("fixture", 75)):
            with self.assertRaises(subprocess.TimeoutExpired):
                bounded.operation(receipt, "discovery", ["trusted"], cwd=None,
                                  output=None, clock=lambda: 1001,
                                  read_result=lambda: self.fail("unexpected result read"))
        self.assertFalse(receipt.completed)

    def test_wrong_lane_never_invokes_receipt(self):
        class Receipt:
            _ticket = {"lane": "discovery", "reservedAt": 1000}
            def execute(self, *args, **kwargs):
                raise AssertionError("wrong lane")
        with self.assertRaises(ValueError):
            bounded.operation(Receipt(), "name_research", ["trusted"],
                              cwd=None, output=None, clock=lambda: 1001,
                              read_result=lambda: None)

    def test_success_binds_result_to_receipt(self):
        class Receipt:
            _ticket = {"lane": "name_research", "reservedAt": 1000}
            def execute(self, callback, *, clock):
                return callback()
        with patch.object(bounded, "run") as run:
            result = bounded.operation(Receipt(), "name_research", ["trusted"],
                                       cwd=None, output=None, clock=lambda: 1001,
                                       read_result=lambda: ("validated", 7200))
        self.assertEqual(result, ("validated", 7200))
        self.assertEqual(run.call_args.kwargs["timeout"], 180)
