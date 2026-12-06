"""Read-only rehearsal workflow and public diagnostics contract."""
from pathlib import Path
import unittest

from scripts import music_wikidata_rehearsal_report as report

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/music-wikidata-autonomous-rehearsal.yml"


def base(action="none",status="not_due",**fields):
    return dict({"mode":"preview","action":action,"status":status,
                 **dict.fromkeys(report.FLAGS,False)},**fields)


class RehearsalReportTests(unittest.TestCase):
    def test_allowed_aggregate_outcomes(self):
        for result in (
                base(),base("none","held"),base("private_recovery","would_recover"),
                base("reciprocal_recovery","would_recover"),
                base("discovery","would_execute"),base("name_research","would_execute"),
                base("reciprocal_admission","would_execute"),
                base("archive","would_prepare_archive",candidateCount=2),
                base("archive_refresh","refresh_required",archiveAuthenticated=True,changedFiles=2),
                base("batch_qualification","would_qualify",archiveAuthenticated=True,
                     candidateCount=200,qualifiedProofCount=0)):
            self.assertEqual(report.validate(result),result)

    def test_private_details_and_unknown_values_are_refused(self):
        for result in (base(artist="private"),base("unknown"),base(status="arbitrary"),
                       base("discovery","completed"),base("batch_qualification","would_qualify",
                         archiveAuthenticated=True,candidateCount=1,qualifiedProofCount=1)):
            with self.subTest(result=result), self.assertRaises(ValueError):
                report.validate(result)

    def test_any_write_or_qualification_refused(self):
        for flag in report.FLAGS:
            if flag=="archiveAuthenticated":
                continue
            with self.assertRaises(ValueError):
                report.validate(base(**{flag:True}))
        with self.assertRaises(ValueError):
            report.validate(base(mode="execute"))

    def test_limits_and_archive_evidence(self):
        for result in (base("archive","would_prepare_archive",candidateCount=201),
                       base("archive","would_prepare_archive",candidateCount=True),
                       base("archive_refresh","refresh_required",changedFiles=2),
                       base("archive_refresh","refresh_required",archiveAuthenticated=True,changedFiles=3),
                       base("batch_qualification","would_qualify",archiveAuthenticated=True,
                            candidateCount=0,qualifiedProofCount=0)):
            with self.assertRaises(ValueError):
                report.validate(result)


class RehearsalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_manual_read_only_both_locks(self):
        self.assertIn("workflow_dispatch:",self.text)
        self.assertNotIn("schedule:",self.text)
        self.assertIn("default: memory-only",self.text)
        self.assertIn("contents: read",self.text)
        self.assertNotIn("contents: write",self.text)
        self.assertNotIn("WRITE_TOKEN",self.text)
        self.assertNotIn("github.token",self.text)
        self.assertEqual(self.text.count("persist-credentials: false"),2)
        self.assertLess(self.text.index("group: grossesondes-concerts-public-private-intake"),
                        self.text.index("group: ondes-cloud-publication"))
        self.assertEqual(self.text.count("cancel-in-progress: false"),2)

    def test_archive_only_after_read_only_precheck(self):
        self.assertEqual(self.text.count("if: inputs.mode == 'archive-if-due' && steps.precheck.outputs.archive_due == 'true'"),2)
        self.assertLess(self.text.index("id: precheck"),self.text.index("--recv-keys"))
        self.assertEqual(self.text.count('mode="preview"'),2)
        self.assertNotIn('mode="execute"',self.text)
        self.assertIn("report.validate(result)",self.text)
        self.assertIn('print("archive_due="+str(r["action"]=="archive").lower(),file=out)',self.text)

    def test_no_private_payloads_or_persistent_credentials(self):
        self.assertNotIn("upload-artifact",self.text)
        self.assertNotIn("git push",self.text)
        self.assertNotIn("cat \"$RUNNER_TEMP",self.text)
        self.assertIn("GIT_CONFIG_KEY_0='http.https://github.com/Sarogal/GrossesOndes.extraheader'",self.text)
        self.assertIn("if: always()",self.text)
        for name in ("autonomous-precheck-error.log","autonomous-preview-error.log","autonomous-keyring.log"):
            self.assertIn(name,self.text.split("- name: Nettoyage",1)[1])
