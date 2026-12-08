"""PDF text research profile, synthetic bytes and injected isolated output."""
from email.message import EmailMessage
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_pdf_research as pdf
from scripts import ondes_mail_documents as docs
from scripts import ondes_mail_mime_pipeline as pipeline
import test_ondes_mail_fixture_cycle as fixture
from test_ondes_mail_organizers import GO, PO, KEY, SENDER
from test_ondes_mail_event_blocks import CONCERT, SECOND, OUTING, PLACE
from test_ondes_mail_tour_tables import table, FIRST, SECOND as TOUR_SECOND
from test_ondes_mail_festival_daily import notice, FIRST as DAILY_FIRST

PDF=b"%PDF-1.7\nsynthetic-only"
PNG=b"\x89PNG\r\n\x1a\nsynthetic-only"


def mail(body="Bonjour",parts=(("application/pdf",PDF),)):
    msg=EmailMessage()
    msg["From"]=SENDER
    msg["Subject"]="Annonce fictive"
    msg.set_content(body)
    for n,(mime,data) in enumerate(parts):
        main,sub=mime.split("/")
        msg.add_attachment(data,maintype=main,subtype=sub,filename=f"fixture-{n}.{sub}")
    return msg.as_bytes()


class PDFResearchTests(unittest.TestCase):
    def test_one_page_explicit_blocks_no_inheritance(self):
        result=pdf.analyze(CONCERT+"\n\n"+SECOND+"\n\f",GO)
        a,b=result["events"]
        self.assertEqual((a["date"],a["venue"]),("2027-05-01","Salle fictive A"))
        self.assertEqual((b["date"],b["venue"]),("2027-05-03","Salle fictive B"))
        self.assertNotIn("priceCents",b)
        self.assertFalse(result["publicationAllowed"])

    def test_po_routes_and_application_isolation(self):
        a,b=pdf.analyze(OUTING+"\n\n"+PLACE+"\f",PO)["events"]
        self.assertEqual((a["kind"],b["kind"]),("outing","permanent_place"))
        self.assertNotIn("date",b)
        self.assertEqual(pdf.analyze(OUTING,GO)["events"],[])

    def test_no_page_join_even_if_fields_complete(self):
        for text in (CONCERT.replace("Salle :","\fSalle :",1),CONCERT+"\f"+SECOND+"\f",
                     CONCERT+"\f\f"):
            result=pdf.analyze(text,GO)
            self.assertEqual(result["quarantineReason"],"pdf_page_binding_held")
            self.assertEqual(result["events"],[])

    def test_unstructured_text_no_layout_inference(self):
        for text in ("Festival metal 2027-06-01\nFixture Alpha\nVille A",
                     "2027-05-01    2027-05-03\nFixture Alpha    Fixture Beta",
                     "Concert metal 2027-05-01 à 20h"):
            self.assertEqual(pdf.analyze(text,GO)["classification"],"unclassified")

    def test_unsafe_incomplete_or_conflicting_fields_hold_all(self):
        for text in (CONCERT+"\nSous embargo",CONCERT+"\nDate : 2027-05-03",
                     CONCERT.replace("Salle fictive A","Salle \u202eA"),
                     CONCERT.replace("Salle fictive A","press@example.invalid"),
                     CONCERT.replace("Salle fictive A","Salle\tA"),
                     CONCERT+"\n\n"+CONCERT.replace("20h30","21h30")):
            self.assertEqual(pdf.analyze(text,GO)["events"],[])
            self.assertEqual(pdf.analyze(text,GO)["classification"],"quarantined")

    def test_tour_and_festival_daily_profiles_reused(self):
        rows=pdf.analyze(table(FIRST,TOUR_SECOND)+"\f",GO)["events"]
        self.assertEqual(len(rows),2)
        self.assertIn("Fixture Gamma",rows[0]["artists"])
        self.assertNotIn("Fixture Gamma",rows[1]["artists"])
        row,=pdf.analyze(notice(DAILY_FIRST)+"\f",GO)["events"]
        self.assertEqual(row["lineupByDate"],{"2027-06-01":["Fixture Gamma"]})
        self.assertNotIn("artists",row)

    def test_document_aggregate_only_single_read_no_ocr_structured_claim(self):
        reader=Mock(return_value=CONCERT+"\f")
        result=docs.analyze("application/pdf",PDF,GO,reader=reader)
        reader.assert_called_once_with("application/pdf",PDF)
        self.assertEqual(result["structuredResearchCount"],1)
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertNotIn("example.invalid",repr(result))
        self.assertFalse(result["publicationAllowed"])
        with patch.object(docs.pdf_research,"analyze") as parse:
            raster=docs.analyze("image/png",PNG,GO,reader=reader)
            parse.assert_not_called()
        self.assertEqual(raster["structuredResearchCount"],0)

    def test_mime_aggregate_separate_from_referrable_candidates(self):
        result=pipeline.analyze(mail(),GO,KEY,document_reader=lambda *_:CONCERT+"\f")
        self.assertEqual(result["documentStructuredCandidates"],1)
        self.assertEqual(result["structuredCandidates"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertFalse(result["publicationAllowed"])

    def test_multiple_attachments_and_cross_part_never_join(self):
        result=pipeline.analyze(mail(parts=(("application/pdf",PDF),("application/pdf",PDF+b"x"))),
                                GO,KEY,document_reader=lambda *_:CONCERT)
        self.assertEqual(result["documentStructuredCandidates"],0)
        result=pipeline.analyze(mail(body="Type : Concert\nArtistes : Fixture Alpha"),
                                GO,KEY,document_reader=lambda *_:"Date : 2027-05-01\nSalle : Salle A\nVille : Ville A")
        self.assertEqual(result["documentStructuredCandidates"],0)
        self.assertEqual(result["structuredCandidates"],0)

    def test_later_restricted_attachment_zeroes_document_counts(self):
        reader=Mock(side_effect=[CONCERT,"Concert sous embargo 2027-05-01"])
        result=pipeline.analyze(mail(parts=(("application/pdf",PDF),("image/png",PNG))),
                                GO,KEY,document_reader=reader)
        self.assertEqual(result["classification"],"quarantined")
        self.assertEqual(result["documentStructuredCandidates"],0)
        self.assertEqual(result["attachmentsAnalyzed"],0)

    def test_offline_review_still_no_nominative_referral(self):
        import datetime as dt
        from test_ondes_mail_provenance import NOW
        case=fixture.FixtureCycleTests()
        case.setUp()
        try:
            raw=mail()
            reader=Mock(return_value=CONCERT+"\f")
            with patch("socket.create_connection",side_effect=AssertionError):
                first=case.run_cycle({1:raw},reader=reader)
                second=case.run_cycle({1:raw},now=NOW+dt.timedelta(hours=1),reader=reader)
            self.assertEqual(first["status"],"simulated")
            self.assertEqual(second["status"],"simulated")
            self.assertEqual(second["replay"]["documentReviewOnly"],1)
            self.assertEqual(second["report"]["referrals"]["pending"],0)
            reader.assert_called_once()
        finally:
            case.doCleanups()
