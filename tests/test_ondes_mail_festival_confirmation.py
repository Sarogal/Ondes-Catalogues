"""Anonymized spontaneous festival confirmation, no real mail or image OCR."""
import copy
from email.message import EmailMessage
import unittest
from unittest.mock import patch

from scripts import ondes_mail_festival_confirmation as audit

GO="grossesondes"
BODY=("Bonjour.\n\nJe vous contacte car sur votre site j'ai vu notre festival mentionné. "
      "Je vous confirme que notre 3 ème édition aura lieu le samedi 22 mai 2027 a St Exemple.\n\n"
      "Vous trouverez notre affiche pour mettre à jour votre site.\n\nMerci.\nPrésident")
CAT={"festivals":[{"name":"Fixture Metal Night — Acte III","city":"Saint-Exemple",
                  "startDate":"2027-05-22","endDate":"2027-05-22",
                  "lineup":["Fixture Alpha"],"venue":"Salle fictive"}]}


def mail(body=BODY,subject="Confirmation Fixture Metal Night",image=True):
    message=EmailMessage()
    message["From"]="fixture@example.invalid"
    message["Subject"]=subject
    message.set_content(body)
    if image:
        # Only the JPEG signature is examined by this profile.
        message.add_attachment(b"\xff\xd8\xfffixture",maintype="image",subtype="jpeg",
                               filename="affiche.jpg")
    return message.as_bytes()


class FestivalConfirmationTests(unittest.TestCase):
    def test_partial_confirmation_and_catalogue_concordance(self):
        before=copy.deepcopy(CAT)
        raw=mail()
        with patch.object(audit.documents,"isolated_text",side_effect=AssertionError):
            fields=audit.parse(raw,GO)
            r=audit.preview(raw,GO,CAT)
        self.assertEqual(fields,{"title":"Fixture Metal Night","edition":3,
                                "date":"2027-05-22","city":"St Exemple","imageCount":1})
        self.assertEqual(r["identityOutcome"],"matching_date_and_edition_hint",r)
        self.assertEqual(r["status"],"simulated")
        self.assertEqual(CAT,before)
        self.assertNotIn("Fixture Metal Night",repr(r))
        for flag in ("imageAnalyzed","venueInferred","lineupInferred","publicationAllowed",
                     "mutationAllowed","senderAuthenticated","receiptVerified"):
            self.assertFalse(r[flag])

    def test_identity_conflicts_never_mutate(self):
        for field,value,outcome in (
            ("startDate","2027-05-29","date_conflict"),
            ("name","Fixture Metal Night — Acte IV","edition_conflict"),
            ("city","Autre ville","identity_unresolved")):
            cat=copy.deepcopy(CAT)
            cat["festivals"][0][field]=value
            self.assertEqual(audit.preview(mail(),GO,cat)["identityOutcome"],outcome)
        cat={"festivals":CAT["festivals"]*2}
        self.assertEqual(audit.preview(mail(),GO,cat)["identityOutcome"],"identity_ambiguous")

    def test_forward_privacy_wrong_day_or_scope_held(self):
        cases=[mail(subject="Fw: Confirmation Fixture Metal Night"),
               mail(body=BODY+"\n\nSous embargo"),
               mail(body=BODY.replace("samedi","dimanche")),
               mail(body=BODY+"\n\nAutre date : 23 mai 2027"),
               mail(body=BODY.replace("notre festival","un festival")),
               mail(body=BODY.replace("Je vous confirme","Je ne vous confirme"))]
        for raw in cases:
            r=audit.preview(raw,GO,CAT)
            self.assertEqual((r["status"],r["confirmationHints"]),("held",0),r)
        self.assertEqual(audit.preview(mail(),"ptitesondes",CAT)["status"],"held")

    def test_no_attachment_is_still_only_a_date_hint(self):
        r=audit.preview(mail(image=False),GO,CAT)
        self.assertEqual((r["status"],r["imageCount"]),("simulated",0))
        self.assertFalse(r["publicUseVerified"])
        self.assertTrue(r["independentEventVerificationRequired"])
