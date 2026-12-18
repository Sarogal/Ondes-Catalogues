"""Synthetic-only private referral contract tests."""
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_lifecycle as life
from test_ondes_mail_collector import Fake
from test_ondes_mail_organizers import ORG, GO, PO, KEY, entry, evidence
from test_ondes_mail_provenance import NOW, receipt, signed
from test_ondes_mail_event_blocks import CONCERT, FESTIVAL, OUTING, PLACE
from test_ondes_mail_go_bridge import raw_mail

STAMP=int(NOW.timestamp())
PO_KEY=b"p"*32


class ReferralTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.db=self.setup_account(GO,KEY)

    def setup_account(self,app,key):
        db=collector.open_state(self.root/(app+".sqlite"),app,key)
        self.addCleanup(db.close)
        org.initialize(db,app,key)
        row=ORG if app==GO else {**ORG,"organizationType":"library"}
        org.record(db,app,key,entry("register",app=app,organization=row))
        org.record(db,app,key,entry("verify_identity",app=app,evidence=evidence()))
        referrals.initialize(db,app,key)
        return db

    def scan(self,raw,*,db=None,app=GO,key=KEY,epoch=8,uid=1,now=NOW):
        return collector.collect(Fake(epoch,{uid:raw}),db or self.db,app,key,
            bootstrap="history",observed_at=int(now.timestamp()))

    def enqueue(self,raw,*,db=None,app=GO,key=KEY,attested=True,now=NOW):
        value=receipt(raw,app=app,messageFingerprint=collector.fingerprint(key,app,b"message",raw),
                      checkedAt=now.strftime("%Y-%m-%dT%H:%M:%SZ")) if attested else None
        result=referrals.enqueue(raw,db or self.db,app,key,now=now,attestation=value,
                                 verify_attestation=signed(value) if attested else None)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified"):
            self.assertFalse(result[flag])
        self.assertTrue(result["simulationOnly"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("example.invalid",repr(result))
        return result

    def count(self,db=None):
        return (db or self.db).execute("SELECT count(*) FROM mail_referrals").fetchone()[0]

    def test_go_routes_and_minimized_persisted_contract(self):
        raw=raw_mail(CONCERT+"\n\n"+FESTIVAL)
        self.scan(raw)
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.enqueue(raw)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["routes"],{"concerts":1,"festivals":1})
        self.assertEqual(result["enqueued"],2)
        stored=repr(self.db.execute("SELECT * FROM mail_referrals").fetchall())
        for forbidden in ("Fixture Alpha","Ville fictive","2027-05-01",
                          "example.invalid","press@", "15,50"):
            self.assertNotIn(forbidden,stored)
        audit=referrals.audit(self.db,GO,KEY,now=NOW)
        self.assertEqual(audit["pending"],2)
        self.assertEqual(audit["routes"],result["routes"])

    def test_po_routes_and_application_boundaries(self):
        db=self.setup_account(PO,PO_KEY)
        raw=raw_mail(OUTING+"\n\n"+PLACE)
        self.scan(raw,db=db,app=PO,key=PO_KEY)
        result=self.enqueue(raw,db=db,app=PO,key=PO_KEY)
        self.assertEqual(result["routes"],{"sorties":1,"lieux":1})
        self.assertEqual(self.count(),0)
        self.assertEqual(self.count(db),2)
        self.assertEqual(referrals.audit(db,GO,KEY,now=NOW)["status"],"held")
        self.assertEqual(self.enqueue(raw,db=db)["status"],"held")

    def test_requires_existing_receipt_and_fresh_provenance(self):
        raw=raw_mail(CONCERT)
        self.assertEqual(self.enqueue(raw)["reason"],"receipt_unavailable")
        self.scan(raw)
        self.assertEqual(self.enqueue(raw,attested=False)["reason"],"provenance_held")
        self.assertEqual(self.count(),0)

    def test_duplicate_claim_and_new_reference_does_not_inflate(self):
        raw=raw_mail(CONCERT)
        self.scan(raw)
        self.enqueue(raw)
        self.assertEqual(self.enqueue(raw)["duplicates"],1)
        reminder=raw_mail(CONCERT,subject="Rappel fictif")
        self.scan(reminder,uid=2)
        result=self.enqueue(reminder)
        self.assertEqual(result["duplicates"],1)
        self.assertEqual(result["enqueued"],0)
        self.assertEqual(result["refreshed"],0)
        self.assertEqual(self.count(),1)

    def test_epoch_recovery_refreshes_exact_claim_only(self):
        raw=raw_mail(CONCERT)
        self.scan(raw)
        self.enqueue(raw)
        self.scan(raw,epoch=9,uid=3)
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=NOW)["unavailable"],1)
        result=self.enqueue(raw)
        self.assertEqual(result["refreshed"],1)
        self.assertEqual(result["enqueued"],0)
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=NOW)["pending"],1)

    def test_revocation_removes_pending_without_releasing(self):
        raw=raw_mail(CONCERT)
        self.scan(raw)
        self.enqueue(raw)
        org.record(self.db,GO,KEY,entry("revoke"))
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=NOW)["revokedOrUnknown"],1)
        self.assertEqual(self.enqueue(raw)["reason"],"provenance_held")
        self.assertEqual(self.count(),1)

    def test_expired_reference_purge_keeps_collector_observation(self):
        raw=raw_mail(CONCERT)
        self.scan(raw)
        self.enqueue(raw)
        later=NOW+dt.timedelta(seconds=life.RETENTION_SECONDS)
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=later)["expired"],1)
        self.assertEqual(referrals.purge(self.db,GO,KEY,now=later)["expiredReferencesRemoved"],1)
        self.assertEqual(self.count(),0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM observations").fetchone()[0],1)

    def test_integrity_failure_and_batch_capacity_rollback(self):
        raw=raw_mail(CONCERT+"\n\n"+FESTIVAL)
        self.scan(raw)
        with patch.object(referrals,"MAX_PENDING",1):
            self.assertEqual(self.enqueue(raw)["reason"],"referral_limit")
        self.assertEqual(self.count(),0)
        self.enqueue(raw)
        self.db.execute("UPDATE mail_referrals SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=NOW)["status"],"held")
        self.assertEqual(self.enqueue(raw)["reason"],"referral_integrity")

    def test_restricted_message_and_attachments_never_queued(self):
        for uid,raw in enumerate((raw_mail(CONCERT,subject="Sous embargo"),
                                 raw_mail(CONCERT,attachment=True)),1):
            self.scan(raw,uid=uid)
            self.assertEqual(self.enqueue(raw)["status"],"held")
        self.assertEqual(self.count(),0)
