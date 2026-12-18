"""Document-to-motor diagnostics, synthetic private receipt only."""
import copy
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_pdf_bridge as bridge
from scripts import ondes_mail_fixture_cycle as cycle
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_mime_pipeline as pipeline
from test_ondes_mail_pdf_research import mail, PDF, PNG
from test_ondes_mail_go_bridge import LOCAL, raw_mail
from test_ondes_mail_event_blocks import FESTIVAL, OUTING, PLACE
from test_ondes_mail_organizers import GO, PO, KEY, entry
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest, PO_KEY
import test_ondes_mail_referral_consumer as fixtures

LATER=NOW+dt.timedelta(hours=1)


class PDFBridgeTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db

    def prepare(self,raw,*,app=GO,key=KEY,reader=None,extra=None):
        messages={1:raw,**(extra or {})}
        path=self.case.root/(app+".sqlite")
        for now in (NOW,LATER):
            result=cycle.run(path,app,key,epoch=8,messages=messages,now=now,
                             bootstrap="history",attest_fixture=attest,
                             document_reader=reader or (lambda *_:LOCAL))
            self.assertEqual(result["status"],"simulated")
        return cycle.FixtureSource(8,messages)

    def preview(self,source,reader=None,*,db=None,app=GO,key=KEY,now=LATER,attestor=attest):
        snapshots=self.case.go if app==GO else self.case.po
        before=copy.deepcopy(snapshots)
        result=bridge.preview(db or self.db,app,key,source,uid=1,now=now,
                             today=fixtures.TODAY,snapshots=snapshots,attest_fixture=attestor,
                             document_reader=reader or (lambda *_:LOCAL+"\n\n"+FESTIVAL))
        self.assertEqual(snapshots,before)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["senderAuthenticated"])
        self.assertFalse(result["publicUseVerified"])
        self.assertEqual(result["durableReferralsCreated"],0)
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_exact_pdf_review_two_motors_read_only(self):
        source=self.prepare(mail())
        before=self.db.total_changes
        self.db.execute("PRAGMA query_only=ON")
        reader=Mock(return_value=LOCAL+"\n\n"+FESTIVAL)
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.preview(source,reader)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["diagnosedByMotor"],{"concerts":1,"festivals":1})
        self.assertEqual(result["diagnostics"]["concertExactBillSlotHints"],1)
        self.assertEqual(result["diagnostics"]["festivalPartialLineupHeld"],1)
        reader.assert_called_once_with("application/pdf",PDF)
        self.assertEqual(self.db.total_changes,before)

    def test_exact_stored_body_claim_hint_not_a_new_referral(self):
        source=self.prepare(mail(),extra={2:raw_mail(LOCAL)})
        result=self.preview(source,lambda *_:LOCAL)
        self.assertEqual(result["exactStoredClaimHints"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mail_referrals").fetchone()[0],1)
        self.assertEqual(result,self.preview(source,lambda *_:LOCAL))

    def test_po_routes_and_wrong_account(self):
        db=self.case.account(PO,PO_KEY)
        source=self.prepare(mail(),app=PO,key=PO_KEY,reader=lambda *_:OUTING)
        result=self.preview(source,lambda *_:OUTING+"\n\n"+PLACE,db=db,app=PO,key=PO_KEY)
        self.assertEqual(result["diagnosedByMotor"],{"sorties":1,"lieux":1})
        self.assertEqual(self.preview(source,db=db,app=PO,key=KEY)["status"],"held")

    def test_missing_review_never_calls_reader_or_attestor(self):
        raw=mail()
        source=self.case.populate(raw)
        reader,attestor=Mock(),Mock()
        self.assertEqual(self.preview(source,reader,attestor=attestor)["reason"],"review_required")
        reader.assert_not_called()
        attestor.assert_not_called()

    def test_changed_bytes_epoch_and_expiry_precede_read(self):
        source=self.prepare(mail())
        reader,attestor=Mock(),Mock()
        for other,now in ((cycle.FixtureSource(8,{1:mail(body="Changed")}),LATER),
                          (cycle.FixtureSource(9,{1:mail()}),LATER),
                          (source,NOW+dt.timedelta(days=30))):
            self.assertEqual(self.preview(other,reader,now=now,attestor=attestor)["status"],"held")
        reader.assert_not_called()
        attestor.assert_not_called()

    def test_provenance_and_native_reader_denied(self):
        source=self.prepare(mail())
        reader=Mock()
        self.assertEqual(self.preview(source,reader,attestor=lambda *_:(None,None))["reason"],"provenance_held")
        reader.assert_not_called()
        self.assertEqual(self.preview(source,pipeline.documents.isolated_text)["reason"],"invalid_context")

    def test_revocation_during_read_discards_diagnostics(self):
        source=self.prepare(mail())
        def revoke(*args):
            org.record(self.db,GO,KEY,entry("revoke"))
            return LOCAL
        result=self.preview(source,revoke)
        self.assertEqual(result["reason"],"provenance_held")
        self.assertEqual(result["diagnosed"],0)
        self.assertIsNone(result["diagnostics"])

    def test_review_changed_during_diagnostic_discards_result(self):
        source=self.prepare(mail())
        original=consumer.diagnostic
        def change(*args):
            result=original(*args)
            self.db.execute("UPDATE mail_review_queue SET status='held'")
            self.db.commit()
            return result
        with patch.object(consumer,"diagnostic",side_effect=change):
            result=self.preview(source,lambda *_:LOCAL)
        self.assertEqual(result["status"],"held")
        self.assertIsNone(result["diagnostics"])

    def test_embargo_and_unstructured_pdf_no_claims(self):
        source=self.prepare(mail())
        for text in (LOCAL+"\nSous embargo","Concert metal 2027-05-01",
                     LOCAL+"\f"+FESTIVAL):
            result=self.preview(source,lambda *_:text)
            self.assertEqual(result["status"],"held")
            self.assertEqual(result["diagnosed"],0)

    def test_mixed_attachments_never_read_for_preview(self):
        source=self.prepare(mail(parts=(("application/pdf",PDF),("image/png",PNG))))
        reader=Mock()
        self.assertEqual(self.preview(source,reader)["reason"],"pdf_only_required")
        reader.assert_not_called()
