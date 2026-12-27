"""Contract checks for the protected private archive rollout."""
import subprocess
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/ptitesondes-private-intake-on-public-runners.yml"


class PublishedArchiveActivationTests(unittest.TestCase):
    def test_feature_activation_requires_both_options(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        block = workflow.split("          archive_args=()", 1)[1]
        block = block.split("          if ! python src/automation/outings_intake.py", 1)[0]
        for flags, expected in (
                ("", []),
                ("--archive-expired", ["--archive-expired"]),
                ("--archive-published", []),
                ("--archive-expired --archive-published",
                 ["--archive-expired", "--archive-published"])):
            with self.subTest(flags=flags):
                # The shell function replaces only the local --help invocation.
                fixture = 'python() { printf "%s\\n" "$MOCK_HELP"; }\n'
                script = fixture + 'archive_args=()' + block + '\n' + \
                    'for arg in "${archive_args[@]}"; do printf "%s\\n" "$arg"; done\n'
                import os
                result = subprocess.run(["bash", "-euo", "pipefail", "-c", script],
                    text=True, capture_output=True, check=True,
                    env=dict(os.environ, MOCK_HELP=flags))
                self.assertEqual(result.stdout.splitlines(), expected)

    def test_archive_and_backlog_are_staged_together(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("PTITESONDES_INTAKE_DIAG=BACKLOG_CAPACITY", workflow)
        self.assertLess(workflow.rindex('cp "$OUT/backlog-archive/"*.json'),
                        workflow.rindex('cp "$OUT/backlog.json"'))
        self.assertLess(workflow.rindex('git -C state add -- "automation-intake/ptitesondes/backlog-archive"'),
                        workflow.rindex("push_private 'data(ptitesondes): collecter"))


if __name__ == "__main__":
    unittest.main()
