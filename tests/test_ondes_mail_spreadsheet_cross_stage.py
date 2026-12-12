"""Cross-stage spreadsheet fixture rehearsal; NOT isolated end-to-end admission.

The sandbox response is emulated in these tests. The proof and qualification
paths independently reparse the exact fixture on the host. Matching counts
do not attest identical extraction or authorize a production handoff.
"""
import copy
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_qualification as qualification
from scripts import ondes_mail_spreadsheet_worker as worker
from tests.test_ondes_mail_spreadsheet_proofs import mail,NOW
from tests.test_ondes_mail_workbook_changes import xlsx,ods,xls
import test_ondes_mail_spreadsheet_qualification as snapshots

GO="grossesondes"
PO="ptitesondes"
TYPES={kind:mime for mime,kind in proof.FORMATS.items()}
BUILDERS={"csv":lambda *rows:"\n".join(";".join(v or "" for v in row)
                                      for row in rows).encode("utf-8"),
          "xlsx":xlsx,"ods":ods,"xls":xls}
GO_HEADER=["Type","Date","Groupe","Salle","Ville"]
GO_ROW=["Concert","2027-05-01","Local Band","Salle fictive A","Ville fictive A"]
PO_HEADER=["Type","Date","Titre","Lieu","Commune","Horaire","Tranche d'âge"]
PO_ROW=["Sortie","2027-04-04","Conte fictif","Médiathèque fictive","Ville fictive","10h","3 à 8 ans"]
FEST_HEADER=["Type","Date","Date de fin","Titre","Salle","Ville","Groupe"]
FEST_ROW=["Festival","2027-06-01","2027-06-03","Festival fictif 2027",
          "Salle fictive","Commune fictive","Fixture Alpha"]
CHANGE_HEADER=["Type","Statut","Date initiale","Nouvelle date","Groupe","Salle","Ville"]
CHANGE_ROW=["Concert","Reporté","2027-05-01","2027-06-01",
            "Local Band","Salle fictive A","Ville fictive A"]


def source(kind,*rows,subject="Fixture"):
    data=BUILDERS[kind](*rows)
    raw=mail(data,TYPES[kind],"programme."+kind,subject=subject)
    return fixture.FixtureSource(8,{1:raw}),data


def emulate(mode,data):
    return worker.encode(worker.research(mode,data))


class SpreadsheetCrossStageTests(unittest.TestCase):
    def setUp(self):
        self.case=snapshots.QualificationTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def account(self,app):
        if app==GO:
            return self.case.go.db,snapshots.KEY
        return self.case.po.db,snapshots.PO_KEY

    def stock(self,app):
        db,_=self.account(app)
        return db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs ORDER BY id").fetchall()

    def no_authority(self,report):
        for key in ("publicationAllowed","senderAuthenticated","publicUseVerified",
                    "receiptVerified","mutationAllowed"):
            self.assertFalse(report[key],key)
        self.assertEqual(report["productionWrites"],0)
        self.assertNotIn("Local Band",repr(report))
        self.assertNotIn("Conte fictif",repr(report))
        self.assertNotIn("programme.",repr(report))

    def compare_stages(self,kind,app,header,row,mode="discovery"):
        db,key=self.account(app)
        s,data=source(kind,header,row)
        before=self.case.snapshots(app)
        expected=copy.deepcopy(before)
        with patch("socket.create_connection",side_effect=AssertionError), \
             patch.object(documents,"sandbox_output",side_effect=emulate) as sandbox:
            mime=pipeline.analyze_spreadsheet_fixture(s,app,key,uid=1,purpose=mode)
        sandbox.assert_called_once_with("spreadsheet:"+kind+":"+app+":"+mode,data)
        self.assertEqual(mime["classification"],"private_review",mime)
        self.no_authority(mime)
        count=mime["spreadsheetChanges" if mode=="changes" else "spreadsheetCandidates"]
        self.assertEqual(count,1)
        self.assertEqual(mime["spreadsheetCandidates" if mode=="changes" else "spreadsheetChanges"],0)
        recorded=proof.record(db,app,key,s,uid=1,mode=mode,now=NOW)
        self.no_authority(recorded)
        self.assertEqual(recorded["status"],"simulated",recorded)
        self.assertEqual(recorded["fieldProofs"],mime["fieldProofs"])
        replay=proof.replay(db,app,key,s,uid=1,mode=mode,now=NOW)
        self.no_authority(replay)
        self.assertEqual(replay["verifiedFields"],recorded["fieldProofs"])
        sealed=self.stock(app)
        diagnosed=qualification.preview(db,app,key,s,uid=1,mode=mode,now=NOW,
                                        today=snapshots.TODAY,snapshots=before)
        self.no_authority(diagnosed)
        self.assertEqual(diagnosed["status"],"simulated",diagnosed)
        self.assertEqual(diagnosed["diagnosed"],count)
        self.assertFalse(diagnosed["duplicateDecisionAllowed"])
        self.assertEqual(diagnosed["publisherCalls"],0)
        self.assertEqual(diagnosed["catalogueWrites"],0)
        self.assertEqual(before,expected)
        self.assertEqual(self.stock(app),sealed)
        again=proof.record(db,app,key,s,uid=1,mode=mode,now=NOW)
        self.assertEqual(again["duplicateBatches"],1)
        self.assertEqual(self.stock(app),sealed)
        for table in ("mail_referrals","mail_evidence_receipts","mail_evidence_revisions"):
            self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)
        return diagnosed

    def test_go_concert_all_four_formats(self):
        for kind in BUILDERS:
            with self.subTest(kind=kind):
                r=self.compare_stages(kind,GO,GO_HEADER,GO_ROW)
                self.assertEqual(r["diagnostics"]["concertExactBillSlotHints"],1)
                self.assertEqual(r["diagnosedByMotor"]["concerts"],1)
        self.assertEqual(len(self.stock(GO)),4)
        self.assertEqual(self.stock(PO),[])

    def test_go_festival_all_four_formats(self):
        for kind in BUILDERS:
            with self.subTest(kind=kind):
                r=self.compare_stages(kind,GO,FEST_HEADER,FEST_ROW)
                self.assertEqual(r["diagnostics"]["festivalExistingEditionHint"],1)
                self.assertEqual(r["diagnostics"]["festivalPartialLineupHeld"],1)

    def test_po_outing_all_four_formats(self):
        for kind in BUILDERS:
            with self.subTest(kind=kind):
                r=self.compare_stages(kind,PO,PO_HEADER,PO_ROW)
                self.assertEqual(r["diagnostics"]["outingSameSessionHints"],1)
                self.assertEqual(r["diagnosedByMotor"]["sorties"],1)
        self.assertEqual(len(self.stock(PO)),4)
        self.assertEqual(self.stock(GO),[])

    def test_po_permanent_place_all_four_formats(self):
        h=["Type","Titre","Lieu","Commune","Age"]
        row=["Lieu permanent","Médiathèque fictive","Espace jeunesse fictif",
             "Ville fictive","À partir de 3 ans"]
        for kind in BUILDERS:
            with self.subTest(kind=kind):
                r=self.compare_stages(kind,PO,h,row)
                self.assertEqual(r["diagnosedByMotor"]["lieux"],1)
                self.assertEqual(r["diagnosedByMotor"]["sorties"],0)

    def test_go_reschedule_all_four_formats(self):
        for kind in BUILDERS:
            with self.subTest(kind=kind):
                r=self.compare_stages(kind,GO,CHANGE_HEADER,CHANGE_ROW,"changes")
                self.assertEqual(r["changesReviewed"],1)
                self.assertEqual(r["changeIdentityHints"],1)

    def test_po_cancellation_all_four_formats_no_exact_session_inference(self):
        h=["Type","Statut","Date initiale","Titre","Lieu","Commune"]
        row=["Sortie","Annulée","2027-04-04","Conte fictif","Médiathèque fictive","Ville fictive"]
        for kind in BUILDERS:
            with self.subTest(kind=kind):
                r=self.compare_stages(kind,PO,h,row,"changes")
                self.assertEqual(r["changesReviewed"],1)
                self.assertEqual(r["changeIdentityHints"],0)

    def test_restricted_envelope_held_by_both_paths(self):
        db,key=self.account(GO)
        s,_=source("csv",GO_HEADER,GO_ROW,subject="Embargo")
        with patch.object(documents,"sandbox_output") as sandbox:
            r=pipeline.analyze_spreadsheet_fixture(s,GO,key,uid=1)
        sandbox.assert_not_called()
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(proof.record(db,GO,key,s,uid=1,mode="discovery",now=NOW)["status"],"held")
        self.assertEqual(self.stock(GO),[])

    def test_worker_failure_is_not_an_authorization_or_host_fallback(self):
        db,key=self.account(GO)
        s,_=source("csv",GO_HEADER,GO_ROW)
        with patch.object(documents,"sandbox_output",side_effect=ValueError("sandbox held")), \
             patch.object(proof,"record",side_effect=AssertionError("unexpected proof write")) as record:
            r=pipeline.analyze_spreadsheet_fixture(s,GO,key,uid=1)
        record.assert_not_called()
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["fieldProofs"],0)
        self.assertEqual(self.stock(GO),[])
        q=qualification.preview(db,GO,key,s,uid=1,mode="discovery",now=NOW,
                                today=snapshots.TODAY,snapshots=self.case.snapshots(GO))
        self.assertEqual(q["status"],"held")
        self.assertEqual(q["reason"],"spreadsheet_proof_missing")

    def test_wrong_scope_and_wrong_mode_held_by_both_paths(self):
        for app,mode,h,row in ((PO,"discovery",GO_HEADER,GO_ROW),
                               (GO,"discovery",CHANGE_HEADER,CHANGE_ROW)):
            db,key=self.account(app)
            s,_=source("csv",h,row)
            with patch.object(documents,"sandbox_output",side_effect=emulate):
                r=pipeline.analyze_spreadsheet_fixture(s,app,key,uid=1,purpose=mode)
            self.assertEqual(r["classification"],"quarantined")
            self.assertEqual(proof.record(db,app,key,s,uid=1,mode=mode,now=NOW)["status"],"held")
            self.assertEqual(self.stock(app),[])


if __name__=="__main__":
    unittest.main()
