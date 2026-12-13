"""Synthetic French announcements: strict extraction, no invented fields."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import ondes_mail_announcement_sentences as sentences
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_fixture_cycle as cycle
from test_ondes_mail_go_bridge import raw_mail
from test_ondes_mail_organizers import GO, PO, KEY, ORG, entry, evidence
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest

CONCERT="Concert de « Fixture Alpha ; Fixture Beta » le 1er mai 2027 à 20h à « Salle fictive A » (Ville fictive A)."
FESTIVAL="Le festival « Festival fictif » aura lieu du 1er juin 2027 au 3 juin 2027 à « Parc fictif » (Ville fictive B)."
OUTING="Le conte jeunesse « Conte fictif » aura lieu le 4 avril 2027 à 10h à « Médiathèque fictive » (Ville fictive), 3 à 8 ans."


class SentenceTests(unittest.TestCase):
    def parse(self,text,app=GO):
        result=sentences.analyze(text,app)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["eventIdentityVerified"])
        self.assertFalse(result["senderAuthenticated"])
        self.assertFalse(result["publicUseVerified"])
        return result

    def test_explicit_concert_fields(self):
        result=self.parse(CONCERT)
        self.assertEqual(result["classification"],"structured_research")
        row=result["events"][0]
        self.assertEqual(row["artists"],["Fixture Alpha","Fixture Beta"])
        self.assertEqual(row["date"],"2027-05-01")
        self.assertEqual(row["time"],"20:00")
        self.assertEqual(row["venue"],"Salle fictive A")
        self.assertNotIn("address",row)
        self.assertNotIn("priceCents",row)

    def test_explicit_festival_span_no_invented_lineup(self):
        row=self.parse(FESTIVAL)["events"][0]
        self.assertEqual((row["date"],row["endDate"]),("2027-06-01","2027-06-03"))
        self.assertEqual(row["kind"],"festival")
        self.assertNotIn("artists",row)
        self.assertNotIn("time",row)

    def test_outing_audience_and_scope(self):
        row=self.parse(OUTING,PO)["events"][0]
        self.assertEqual(row["ageYears"],{"minimumYears":3,"maximumYears":8})
        self.assertEqual(row["title"],"Conte fictif")
        self.assertEqual(self.parse(OUTING,GO)["events"],[])
        self.assertEqual(self.parse(CONCERT,PO)["events"],[])

    def test_multiple_paragraphs_and_exact_duplicates(self):
        result=self.parse(CONCERT+"\n\n"+FESTIVAL+"\n\n"+CONCERT)
        self.assertEqual(len(result["events"]),2)
        self.assertEqual(result["duplicateBlocks"],1)

    def test_incomplete_or_unrecognized_prose_never_partially_extracted(self):
        for text in (CONCERT+"\n\nAutre date à confirmer.",
                     CONCERT.replace("2027",""),
                     CONCERT.replace(" (Ville fictive A)",""),
                     CONCERT.replace("« Salle fictive A »","Salle fictive A"),
                     CONCERT+"\nBilletterie bientôt.",
                     "Bonjour, un concert est prévu le 1er mai 2027."):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text)["events"],[])

    def test_invalid_date_range_and_restricted_fields(self):
        self.assertEqual(self.parse(FESTIVAL.replace("3 juin","30 mai"))["classification"],"quarantined")
        for text in (CONCERT+" sous embargo",CONCERT+" annulé",
                     CONCERT.replace("Fixture Alpha","press@example.invalid"),
                     CONCERT+" date de naissance 2020-05-01"):
            self.assertEqual(self.parse(text)["classification"],"quarantined")
            self.assertEqual(self.parse(text)["events"],[])
        self.assertEqual(self.parse(CONCERT.replace("Fixture Alpha","https://example.invalid/x"))["events"],[])

    def test_mime_aggregate_uses_same_parser_and_no_private_names(self):
        result=pipeline.analyze(raw_mail(CONCERT+"\n\n"+FESTIVAL),GO,KEY)
        self.assertEqual(result["structuredCandidates"],2)
        self.assertEqual(result["classification"],"private_review")
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertEqual(pipeline.analyze(raw_mail(CONCERT,subject="Sous embargo"),GO,KEY)["classification"],"quarantined")

    def test_no_sentence_join_with_html_or_documents(self):
        from email.message import EmailMessage
        msg=EmailMessage()
        msg["From"]="press@example.invalid"
        msg["Subject"]="Annonce fictive"
        msg.set_content(CONCERT)
        msg.add_alternative("<p>"+CONCERT+"</p>",subtype="html")
        self.assertEqual(pipeline.analyze(msg.as_bytes(),GO,KEY)["structuredCandidates"],0)
        result=pipeline.analyze(raw_mail(CONCERT,attachment=True),GO,KEY,
                                document_reader=lambda *_:"Concert metal 2027-05-01")
        self.assertEqual(result["structuredCandidates"],0)

    def test_bound_fixture_cycle_creates_one_reference_per_explicit_sentence(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"go.sqlite"
            db=collector.open_state(path,GO,KEY)
            try:
                org.initialize(db,GO,KEY)
                org.record(db,GO,KEY,entry("register",app=GO,organization=ORG))
                org.record(db,GO,KEY,entry("verify_identity",app=GO,evidence=evidence()))
                cycle.initialize(db,GO,KEY)
            finally:
                db.close()
            with patch("socket.create_connection",side_effect=AssertionError):
                result=cycle.run(path,GO,KEY,epoch=8,messages={1:raw_mail(CONCERT+"\n\n"+FESTIVAL)},
                                 now=NOW,bootstrap="history",attest_fixture=attest)
            self.assertEqual(result["status"],"simulated")
            self.assertEqual(result["report"]["referrals"]["pendingByMotor"],{"concerts":1,"festivals":1})
