"""Durable PDF fixture batches: no production writes or raw payloads."""
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_pdf_queue as queue
from scripts import ondes_mail_fixture_cycle as cycle
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_reporting as reporting
from scripts import ondes_mail_mime_pipeline as pipeline
from test_ondes_mail_pdf_research import mail, PDF, PNG
from test_ondes_mail_go_bridge import LOCAL, raw_mail
from test_ondes_mail_event_blocks import FESTIVAL, OUTING, PLACE
from test_ondes_mail_organizers import GO, PO, KEY, entry
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest, PO_KEY
import test_ondes_mail_pdf_bridge as fixtures

LATER=fixtures.LATER


class PDFQueueTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.PDFBridgeTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db
        queue.initialize(self.db,GO,KEY)

    def put(self,source,reader=None,*,db=None,app=GO,key=KEY,now=LATER,attestor=attest):
        result=queue.enqueue(db or self.db,app,key,source,uid=1,now=now,
                             attest_fixture=attestor,document_reader=reader or (lambda *_:LOCAL))
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Local Band",repr(result))
        return result

    def stock(self,now=LATER):
        return queue.audit(self.db,GO,KEY,now=now)

    def test_batch_is_durable_idempotent_and_separate(self):
        source=self.case.prepare(mail())
        reader=Mock(return_value=LOCAL+"\n\n"+FESTIVAL)
        with patch("socket.create_connection",side_effect=AssertionError):
            first=self.put(source,reader)
            second=self.put(source,reader)
        self.assertEqual(first["newClaims"],2)
        self.assertEqual(second["duplicateBatches"],1)
        self.assertEqual(self.stock()["pendingClaimsByMotor"],{"concerts":1,"festivals":1})
        self.assertEqual(self.db.execute("SELECT count(*) FROM mail_referrals").fetchone()[0],0)
        payload=self.db.execute("SELECT payload FROM fixture_pdf_batches").fetchone()[0]
        for name in (b"Local Band",b"2027-05-01",b"Fixture Alpha",PDF,b"example.invalid"):
            self.assertNotIn(name,payload)
        self.assertEqual(reporting.snapshot(self.db,GO,KEY,now=LATER)["fixturePDFQueue"]["pendingClaims"],2)

    def test_changed_text_same_claim_and_changed_claim_held(self):
        source=self.case.prepare(mail())
        self.assertEqual(self.put(source)["newBatches"],1)
        before=self.db.execute("SELECT * FROM fixture_pdf_batches").fetchall()
        for changed in (LOCAL+"\f",LOCAL.replace("Local Band","Another Band"),LOCAL+"\n\n"+FESTIVAL):
            self.assertEqual(self.put(source,lambda *_:changed)["reason"],"pdf_extraction_conflict")
            self.assertEqual(self.db.execute("SELECT * FROM fixture_pdf_batches").fetchall(),before)

    def test_missing_review_and_native_reader_denied(self):
        source=self.case.case.populate(mail())
        reader=Mock()
        self.assertEqual(self.put(source,reader)["reason"],"review_required")
        reader.assert_not_called()
        self.assertEqual(self.put(source,pipeline.documents.isolated_text)["reason"],"invalid_context")

    def test_message_changed_no_reader_or_attestor(self):
        self.case.prepare(mail())
        reader,attestor=Mock(),Mock()
        changed=cycle.FixtureSource(8,{1:mail(body="Changed")})
        self.assertEqual(self.put(changed,reader,attestor=attestor)["reason"],"receipt_unavailable")
        reader.assert_not_called()
        attestor.assert_not_called()

    def test_revocation_before_write_and_audit(self):
        source=self.case.prepare(mail())
        self.put(source)
        def revoke(*args):
            org.record(self.db,GO,KEY,entry("revoke"))
            return LOCAL
        self.assertEqual(self.put(source,revoke)["reason"],"provenance_held")
        self.assertEqual(self.stock()["revokedOrUnknownBatches"],1)
        self.assertEqual(self.stock()["pendingClaims"],0)

    def test_expiry_and_bounded_purge_no_mail_delete(self):
        source=self.case.prepare(mail())
        self.put(source)
        now=NOW+dt.timedelta(days=30)
        self.assertEqual(self.stock(now)["expiredBatches"],1)
        self.assertEqual(queue.purge(self.db,GO,KEY,now=now)["expiredBatchesRemoved"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts").fetchone()[0],1)

    def test_corruption_blocks_report_and_purge(self):
        source=self.case.prepare(mail())
        self.put(source)
        self.db.execute("UPDATE fixture_pdf_batches SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(self.stock()["status"],"held")
        self.assertEqual(reporting.snapshot(self.db,GO,KEY,now=LATER)["status"],"held")
        self.assertEqual(queue.purge(self.db,GO,KEY,now=NOW+dt.timedelta(days=30))["status"],"held")

    def test_po_routes_and_account_isolation(self):
        db=self.case.case.account(PO,PO_KEY)
        queue.initialize(db,PO,PO_KEY)
        source=self.case.prepare(mail(),app=PO,key=PO_KEY,reader=lambda *_:OUTING)
        result=self.put(source,lambda *_:OUTING+"\n\n"+PLACE,db=db,app=PO,key=PO_KEY)
        self.assertEqual(result["newClaims"],2)
        self.assertEqual(queue.audit(db,PO,PO_KEY,now=LATER)["pendingClaimsByMotor"],{"sorties":1,"lieux":1})
        self.assertEqual(self.stock()["pendingClaims"],0)
        self.assertEqual(self.put(source,db=db,app=PO,key=KEY)["status"],"held")

    def test_mixed_attachments_no_document_batch(self):
        source=self.case.prepare(mail(parts=(("application/pdf",PDF),("image/png",PNG))))
        reader=Mock()
        self.assertEqual(self.put(source,reader)["reason"],"pdf_only_required")
        reader.assert_not_called()
        self.assertEqual(self.stock()["pendingClaims"],0)

    def test_epoch_recovery_only_same_extraction(self):
        raw=mail()
        source=self.case.prepare(raw)
        self.put(source)
        now=LATER+dt.timedelta(hours=1)
        path=self.case.case.root/(GO+".sqlite")
        result=cycle.run(path,GO,KEY,epoch=9,messages={1:raw},now=now,
                         bootstrap="history",attest_fixture=attest)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(self.stock(now)["unavailableBatches"],1)
        source=cycle.FixtureSource(9,{1:raw})
        self.assertEqual(self.put(source,now=now)["refreshedBatches"],1)
        self.assertEqual(self.stock(now)["pendingClaims"],1)
