"""Synthetic-only evidence/revision rehearsal; no native tools or live mail."""
from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_evidence as evidence
from test_ondes_mail_calendar import fixture, event
from test_ondes_mail_organizers import ORG, SENDER, GO, PO, KEY, entry, evidence as identity_proof
from test_ondes_mail_provenance import NOW, receipt, signed


def mail(*events,sender=SENDER,subject="Calendrier fictif",extra_document=False):
    msg=EmailMessage()
    msg["From"]=sender
    msg["Subject"]=subject
    msg.set_content("Programmation fictive")
    msg.add_attachment(fixture(*events),maintype="text",subtype="calendar",
                       filename="dates.ics")
    if extra_document:
        msg.add_attachment(b"%PDF-1.7\nsynthetic-only",maintype="application",
                           subtype="pdf",filename="press.pdf")
    return msg.as_bytes()


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"go.sqlite"
        self.db=collector.open_state(self.path,GO,KEY)
        self.addCleanup(self.db.close)
        org.initialize(self.db,GO,KEY)
        org.record(self.db,GO,KEY,entry("register",organization=ORG))
        org.record(self.db,GO,KEY,entry("verify_identity",evidence=identity_proof()))
        evidence.initialize(self.db,GO,KEY)

    def check(self,raw,*,sender=SENDER,db=None,attested=True,app=GO):
        value=receipt(raw,fromAddress=sender) if attested else None
        result=evidence.record_calendar_mail(db or self.db,app,KEY,raw,now=NOW,
            attestation=value,verify_attestation=signed(value) if attested else None)
        for flag in ("senderAuthenticated","publicUseVerified","publicationAllowed"):
            self.assertFalse(result[flag])
        self.assertTrue(result["simulationOnly"])
        self.assertNotIn("example.invalid",repr(result))
        return result

    def counts(self):
        return tuple(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0]
                     for table in ("mail_evidence_receipts","mail_evidence_revisions"))

    def test_exact_receipt_duplicate_after_reopen(self):
        raw=mail(event())
        self.assertEqual(self.check(raw)["newIdentities"],1)
        other=collector.open_state(self.path,GO,KEY)
        try:
            self.assertEqual(self.check(raw,db=other)["duplicateReceipts"],1)
        finally:
            other.close()
        self.assertEqual(self.counts(),(1,1))
        state=str(self.db.execute("SELECT * FROM mail_evidence_receipts").fetchall())+str(
            self.db.execute("SELECT * FROM mail_evidence_revisions").fetchall())
        for secret in ("example.invalid","Concert punk","2027-05-01","Fixture Promoter"):
            self.assertNotIn(secret,state)

    def test_higher_same_and_stale_sequence(self):
        self.check(mail(event()))
        same=mail(event(),subject="Rappel fictif")
        self.assertEqual(self.check(same)["sameRevisions"],1)
        updated=mail(event(start="DTSTART:20270503T180000Z",extra=("SEQUENCE:2",)))
        self.assertEqual(self.check(updated)["higherRevisions"],1)
        stale=mail(event(extra=("SEQUENCE:1",)))
        self.assertEqual(self.check(stale)["reason"],"stale_revision")
        self.assertEqual(self.counts(),(3,1))
        self.assertEqual(self.db.execute("SELECT sequence FROM mail_evidence_revisions").fetchone()[0],2)

    def test_equal_sequence_changed_substantive_fields_held_atomically(self):
        self.check(mail(event(extra=("LOCATION:Fixture A",))))
        for changed in (event(summary="Concert metal",extra=("LOCATION:Fixture A",)),
                        event(extra=("LOCATION:Fixture B",)),
                        event(start="DTSTART:20270502T180000Z",extra=("LOCATION:Fixture A",))):
            raw=mail(event(uid="new@example.invalid"),changed)
            result=self.check(raw)
            self.assertEqual(result["reason"],"conflicting_revision")
            self.assertEqual(result["newIdentities"],0)
            self.assertEqual(self.counts(),(1,1))

    def test_same_uid_different_organizers_are_independent(self):
        self.check(mail(event()))
        rival={**ORG,"id":"fixture-other","name":"Fixture Other",
               "addresses":["second@scene.example.invalid"]}
        org.record(self.db,GO,KEY,entry("register",organization=rival,oid=rival["id"]))
        org.record(self.db,GO,KEY,entry("verify_identity",oid=rival["id"],
                                        evidence=identity_proof()))
        sender=rival["addresses"][0]
        result=self.check(mail(event(start="DTSTART:20270505T180000Z"),sender=sender),
                          sender=sender)
        self.assertEqual(result["newIdentities"],1)
        self.assertEqual(self.counts(),(2,2))

    def test_unattested_revoked_and_cross_application_never_write(self):
        raw=mail(event())
        self.assertEqual(self.check(raw,attested=False)["reason"],"provenance_held")
        self.assertEqual(self.check(raw,app=PO)["reason"],"provenance_held")
        org.record(self.db,GO,KEY,entry("revoke"))
        self.assertEqual(self.check(raw)["reason"],"provenance_held")
        self.assertEqual(self.counts(),(0,0))

    def test_revocation_between_verification_and_write(self):
        raw=mail(event())
        value=receipt(raw)
        def verify(data):
            if signed(value)(data):
                org.record(self.db,GO,KEY,entry("revoke"))
                return True
            return False
        result=evidence.record_calendar_mail(self.db,GO,KEY,raw,now=NOW,
            attestation=value,verify_attestation=verify)
        self.assertEqual(result["reason"],"organizer_held")
        self.assertEqual(self.counts(),(0,0))

    def test_mixed_or_restricted_message_does_not_invoke_native_parser(self):
        with patch.object(evidence.pipeline.documents,"analyze") as native:
            self.assertEqual(self.check(mail(event(),extra_document=True))["reason"],
                             "calendar_only_required")
            self.assertEqual(self.check(mail(event(),subject="Sous embargo"))["reason"],
                             "message_held")
            native.assert_not_called()
        self.assertEqual(self.counts(),(0,0))

    def test_receipt_or_revision_tampering_held(self):
        raw=mail(event())
        self.check(raw)
        self.db.execute("UPDATE mail_evidence_receipts SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(self.check(raw)["reason"],"evidence_integrity")
        self.assertEqual(self.check(mail(event(extra=("SEQUENCE:1",))))["reason"],
                         "evidence_integrity")
        self.assertEqual(self.counts(),(1,1))

    def test_limit_no_partial_recording(self):
        with patch.object(evidence,"MAX_REVISIONS",1):
            result=self.check(mail(event(),event(uid="second@example.invalid")))
        self.assertEqual(result["reason"],"evidence_limit")
        self.assertEqual(self.counts(),(0,0))
