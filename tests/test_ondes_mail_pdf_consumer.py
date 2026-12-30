"""Offline PDF consumption: exact claims and route isolation."""
import copy
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_pdf_consumer as pdf
from scripts import ondes_mail_pdf_queue as queue
from scripts import ondes_mail_fixture_cycle as cycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_referral_consumer as consumer
from test_ondes_mail_pdf_research import mail, PDF
from test_ondes_mail_go_bridge import LOCAL
from test_ondes_mail_event_blocks import FESTIVAL, OUTING, PLACE
from test_ondes_mail_organizers import GO, PO, KEY, entry
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest, PO_KEY
import test_ondes_mail_pdf_queue as fixtures

LATER=fixtures.LATER
TEXT=LOCAL+"\n\n"+FESTIVAL


class PDFConsumerTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.PDFQueueTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db

    def prepare(self):
        source=self.case.case.prepare(mail())
        self.assertEqual(self.case.put(source,lambda *_:TEXT)["newClaims"],2)
        return source

    def preview(self,source,reader=None,*,route="concerts",db=None,app=GO,key=KEY,now=LATER,
                attestor=attest,offset=0):
        snapshots=self.case.case.case.go if app==GO else self.case.case.case.po
        before=copy.deepcopy(snapshots)
        result=pdf.preview(db or self.db,app,key,source,route=route,now=now,
                           today=dt.date(2026,12,8),snapshots=snapshots,attest_fixture=attestor,
                           document_reader=reader or (lambda *_:TEXT),offset=offset)
        self.assertEqual(snapshots,before)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["motorOutcomesMeasured"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_route_only_and_read_once_no_writes(self):
        source=self.prepare()
        before=self.db.total_changes
        self.db.execute("PRAGMA query_only=ON")
        reader=Mock(return_value=TEXT)
        with patch("socket.create_connection",side_effect=AssertionError):
            a=self.preview(source,reader)
            b=self.preview(source,reader,route="festivals")
        self.assertEqual(a["diagnosedClaims"],1)
        self.assertEqual(a["diagnostics"]["concertExactBillSlotHints"],1)
        self.assertEqual(a["diagnostics"]["festivalCandidates"],0)
        self.assertEqual(b["diagnostics"]["concertCandidates"],0)
        self.assertEqual(b["diagnostics"]["festivalCandidates"],1)
        self.assertEqual(reader.call_count,2)
        self.assertEqual(self.db.total_changes,before)

    def test_repeat_does_not_acknowledge(self):
        source=self.prepare()
        self.assertEqual(self.preview(source),self.preview(source))
        self.assertEqual(queue.audit(self.db,GO,KEY,now=LATER)["pendingClaims"],2)

    def test_different_exact_extraction_holds_whole_batch(self):
        source=self.prepare()
        for text in (TEXT+"\f",LOCAL,TEXT+"\nSous embargo"):
            result=self.preview(source,lambda *_:text)
            self.assertEqual(result["diagnosedClaims"],0)
            self.assertEqual(result["heldClaims"],1)
            self.assertEqual(result["diagnostics"]["concertCandidates"],0)

    def test_other_route_skipped_without_read(self):
        source=self.case.case.prepare(mail())
        self.case.put(source)
        reader,attestor=Mock(),Mock()
        result=self.preview(source,reader,route="festivals",attestor=attestor)
        self.assertEqual(result["skipped"]["otherRoute"],1)
        reader.assert_not_called()
        attestor.assert_not_called()

    def test_changed_bytes_and_provenance_before_reader(self):
        source=self.prepare()
        reader,attestor=Mock(),Mock()
        changed=cycle.FixtureSource(8,{1:mail(body="Changed")})
        self.assertEqual(self.preview(changed,reader,attestor=attestor)["heldBatches"],1)
        attestor.assert_not_called()
        self.assertEqual(self.preview(source,reader,attestor=lambda *_:(None,None))["heldBatches"],1)
        reader.assert_not_called()

    def test_expiry_revocation_and_wrong_epoch(self):
        source=self.prepare()
        reader=Mock()
        result=self.preview(source,reader,now=NOW+dt.timedelta(days=30))
        self.assertEqual(result["skipped"]["expired"],1)
        org.record(self.db,GO,KEY,entry("revoke"))
        self.assertEqual(self.preview(source,reader)["skipped"]["revokedOrUnknown"],1)
        self.assertEqual(self.preview(cycle.FixtureSource(9,{1:mail()}),reader)["status"],"held")
        reader.assert_not_called()

    def test_revocation_during_diagnostic_discards_batch(self):
        source=self.prepare()
        original=consumer.diagnostic
        def revoke(*args):
            result=original(*args)
            org.record(self.db,GO,KEY,entry("revoke"))
            return result
        with patch.object(consumer,"diagnostic",side_effect=revoke):
            result=self.preview(source)
        self.assertEqual(result["heldBatches"],1)
        self.assertEqual(result["diagnostics"]["concertCandidates"],0)

    def test_valid_mac_but_wrong_other_route_claim_is_held(self):
        source=self.prepare()
        record=self.db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches").fetchone()
        row=queue.decode(record,GO,KEY)
        for claim in row["claims"]:
            if claim["route"]=="festivals":
                claim["claim"]="f"*64
        payload=org.canonical(row)
        self.db.execute("UPDATE fixture_pdf_batches SET payload=?,tag=?",
                        (payload,queue.tag(KEY,GO,payload)))
        self.db.commit()
        result=self.preview(source)
        self.assertEqual(result["heldBatches"],1)
        self.assertEqual(result["diagnosedClaims"],0)

    def test_wrong_binding_corruption_and_native_reader_denied(self):
        source=self.prepare()
        self.assertEqual(self.preview(source,key=b"z"*32)["status"],"held")
        self.assertEqual(self.preview(source,pipeline.documents.isolated_text)["status"],"held")
        self.db.execute("UPDATE fixture_pdf_batches SET tag=?",("0"*64,))
        self.db.commit()
        self.assertIsNone(self.preview(source)["diagnostics"])

    def test_po_two_routes_isolation(self):
        db=self.case.case.case.account(PO,PO_KEY)
        queue.initialize(db,PO,PO_KEY)
        text=OUTING+"\n\n"+PLACE
        source=self.case.case.prepare(mail(),app=PO,key=PO_KEY,reader=lambda *_:text)
        self.assertEqual(self.case.put(source,lambda *_:text,db=db,app=PO,key=PO_KEY)["newClaims"],2)
        for route in ("sorties","lieux"):
            result=self.preview(source,lambda *_:text,route=route,db=db,app=PO,key=PO_KEY)
            self.assertEqual(result["diagnosedClaims"],1)
        self.assertEqual(self.preview(source,lambda *_:text,route="concerts",db=db,app=PO,key=PO_KEY)["status"],"held")

    def test_bounded_pages_with_other_route(self):
        raw=mail()
        source=self.case.case.prepare(raw,extra={2:mail(body="Second")})
        self.case.put(source,lambda *_:TEXT)
        result=queue.enqueue(self.db,GO,KEY,source,uid=2,now=LATER,attest_fixture=attest,
                             document_reader=lambda *_:FESTIVAL)
        self.assertEqual(result["newClaims"],1)
        with patch.object(pdf,"MAX_BATCHES",1):
            first=self.preview(source)
            second=self.preview(source,offset=first["nextOffset"])
        self.assertEqual(first["examinedBatches"],1)
        self.assertIsNone(second["nextOffset"])
        self.assertEqual(first["diagnosedClaims"]+second["diagnosedClaims"],1)
        self.assertEqual(first["skipped"]["otherRoute"]+second["skipped"]["otherRoute"],1)
