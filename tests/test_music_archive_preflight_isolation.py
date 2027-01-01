"""The production preflight must also pass in an isolated CI process."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class FestivalArchivePreflightIsolationTests(unittest.TestCase):
    def test_exact_scheduled_subset_without_import_order_dependency(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH", None)
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests",
             "-p", "test_music_festival_archive*.py", "-v"],
            cwd=root, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_shared_queue_no_extra_budget_and_no_admission", result.stderr)
        self.assertIn("test_missing_edition_prioritized_without_extra_request_or_admission",
                      result.stderr)


if __name__ == "__main__":
    unittest.main()
