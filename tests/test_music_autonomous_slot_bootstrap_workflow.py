"""Static workflow contracts; production credentials never used by tests."""
from pathlib import Path
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/music-autonomous-slot-bootstrap.yml"

class SlotBootstrapWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_explicit_main_only(self):
        self.assertIn("default: preview", self.text)
        self.assertIn("github.event_name == 'workflow_dispatch'", self.text)
        self.assertIn("github.ref == 'refs/heads/main'", self.text)
        self.assertIn("github.repository == 'Sarogal/Ondes-Catalogues'", self.text)
        self.assertNotIn("schedule:", self.text)
        self.assertNotIn("workflow_run:", self.text)

    def test_common_lock_order(self):
        self.assertLess(self.text.index("group: grossesondes-concerts-public-private-intake"),
                        self.text.index("group: ondes-cloud-publication"))
        self.assertEqual(self.text.count("queue: max"), 2)
        self.assertEqual(self.text.count("cancel-in-progress: false"), 2)

    def test_read_before_write_and_explicit_confirmation(self):
        self.assertEqual(self.text.count("GROSSES_ONDES_INTAKE_WRITE_TOKEN"), 1)
        self.assertLess(self.text.index("report = run(\"../confidential\", sys.argv[1])"),
                        self.text.index("GROSSES_ONDES_INTAKE_WRITE_TOKEN"))
        self.assertIn("if: inputs.confirmation == 'initialize-empty-slot-ledger' && steps.preview.outputs.missing == 'true'", self.text)
        self.assertIn('mode="initialize", confirmation=sys.argv[2]', self.text)
        self.assertIn("EXPECTED_BASE:", self.text)

    def test_no_publication_or_qualification(self):
        for forbidden in ("contents: write", "actions: write", "git push", "upload-artifact",
                          "music_wikidata_autonomous_cycle", "gh workflow run"):
            self.assertNotIn(forbidden, self.text)
        self.assertEqual(self.text.count('assert report["eventPublicationAllowed"] is False'), 2)
        self.assertEqual(self.text.count('assert report["networkQualificationAllowed"] is False'), 2)
        self.assertIn("automation/concerts/intake/music-autonomous-slot-guard.json", self.text)

if __name__ == "__main__":
    unittest.main()
