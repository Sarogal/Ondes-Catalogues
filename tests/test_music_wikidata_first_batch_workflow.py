"""Contract checks for the manually enabled first-batch workflow."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/music-wikidata-first-batch.yml"


class FirstBatchWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_explicit_manual_mode_and_both_locks(self):
        self.assertIn("workflow_dispatch:", self.text)
        self.assertNotIn("    - cron:", self.text)
        self.assertIn("default: no-operation", self.text)
        self.assertIn("inputs.confirmation == 'qualify-200-private'", self.text)
        self.assertIn("vars.GROSSES_ONDES_MUSIC_COMMON_MODE == 'manual-pilot'", self.text)
        self.assertIn("group: grossesondes-concerts-public-private-intake", self.text)
        self.assertIn("group: ondes-cloud-publication", self.text)
        self.assertEqual(self.text.count("cancel-in-progress: false"), 2)
        self.assertIn("contents: read", self.text)
        self.assertNotIn("contents: write", self.text)

    def test_refuses_pending_legacy_work_before_download(self):
        check = self.text.index("Vérifier l'absence d'anciens cycles Wikidata")
        self.assertLess(check, self.text.index("Télécharger le manifeste"))
        self.assertIn("grossesondes-concerts-private-intake-on-public-runners.yml music-international-publisher-pilot.yml",self.text)
        self.assertIn("queued in_progress waiting pending requested",self.text)
        self.assertIn('if [[ "$count" != \'0\' ]]; then',self.text)

    def test_private_write_token_only_for_same_job_controller(self):
        self.assertEqual(self.text.count("GROSSES_ONDES_INTAKE_WRITE_TOKEN"),1)
        self.assertEqual(self.text.count("persist-credentials: false"),2)
        self.assertIn("GIT_CONFIG_KEY_0='http.https://github.com/Sarogal/GrossesOndes.extraheader'",self.text)
        self.assertIn("result = controller.run(",self.text)
        self.assertNotIn("upload-artifact",self.text)
        self.assertNotIn("git push",self.text)
        self.assertIn('assert r["eventPublicationAllowed"] is False',self.text)
        self.assertIn('<= r["candidateCount"] <= 200',self.text)
        self.assertIn('rm -f "$RUNNER_TEMP/first-batch.json" "$RUNNER_TEMP/first-batch-error.log"',self.text)

    def test_precheck_before_archive_and_write_token(self):
        start = self.text.index("Vérifier les temporisations avant le téléchargement")
        self.assertLess(self.text.index("repository: Sarogal/GrossesOndes"),start)
        self.assertLess(start,self.text.index("Télécharger le manifeste"))
        self.assertEqual(self.text.count("if: steps.readiness.outputs.ready == 'true'"),3)
        self.assertIn("controller.download_readiness(",self.text)
        self.assertIn('print("ready=" + str(r["downloadReady"]).lower(), file=out)',self.text)
        self.assertIn("nextKnownAllowedUTC",self.text)
