import json
import unittest
from unittest.mock import patch

from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_document_worker as native
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_spreadsheet_worker as worker
from tests.test_ondes_mail_spreadsheet_proofs import mail,CSV,CHANGE,GO,PO,KEY
from tests.test_ondes_mail_workbook_changes import xlsx,ods,xls

MODE="spreadsheet:csv:grossesondes:discovery"
HEADER=["Type","Date","Groupe","Salle","Ville"]
DATA=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]


def emulate(mode,data):
    # Test double only; does not execute or certify Bubblewrap.
    return worker.encode(worker.research(mode,data))


class SpreadsheetMIMETests(unittest.TestCase):
    def run_fixture(self,raw,app=GO,purpose="discovery"):
        return pipeline.analyze_spreadsheet_fixture(fixture.FixtureSource(8,{1:raw}),
                                                   app,KEY,uid=1,purpose=purpose)

    def test_worker_four_formats_aggregate(self):
        for kind,data in (("csv",CSV),("xlsx",xlsx(HEADER,DATA)),
                          ("ods",ods(HEADER,DATA)),("xls",xls(HEADER,DATA))):
            mode="spreadsheet:"+kind+":grossesondes:discovery"
            r=worker.validate(emulate(mode,data),mode,data)
            self.assertEqual((r["status"],r["claims"],r["fieldProofs"]),("review",1,5))
            self.assertNotIn("Fixture Alpha",repr(r))

    def test_worker_changes_separate(self):
        r=worker.research("spreadsheet:csv:grossesondes:changes",CHANGE)
        self.assertEqual((r["status"],r["claims"]),("review",1))
        self.assertEqual(worker.research(MODE,CHANGE)["status"],"held")

    def test_worker_wrong_app(self):
        r=worker.research("spreadsheet:csv:ptitesondes:discovery",CSV)
        self.assertEqual(r["status"],"held")
        self.assertEqual(r["claims"],0)

    def test_response_tamper_and_unknown_fields(self):
        value=worker.research(MODE,CSV)
        for modification in ({"digest":"0"*64},{"mode":"spreadsheet:csv:ptitesondes:discovery"},
                             {"publicationAllowed":True},{"claims":True},{"fieldProofs":2001},
                             {"event":"Fixture Alpha"},{"profile":"other"}):
            with self.assertRaises(ValueError):
                worker.validate(worker.encode({**value,**modification}),MODE,CSV)
        with self.assertRaises(ValueError):
            worker.validate(json.dumps(value),MODE,CSV)

    def test_invalid_held_counts(self):
        r=worker.research(MODE,b"bad")
        with self.assertRaises(ValueError):
            worker.validate(worker.encode({**r,"claims":1}),MODE,b"bad")

    def test_mime_calls_only_worker_and_returns_counts(self):
        with patch.object(documents,"sandbox_output",side_effect=emulate) as sandbox:
            r=self.run_fixture(mail())
        sandbox.assert_called_once_with(MODE,CSV)
        self.assertEqual(r["classification"],"private_review")
        self.assertEqual(r["spreadsheetCandidates"],1)
        self.assertFalse(r["receiptVerified"])
        self.assertFalse(r["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(r))

    def test_no_fallback_when_worker_fails(self):
        with patch.object(documents,"sandbox_output",side_effect=ValueError("sandbox")):
            r=self.run_fixture(mail())
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["spreadsheetCandidates"],0)

    def test_envelope_held_before_worker(self):
        with patch.object(documents,"sandbox_output") as sandbox:
            for raw in (mail(subject="Embargo"),mail(body="Usage interne"),
                        mail(name="programme.xls"),mail(name="../programme.csv")):
                self.assertEqual(self.run_fixture(raw)["classification"],"quarantined")
            sandbox.assert_not_called()

    def test_nonfixture_source_rejected(self):
        with patch.object(documents,"sandbox_output") as sandbox:
            r=pipeline.analyze_spreadsheet_fixture(object(),GO,KEY,uid=1)
            self.assertEqual(r["classification"],"quarantined")
            sandbox.assert_not_called()

    def test_ordinary_pipeline_unchanged(self):
        with patch.object(documents,"sandbox_output") as sandbox:
            r=pipeline.analyze(mail(),GO,KEY)
            self.assertEqual(r["quarantineReason"],"unsupported_attachment")
            sandbox.assert_not_called()

    def test_changes_counts_not_discovery(self):
        with patch.object(documents,"sandbox_output",side_effect=emulate):
            r=self.run_fixture(mail(CHANGE),purpose="changes")
        self.assertEqual((r["spreadsheetCandidates"],r["spreadsheetChanges"]),(0,1))
        self.assertFalse(r["mutationAllowed"])

    def test_worker_mode_allowlist(self):
        self.assertTrue(all(native.spreadsheet_mode(m) for m in worker.MODES))
        for mode in ("spreadsheet:csv:other:discovery","spreadsheet:csv:grossesondes:both",
                     "spreadsheet:csv:grossesondes:discovery;id"):
            self.assertFalse(native.spreadsheet_mode(mode))

    def test_mount_allowlist_no_private_modules(self):
        with patch.object(documents.os,"readlink",return_value="fixture"):
            cmd=documents.sandbox_command("/fixture/input",MODE)
            regular=documents.sandbox_command("/fixture/input","application/pdf")
        for name in worker.MODULE_FILES:
            self.assertIn("/work/code/scripts/"+name,cmd)
            self.assertNotIn("/work/code/scripts/"+name,regular)
        self.assertNotIn("/work/code/scripts/ondes_mail_collector.py",cmd)
        self.assertNotIn("/work/code/scripts/ondes_mail_spreadsheet_proofs.py",cmd)
        self.assertEqual(cmd[-1],MODE)

    def test_bad_worker_response_held(self):
        with patch.object(documents,"sandbox_output",return_value='{"status":"review"}'):
            r=self.run_fixture(mail())
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["fieldProofs"],0)


if __name__=="__main__":
    unittest.main()
