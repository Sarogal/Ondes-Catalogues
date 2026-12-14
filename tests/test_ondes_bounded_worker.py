"""Local process supervision tests: no network or private resources."""
import os
import sys
import unittest
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "automation" / "common"))
from ondes_bounded_worker import run_bounded, DeadlineExceeded, WorkerFailed


@unittest.skipUnless(os.name == "posix", "POSIX process isolation required")
class BoundedWorkerTests(unittest.TestCase):
    def run_code(self, code, seconds=5, cap=1000):
        return run_bounded([sys.executable, "-I", "-c", code],
                           deadline=monotonic() + seconds,
                           max_output_bytes=cap)

    def test_complete_success_and_exact_cap(self):
        self.assertEqual(self.run_code("import os; os.write(1, b'hello')", cap=5),
                         b"hello")

    def test_trickled_bytes_do_not_extend_total_deadline(self):
        code = ("import os,time\n"
                "for i in range(500):\n"
                " os.write(1,b'x');time.sleep(.02)\n")
        start = monotonic()
        with self.assertRaises(DeadlineExceeded):
            self.run_code(code, seconds=.4)
        self.assertLess(monotonic() - start, 3)

    def test_silent_blocked_worker_and_closed_stdout_are_bounded(self):
        for code in ("import time;time.sleep(10)",
                     "import os,time;os.close(1);time.sleep(10)"):
            with self.subTest(code=code):
                with self.assertRaises(DeadlineExceeded):
                    self.run_code(code, seconds=.3)

    def test_oversize_and_nonzero_never_return_partial_result(self):
        for code in ("import os;os.write(1,b'123456')",
                     "import os,sys;os.write(1,b'123');sys.exit(1)"):
            with self.subTest(code=code):
                with self.assertRaises(WorkerFailed):
                    self.run_code(code, cap=5)

    def test_expired_deadline_does_not_spawn(self):
        from unittest.mock import patch
        with patch("ondes_bounded_worker.subprocess.Popen") as popen:
            with self.assertRaises(DeadlineExceeded):
                run_bounded([sys.executable, "-c", "pass"],
                            deadline=monotonic() - 1)
            popen.assert_not_called()

    def test_invalid_budget_or_command_does_not_spawn(self):
        from unittest.mock import patch
        with patch("ondes_bounded_worker.subprocess.Popen") as popen:
            for argv, duration, cap in (
                (["python"], 1, 100), ([sys.executable], 121, 100),
                ([sys.executable], 1, True), ([sys.executable], 1, 0)):
                with self.assertRaises(ValueError):
                    run_bounded(argv, deadline=monotonic() + duration,
                                max_output_bytes=cap)
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
