"""End-to-end explicit fixture orchestration, simulated sandbox boundary."""
import copy
import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_cycle as cycle
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_spreadsheet_office_audit as office
from tests.test_ondes_mail_spreadsheet_proofs import mail,NOW
from test_ondes_mail_fixture_cycle import PO_KEY
from test_ondes_mail_organizers import GO,PO,KEY
import test_ondes_mail_referral_consumer as fixtures


def emulate(mode,data):
    return worker.encode(worker.research(mode,data))


class SpreadsheetCycleTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db
        proof.initialize(self.db,GO,KEY)

    def invoke(self,messages,jobs=((1,"discovery"),),*,app=GO,key=KEY):
        snapshots=self.case.go if app==GO else self.case.po
        before=copy.deepcopy(snapshots)
        result=cycle.run(self.case.root/(app+".sqlite"),app,key,epoch=8,
                         messages=messages,jobs=jobs,now=NOW,today=fixtures.TODAY,
                         snapshots=snapshots)
        self.assertEqual(snapshots,before)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["mutationAllowed"])
        self.assertFalse(result["receiptVerified"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        return result

    def annual(self,app=GO):
        return mail(office.csv_bytes(office.ANNUAL[app]))

    def count(self,table):
        return self.db.execute("SELECT count(*) FROM "+table).fetchone()[0]

    def test_annual_go_and_po_cycle_idempotent(self):
        po=self.case.account(PO,PO_KEY)
        proof.initialize(po,PO,PO_KEY)
        for app,key,db,route,fields in ((GO,KEY,self.db,"concerts",720),
                                      (PO,PO_KEY,po,"sorties",800)):
            messages={1:self.annual(app)}
            with patch.object(cycle.proof.pipeline.documents,"sandbox_output",
                              side_effect=emulate) as launch:
                first=self.invoke(messages,app=app,key=key)
                second=self.invoke(messages,app=app,key=key)
            self.assertEqual(launch.call_count,6)
            for report in (first,second):
                self.assertEqual(report["status"],"simulated",report)
                self.assertEqual((report["jobsCompleted"],report["diagnosed"],
                                  report["verifiedFields"]),(1,72,fields))
                self.assertEqual(report["diagnosedByMotor"][route],72)
                self.assertTrue(report["workerConcordanceVerified"])
            self.assertEqual(first["newBatches"],1)
            self.assertEqual(second["duplicateBatches"],1)
            for table,expected in (("fixture_spreadsheet_proofs",1),("receipts",0),
                                   ("mail_referrals",0)):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],
                                 expected)

    def test_explicit_plan_changes_separate_from_discovery(self):
        change=mail("Type;Statut;Date initiale;Groupe;Salle;Ville;Nouvelle date\nConcert;Reporté;2027-05-01;Local Band;Salle fictive A;Ville fictive A;2027-06-01".encode())
        messages={1:self.annual(),2:change}
        with patch.object(cycle.proof.pipeline.documents,"sandbox_output",side_effect=emulate):
            r=self.invoke(messages,((1,"discovery"),(2,"changes")))
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual((r["jobsCompleted"],r["diagnosed"],r["changesReviewed"]),(2,73,1))
        self.assertEqual(self.count("fixture_spreadsheet_proofs"),2)

    def test_invalid_plan_and_wrong_key_never_launch(self):
        messages={1:self.annual()}
        with patch.object(cycle.proof.pipeline.documents,"sandbox_output") as launch:
            for jobs in ((),((1,"discovery"),(1,"changes")),((2,"discovery"),),
                         ((1,"invalid"),),[(1,"discovery")]):
                self.assertEqual(self.invoke(messages,jobs)["status"],"held")
            self.assertEqual(self.invoke(messages,key=b"x"*32)["status"],"held")
            launch.assert_not_called()
        self.assertEqual(self.count("fixture_spreadsheet_proofs"),0)

    def test_interruption_after_record_replays_without_duplicates(self):
        messages={1:self.annual()}
        with patch.object(cycle.proof.pipeline.documents,"sandbox_output",side_effect=emulate), \
                patch.object(cycle.qualification,"preview",side_effect=RuntimeError):
            r=self.invoke(messages)
        self.assertEqual((r["status"],r["stage"],r["jobsCompleted"]),
                         ("partial","qualification",0))
        self.assertFalse(r["workerConcordanceVerified"])
        self.assertEqual(self.count("fixture_spreadsheet_proofs"),1)
        with patch.object(cycle.proof.pipeline.documents,"sandbox_output",side_effect=emulate):
            r=self.invoke(messages)
        self.assertEqual((r["status"],r["newBatches"],r["duplicateBatches"]),
                         ("simulated",0,1))
        self.assertEqual(self.count("fixture_spreadsheet_proofs"),1)

    def test_worker_unavailable_and_state_lock_fail_closed(self):
        messages={1:self.annual()}
        with patch.object(cycle.proof.pipeline.documents,"sandbox_output",side_effect=ValueError):
            r=self.invoke(messages)
        self.assertEqual((r["status"],r["stage"],r["jobsCompleted"]),("partial","record",0))
        self.assertEqual(self.count("fixture_spreadsheet_proofs"),0)
        with cycle.collector.cycle_lock(self.case.root/(GO+".sqlite")), \
                patch.object(cycle.proof.pipeline.documents,"sandbox_output") as launch:
            self.assertEqual(self.invoke(messages)["status"],"held")
            launch.assert_not_called()
