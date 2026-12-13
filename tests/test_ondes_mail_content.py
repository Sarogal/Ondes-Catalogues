"""Synthetic-only text/HTML and quarantine regression cases."""
from email.message import EmailMessage
import unittest
from unittest.mock import patch
from scripts import ondes_mail_collector as mail
from scripts import ondes_mail_content as content

KEY=b"x"*32
GO="grossesondes"
PO="ptitesondes"


def fixture(text, *, subject="Annonce", html=None, headers=None, attachment=None):
    msg=EmailMessage()
    msg["From"]="Fixture <fiction@example.invalid>"
    msg["Subject"]=subject
    for name,value in (headers or {}).items():
        msg[name]=value
    msg.set_content(text)
    if html is not None:
        msg.add_alternative(html,subtype="html")
    if attachment:
        mime,name=attachment
        maintype,subtype=mime.split("/")
        msg.add_attachment(b"fictional payload",maintype=maintype,
                           subtype=subtype,filename=name)
    return msg.as_bytes()


class MailContentTests(unittest.TestCase):
    def inspect(self, raw, app=GO):
        result=mail.inspect(raw,app,KEY)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["publicUseVerified"])
        self.assertFalse(result["senderAuthenticated"])
        self.assertNotIn("fiction@example.invalid",repr(result))
        return result

    def test_french_tour_dates_and_times_are_unpaired_hints(self):
        hint=self.inspect(fixture("Concert métal : 1er mai 2027 à 20h, "
                                  "14 juin 2027 à 21h30, 2027-06-15."))
        self.assertEqual(hint["classification"],"discovery_hint")
        self.assertEqual(hint["dates"],["2027-05-01","2027-06-14","2027-06-15"])
        self.assertEqual(hint["times"],["20:00","21:30"])
        self.assertEqual(hint["notice"],"announcement_hint")

    def test_visible_html_only_no_network_no_hidden_discovery(self):
        raw=fixture("Bonjour",html='<html><head><title>Concert 2027-01-01</title></head>'
                    '<body><script>Concert 2027-01-02</script>'
                    '<div hidden>Concert 2027-01-03</div>'
                    '<div style="display:none">Concert 2027-01-04</div>'
                    '<img src="https://example.invalid/private-token">'
                    '<p>Concert punk 4 avril 2027 à 19h</p></body></html>')
        with patch("socket.create_connection",side_effect=AssertionError("network forbidden")):
            hint=self.inspect(raw)
        self.assertEqual(hint["dates"],["2027-04-04"])
        self.assertEqual(hint["times"],["19:00"])
        self.assertNotIn("private-token",repr(hint))
        self.assertEqual(self.inspect(raw,PO)["classification"],"unclassified")

    def test_restricted_alternative_and_child_privacy_hold_all_fields(self):
        for raw,app,reason in (
            (fixture("Concert 2027-04-01",html="<p>Confidentiel sous embargo</p>"),GO,"restricted_notice"),
            (fixture("Atelier enfants 2027-04-01, date de naissance : 2020-03-01"),PO,"child_privacy_risk"),
            (fixture("Concert 2027-04-01",subject="Ne pas diffuser"),GO,"restricted_notice"),
        ):
            with self.subTest(reason=reason):
                hint=self.inspect(raw,app)
                self.assertEqual(hint["classification"],"quarantined")
                self.assertEqual(hint["quarantineReason"],reason)
                self.assertEqual(hint["dates"],[])
                self.assertEqual(hint["times"],[])
                self.assertIsNone(hint["senderFingerprint"])

    def test_unverified_changes_and_threads_do_not_update_events(self):
        for raw,reason in (
            (fixture("Concert annulé 2027-04-01"),"event_change_unverified"),
            (fixture("Concert reporté 2027-04-01"),"event_change_unverified"),
            (fixture("Concert 2027-04-01",subject="Re: annonce"),"conversation_thread"),
        ):
            hint=self.inspect(raw)
            self.assertEqual(hint["quarantineReason"],reason)
            self.assertEqual(hint["dates"],[])

    def test_automatic_reply_spam_and_irrelevant(self):
        for header in ({"Auto-Submitted":"auto-replied"},{"X-Spam-Flag":"YES"}):
            self.assertEqual(self.inspect(fixture("Concert 2027-04-01",
                              headers=header))["classification"],"ignored")
        self.assertEqual(self.inspect(fixture("Rendez-vous 2027-04-01"))["classification"],"unclassified")

    def test_attachments_inventory_without_decoding_or_execution(self):
        for mime,name,kind in (("application/pdf","press.pdf","pdf"),
                              ("image/webp","poster.webp","image"),
                              ("text/calendar","dates.ics","ics")):
            hint=self.inspect(fixture("Concert 2027-04-01",attachment=(mime,name)))
            self.assertEqual(hint["classification"],"attachment_review")
            self.assertEqual(hint["documentKinds"],[kind])
            self.assertEqual(hint["dates"],[])
        for mime,name in (("application/zip","archive.zip"),("application/pdf","pretend.exe"),
                          ("application/octet-stream","unknown.bin")):
            hint=self.inspect(fixture("Concert 2027-04-01",attachment=(mime,name)))
            self.assertEqual(hint["quarantineReason"],"unsupported_attachment")
            self.assertEqual(hint["dates"],[])

    def test_invalid_date_and_excessive_depth_or_dates(self):
        self.assertEqual(self.inspect(fixture("Concert 2027-02-30"))["dates"],[])
        deep="<div>"*70+"Concert 2027-04-01"+"</div>"*70
        self.assertEqual(self.inspect(fixture("Bonjour",html=deep))["classification"],"quarantined")
        text="Concert "+" ".join(f"2027-05-{day:02d}" for day in range(1,23))
        self.assertEqual(self.inspect(fixture(text))["quarantineReason"],"content_limit")

    def test_ticketing_hint_not_event_confirmation(self):
        result=self.inspect(fixture("Ouverture de la billetterie du concert 2027-04-01"))
        self.assertEqual(result["notice"],"ticketing_hint")
        self.assertFalse(result["publicUseVerified"])

    def test_mime_limit_and_no_cross_part_date_inference(self):
        self.assertEqual(self.inspect(fixture("Concert",html="<p>2027-04-01</p>"))["dates"],[])
        msg=EmailMessage()
        msg["From"]="fixture@example.invalid"
        msg.make_mixed()
        for i in range(content.MAX_PARTS):
            part=EmailMessage()
            part.set_content("Bonjour")
            msg.attach(part)
        self.assertEqual(self.inspect(msg.as_bytes())["quarantineReason"],"mime_limit")
