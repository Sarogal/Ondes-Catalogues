"""Run the actual workflow selector with synthetic clocks and no credentials."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = (Path(__file__).resolve().parents[1] /
            ".github/workflows/grossesondes-concerts-private-intake-on-public-runners.yml")


class NominalRotationTests(unittest.TestCase):
    def test_scheduled_delays_and_recovery_boundaries(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        crons = re.findall(r"^    - cron: '([^']+)'", workflow, re.M)
        self.assertEqual(crons, ["18 7 * * *", "11 13 * * *", "11 20 * * *"])
        selector = workflow.split("PLANNED_CRON: ${{ github.event.schedule }}", 1)[1]
        script = textwrap.dedent(selector.split("run: |", 1)[1].split("\n      - ", 1)[0])
        self.assertEqual(workflow.count("SCAN_SLOT="), 1)
        self.assertNotIn("UTC_HOUR", workflow)
        self.assertIn('--scan-slot "$SCAN_SLOT"', workflow)
        cases = [(crons[0], "1038", 0), (crons[1], "1713", 1), (crons[2], "0010", 2),
                 ("", "0717", 2), ("", "0718", 0), ("", "0811", 0), ("", "1038", 0),
                 ("", "1310", 0), ("", "1311", 1), ("", "2010", 1), ("", "2011", 2)]
        for cron, clock, expected in cases:
            with self.subTest(cron=cron, clock=clock), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "env"
                subprocess.run(["bash", "-c", 'date() { echo "$CLOCK"; }\n' + script],
                               env={"PATH": os.defpath, "PLANNED_CRON": cron, "CLOCK": clock,
                                    "GITHUB_ENV": str(target)}, check=True, capture_output=True)
                self.assertEqual(target.read_text().strip(), f"SCAN_SLOT={expected}")
