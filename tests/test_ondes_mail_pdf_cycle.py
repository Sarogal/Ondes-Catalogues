"""Opt-in end-to-end PDF fixture cycle: no live data or native execution."""
import copy
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_pdf_cycle as pdf
from scripts import ondes_mail_fixture_cycle as cycle
from scripts import ondes_mail_pdf_consumer as consumer
from scripts import ondes_mail_mime_pipeline as pipeline
from test_ondes_mail_pdf_research import mail, PDF, PNG
from test_ondes_mail_go_bridge import LOCAL, raw_mail
from test_ondes_mail_event_blocks import FESTIVAL, OUTING, PLACE
from test_ondes_mail_organizers import GO, PO, KEY
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest, PO_KEY
import test_ondes_mail_referral_consumer as fixtures

LATER=NOW+dt.timedelta(hours=1)
TEXT=LOCAL+"\n\n"+FESTIVAL


class PDFCycleTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db

    def run_cycle(self,messages,*,now=NOW,reader=None,opt=True,app=GO,key=KEY,epoch=8,
                  attestor=attest,snapshots=None):
        data=self.case.go if app==GO else self.case.po
        data=data if snapshots is None else snapshots
        before=copy.deepcopy(data)
        kwargs={"pdf_snapshots":data,"pdf_today":fixtures.TODAY} if opt else {}
        result=cycle.run(self.case.root/(app+".sqlite"),app,key,epoch=epoch,messages=messages,
                         now=now,bootstrap="history",attest_fixture=attestor,
                         document_reader=reader or (lambda *_:TEXT),**kwargs)
        self.assertEqual(data,before)
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_explicit_setup_required_before_collection(self):
        result=self.run_cycle({1:mail()})
        self.assertEqual(result["status"],"held")
        self.assertIsNone(result["collection"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts").fetchone()[0],0)

    def test_default_cycle_unchanged_after_setup(self):
        pdf.initialize(self.db,GO,KEY)
        messages={1:mail()}
        self.run_cycle(messages,opt=False)
        result=self.run_cycle(messages,now=LATER,opt=False)
        self.assertEqual(result["status"],"simulated")
        self.assertIsNone(result["pdf"])
        self.assertEqual(result["report"]["fixturePDFQueue"]["pendingClaims"],0)
        self.assertEqual(result["replay"]["documentReviewOnly"],1)

    def test_full_chain_review_then_queue_and_diagnostics(self):
        pdf.initialize(self.db,GO,KEY)
        messages={1:mail()}
        reader=Mock(return_value=TEXT)
        with patch("socket.create_connection",side_effect=AssertionError):
            first=self.run_cycle(messages,reader=reader)
            self.assertEqual(first["status"],"simulated")
            reader.assert_not_called()
            second=self.run_cycle(messages,reader=reader,now=LATER)
        self.assertEqual(second["status"],"simulated")
        self.assertEqual(second["pdf"]["scan"]["newClaims"],2)
        self.assertEqual(second["report"]["fixturePDFQueue"]["pendingClaims"],2)
        self.assertEqual(second["report"]["fixturePDFDiagnostics"]["byMotor"]["concerts"]["potential_existing"],1)
        self.assertEqual(second["report"]["fixturePDFDiagnostics"]["byMotor"]["festivals"]["identity_review"],1)
        self.assertEqual(second["report"]["referrals"]["pending"],0)
        self.assertEqual(reader.call_count,4)

    def test_legacy_review_done_recovered_and_idempotent(self):
        messages={1:mail()}
        self.run_cycle(messages,opt=False)
        self.run_cycle(messages,opt=False,now=LATER)
        pdf.initialize(self.db,GO,KEY)
        a=self.run_cycle(messages,now=LATER)
        b=self.run_cycle(messages,now=LATER)
        self.assertEqual(a["pdf"]["scan"]["newBatches"],1)
        self.assertEqual(b["pdf"]["scan"]["duplicateBatches"],1)
        self.assertEqual(b["pdf"]["diagnosticsByMotor"]["concerts"]["unchanged"],1)
        self.assertEqual(b["report"]["fixturePDFQueue"]["pendingClaims"],2)

    def test_checkpoint_interruption_replays_without_duplicates(self):
        pdf.initialize(self.db,GO,KEY)
        messages={1:mail()}
        self.run_cycle(messages)
        with patch.object(pdf,"checkpoint",side_effect=RuntimeError("fixture interruption")):
            result=self.run_cycle(messages,now=LATER)
        self.assertEqual(result["status"],"partial")
        self.assertEqual(result["stage"],"pdf")
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_pdf_batches").fetchone()[0],1)
        resumed=self.run_cycle(messages,now=LATER)
        self.assertEqual(resumed["pdf"]["scan"]["duplicateBatches"],1)
        self.assertEqual(resumed["pdf"]["diagnosticsByMotor"]["concerts"]["unchanged"],1)
        self.assertEqual(resumed["status"],"simulated")

    def test_bounded_rotation_and_route_pagination(self):
        pdf.initialize(self.db,GO,KEY)
        messages={1:mail(),2:mail(body="Second")}
        self.run_cycle(messages)
        with patch.object(pdf,"MAX_SCAN",1),patch.object(consumer,"MAX_BATCHES",1):
            a=self.run_cycle(messages,now=LATER)
            b=self.run_cycle(messages,now=LATER)
            c=self.run_cycle(messages,now=LATER)
            d=self.run_cycle(messages,now=LATER)
        self.assertEqual([x["pdf"]["scan"]["newBatches"] for x in (a,b,c,d)],[1,1,0,0])
        self.assertTrue(c["pdf"]["receiptSweepWrapped"])
        self.assertEqual(d["report"]["fixturePDFQueue"]["pendingClaims"],4)

    def test_other_documents_remain_review_only(self):
        pdf.initialize(self.db,GO,KEY)
        messages={1:mail(parts=(("application/pdf",PDF),("image/png",PNG))),2:mail()}
        reader=Mock(return_value=TEXT)
        self.run_cycle(messages,reader=reader)
        result=self.run_cycle(messages,reader=reader,now=LATER)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["pdf"]["scan"]["otherDocuments"],1)
        self.assertEqual(result["pdf"]["scan"]["newBatches"],1)

    def test_provenance_deferral_then_sweep_retry(self):
        pdf.initialize(self.db,GO,KEY)
        messages={1:mail()}
        self.run_cycle(messages)
        result=self.run_cycle(messages,now=LATER,attestor=lambda *_:(None,None))
        self.assertEqual(result["pdf"]["scan"]["held"],1)
        self.assertEqual(result["report"]["fixturePDFQueue"]["pendingClaims"],0)
        resumed=self.run_cycle(messages,now=LATER+dt.timedelta(hours=1))
        self.assertEqual(resumed["pdf"]["scan"]["newClaims"],2)

    def test_epoch_refresh_and_cursor_integrity(self):
        pdf.initialize(self.db,GO,KEY)
        raw=mail()
        self.run_cycle({1:raw})
        self.run_cycle({1:raw},now=LATER)
        result=self.run_cycle({2:raw},epoch=9,now=LATER+dt.timedelta(hours=1))
        self.assertEqual(result["pdf"]["scan"]["refreshedBatches"],1)
        self.db.execute("UPDATE fixture_pdf_sweep SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(self.run_cycle({2:raw},epoch=9,now=LATER+dt.timedelta(hours=1))["status"],"held")

    def test_po_isolation_and_native_reader_denied(self):
        db=self.case.account(PO,PO_KEY)
        pdf.initialize(db,PO,PO_KEY)
        text=OUTING+"\n\n"+PLACE
        messages={1:mail()}
        self.run_cycle(messages,app=PO,key=PO_KEY,reader=lambda *_:text)
        result=self.run_cycle(messages,app=PO,key=PO_KEY,now=LATER,reader=lambda *_:text)
        self.assertEqual(result["report"]["fixturePDFQueue"]["pendingClaimsByMotor"],{"sorties":1,"lieux":1})
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts").fetchone()[0],0)
        self.assertEqual(self.run_cycle(messages,app=PO,key=PO_KEY,reader=pipeline.documents.isolated_text)["status"],"held")
