"""Synthetic MIME end-to-end simulation; native parsers are mocked."""
from email.message import EmailMessage
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_mime_pipeline as pipeline
from test_ondes_mail_calendar import fixture as calendar_fixture, event
from test_ondes_mail_event_blocks import CONCERT, OUTING

GO="grossesondes"
PO="ptitesondes"
KEY=b"k"*32
PDF=b"%PDF-1.7\nsynthetic-only"
PNG=b"\x89PNG\r\n\x1a\nsynthetic-only"


def message(text="Bonjour",subject="Annonce"):
    msg=EmailMessage()
    msg["From"]="Fixture <fiction@example.invalid>"
    msg["Subject"]=subject
    msg.set_content(text)
    return msg


def attach(msg,data,mime,filename):
    maintype,subtype=mime.split("/")
    msg.add_attachment(data,maintype=maintype,subtype=subtype,filename=filename)


class MimePipelineTests(unittest.TestCase):
    def inspect(self,msg,app=GO,reader=None):
        if reader is None:
            reader=Mock(return_value="Concert punk 2027-05-01")
        raw=msg.as_bytes() if isinstance(msg,EmailMessage) else msg
        result=pipeline.analyze(raw,app,KEY,document_reader=reader)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified"):
            self.assertFalse(result[flag])
        self.assertTrue(result["simulationOnly"])
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_text_structured_fields_only_aggregate(self):
        for body,app in ((CONCERT,GO),(OUTING,PO)):
            with self.subTest(app=app):
                result=self.inspect(message(body),app)
                self.assertEqual(result["classification"],"private_review")
                self.assertEqual(result["structuredCandidates"],1)
                self.assertNotIn("fictive",repr(result))
                self.assertNotIn("Fixture Alpha",repr(result))
        self.assertEqual(self.inspect(message("Bonjour"))["classification"],"unclassified")

    def test_calendar_pdf_and_duplicate_exact_attachment(self):
        msg=message()
        attach(msg,PDF,"application/pdf","press.pdf")
        attach(msg,PDF,"application/pdf","copy.pdf")
        attach(msg,calendar_fixture(event()),"text/calendar","dates.ics")
        reader=Mock(return_value="Concert métal 2027-05-01")
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.inspect(msg,reader=reader)
        self.assertEqual(result["classification"],"private_review")
        self.assertEqual(result["attachmentsDetected"],3)
        self.assertEqual(result["attachmentsAnalyzed"],2)
        self.assertEqual(result["duplicateAttachments"],1)
        self.assertEqual(result["documentHints"],1)
        self.assertEqual(result["calendarEvents"],1)
        self.assertEqual(result["calendarRelevantEvents"],1)
        reader.assert_called_once_with("application/pdf",PDF)
        self.assertNotIn("press.pdf",repr(result))

    def test_later_embargo_discards_prior_results(self):
        msg=message(CONCERT)
        attach(msg,PDF,"application/pdf","press.pdf")
        attach(msg,PNG,"image/png","poster.png")
        reader=Mock(side_effect=["Concert punk 2027-05-01","Concert sous embargo 2027-05-01"])
        result=self.inspect(msg,reader=reader)
        self.assertEqual(result["quarantineReason"],"restricted_notice")
        self.assertEqual(result["documentHints"],0)
        self.assertEqual(result["structuredCandidates"],0)
        self.assertEqual(result["attachmentsAnalyzed"],0)
        self.assertEqual(reader.call_count,2)

    def test_filename_or_signature_failure_before_any_native_parser(self):
        for data,mime,name,reason in (
            (PDF,"application/pdf","embargo.pdf","restricted_notice"),
            (PNG,"application/pdf","fake.pdf","document_signature_or_size"),
            (b"PK","application/zip","bundle.zip","unsupported_attachment"),
        ):
            with self.subTest(reason=reason):
                msg=message()
                attach(msg,PDF,"application/pdf","press.pdf")
                attach(msg,data,mime,name)
                reader=Mock()
                result=self.inspect(msg,reader=reader)
                self.assertEqual(result["quarantineReason"],reason)
                reader.assert_not_called()

    def test_body_restrictions_and_auto_reply_before_document_processing(self):
        for text,subject,expected in (
            ("Sous embargo","Annonce","quarantined"),
            ("Concert punk 2027-05-01","Réponse automatique","ignored"),
            ("Atelier enfants date de naissance","Annonce","quarantined"),
        ):
            msg=message(text,subject)
            attach(msg,PDF,"application/pdf","press.pdf")
            reader=Mock()
            result=self.inspect(msg,reader=reader)
            self.assertEqual(result["classification"],expected)
            reader.assert_not_called()

    def test_malformed_transfer_encoding_and_duplicate_headers(self):
        msg=message()
        attach(msg,PDF,"application/pdf","press.pdf")
        part=list(msg.iter_attachments())[0]
        part.set_payload("%%%INVALID%%%")
        reader=Mock()
        self.assertEqual(self.inspect(msg,reader=reader)["quarantineReason"],"attachment_encoding")
        reader.assert_not_called()
        raw=b"Content-Type: text/plain\r\nContent-Type: text/html\r\n\r\nBonjour"
        self.assertEqual(self.inspect(raw)["quarantineReason"],"malformed_mime")

    def test_budgets_before_native_work(self):
        msg=message()
        for i in range(pipeline.MAX_ATTACHMENTS+1):
            attach(msg,PDF,"application/pdf",f"press{i}.pdf")
        reader=Mock()
        self.assertEqual(self.inspect(msg,reader=reader)["quarantineReason"],"attachment_limit")
        reader.assert_not_called()
        self.assertEqual(self.inspect(b"x"*(pipeline.MAX_BYTES+1))["quarantineReason"],"message_size")

    def test_calendar_restrictions_and_parser_error_hide_partial_data(self):
        msg=message()
        attach(msg,PDF,"application/pdf","press.pdf")
        attach(msg,calendar_fixture(event(extra=("STATUS:CANCELLED",))),"text/calendar","dates.ics")
        result=self.inspect(msg)
        self.assertEqual(result["quarantineReason"],"event_change_unverified")
        self.assertEqual(result["documentHints"],0)
        msg=message()
        attach(msg,PDF,"application/pdf","press.pdf")
        result=self.inspect(msg,reader=Mock(side_effect=RuntimeError("private secret")))
        self.assertEqual(result["quarantineReason"],"document_worker_held")
        self.assertNotIn("private secret",repr(result))

    def test_no_cross_application_or_mime_alternative_name_association(self):
        msg=message(CONCERT)
        msg.add_alternative("<p>Conte enfants 2027-05-01</p>",subtype="html")
        result=self.inspect(msg,PO)
        self.assertEqual(result["classification"],"quarantined")
        self.assertEqual(result["structuredCandidates"],0)
        self.assertEqual(result["textHints"],0)
