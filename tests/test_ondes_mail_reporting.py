"""Synthetic-only read-only reporting; no actual motor outcome claims."""
import datetime as dt
from pathlib import Path
import tempfile
import unittest

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_reporting as report
from scripts import ondes_mail_lifecycle as life
from test_ondes_mail_collector import Fake
from test_ondes_mail_organizers import ORG, GO, PO, KEY, entry, evidence
from test_ondes_mail_provenance import NOW, receipt, signed
from test_ondes_mail_event_blocks import CONCERT, FESTIVAL, OUTING, PLACE
from test_ondes_mail_go_bridge import raw_mail

PO_KEY=b"p"*32


class ReportingTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.db=self.account(GO,KEY)

    def account(self,app,key):
        db=collector.open_state(self.root/(app+".sqlite"),app,key)
        self.addCleanup(db.close)
        org.initialize(db,app,key)
        row=ORG if app==GO else {**ORG,"organizationType":"library"}
        org.record(db,app,key,entry("register",app=app,organization=row))
        org.record(db,app,key,entry("verify_identity",app=app,evidence=evidence()))
        referrals.initialize(db,app,key)
        return db

    def scan(self,messages,*,db=None,app=GO,key=KEY,epoch=8,now=NOW):
        return collector.collect(Fake(epoch,messages),db or self.db,app,key,
                                 bootstrap="history",observed_at=int(now.timestamp()))

    def enqueue(self,raw,*,db=None,app=GO,key=KEY):
        value=receipt(raw,app=app,messageFingerprint=collector.fingerprint(key,app,b"message",raw))
        result=referrals.enqueue(raw,db or self.db,app,key,now=NOW,attestation=value,
                                 verify_attestation=signed(value))
        self.assertEqual(result["status"],"simulated")

    def snapshot(self,**kwargs):
        options={"now":NOW,"days":7,**kwargs}
        result=report.snapshot(self.db,GO,KEY,**options)
        self.assertFalse(result["publicationAllowed"])
        self.assertTrue(result["simulationOnly"])
        self.assertFalse(result["motorOutcomesMeasured"])
        self.assertNotIn("example.invalid",repr(result))
        self.assertNotIn("Fixture Alpha",repr(result))
        return result

    def test_receipts_unique_observations_and_duplicates_are_distinct(self):
        raw=raw_mail(CONCERT)
        self.scan({1:raw,2:raw,3:raw_mail("Bonjour"),
                   4:raw_mail(CONCERT,subject="Sous embargo"),
                   5:raw_mail(FESTIVAL,attachment=True)})
        self.enqueue(raw)
        result=self.snapshot()
        self.assertEqual(result["status"],"simulated")
        activity=result["activity"]
        self.assertEqual(activity["retainedReceipts"],5)
        self.assertEqual(activity["uniqueNewObservations"],4)
        self.assertEqual(activity["exactDuplicateReceipts"],1)
        self.assertEqual(activity["observationStatuses"]["quarantined"],1)
        self.assertEqual(activity["messagesAwaitingAttachmentAnalysisAtCollection"],1)
        self.assertEqual(result["reviewQueue"]["pending"],1)
        self.assertEqual(result["referrals"]["pendingByMotor"],{"concerts":1,"festivals":0})

    def test_empty_is_not_measured_publication_or_privacy(self):
        result=self.snapshot()
        self.assertEqual(result["activity"]["retainedReceipts"],0)
        self.assertEqual(result["referrals"]["pending"],0)
        self.assertEqual(result["organizations"]["identified"],1)
        self.assertIsNone(result["organizations"]["authenticatedProfessionalSources"])
        self.assertIsNone(result["attachmentFilesAnalyzed"])
        self.assertIsNone(result["confirmedPrivacyIncidents"])
        for metrics in result["outcomesByMotor"].values():
            self.assertTrue(all(v is None for v in metrics.values()))

    def test_window_excludes_old_and_future_and_boundaries(self):
        self.scan({1:raw_mail("Old")},now=NOW-dt.timedelta(days=7))
        self.scan({2:raw_mail("Recent")},now=NOW-dt.timedelta(days=1))
        self.scan({3:raw_mail("Future")},now=NOW+dt.timedelta(days=1))
        result=self.snapshot()
        self.assertEqual(result["activity"]["retainedReceipts"],1)
        self.assertFalse(result["window"]["completeHistoryGuaranteed"])

    def test_purge_and_rescan_not_lifetime_totals(self):
        raw=raw_mail(CONCERT)
        self.scan({1:raw})
        later=NOW+dt.timedelta(days=30)
        self.assertEqual(life.purge(self.db,GO,KEY,now=int(later.timestamp()))["status"],"completed")
        self.scan({1:raw},epoch=9,now=later)
        result=self.snapshot(now=later,days=30)
        self.assertEqual(result["activity"]["retainedReceipts"],1)
        self.assertEqual(result["activity"]["uniqueNewObservations"],0)
        self.assertEqual(result["activity"]["exactDuplicateReceipts"],1)
        self.assertEqual(result["activity"]["deduplicationTombstones"],1)
        self.assertFalse(result["lifetimeTotalsMeasured"])

    def test_revocation_and_expiry_reflected_in_stock(self):
        raw=raw_mail(CONCERT)
        self.scan({1:raw})
        self.enqueue(raw)
        org.record(self.db,GO,KEY,entry("revoke"))
        result=self.snapshot()
        self.assertEqual(result["organizations"]["revoked"],1)
        self.assertEqual(result["referrals"]["pending"],0)
        self.assertEqual(result["referrals"]["revokedOrUnknown"],1)
        later=NOW+dt.timedelta(days=30)
        self.assertEqual(self.snapshot(now=later)["referrals"]["expired"],1)

    def test_read_only_snapshot_and_invalid_binding(self):
        raw=raw_mail(CONCERT)
        self.scan({1:raw})
        self.enqueue(raw)
        before=self.db.total_changes
        self.db.execute("PRAGMA query_only=ON")
        self.assertEqual(self.snapshot()["status"],"simulated")
        self.assertEqual(self.db.total_changes,before)
        self.assertEqual(report.snapshot(self.db,PO,KEY,now=NOW)["status"],"held")
        self.assertEqual(self.snapshot(days=31)["status"],"held")
        self.assertEqual(self.db.total_changes,before)

    def test_tampered_referral_holds_report_not_zero(self):
        raw=raw_mail(CONCERT)
        self.scan({1:raw})
        self.enqueue(raw)
        self.db.execute("UPDATE mail_referrals SET tag=?",("0"*64,))
        self.db.commit()
        result=self.snapshot()
        self.assertEqual(result["status"],"held")
        self.assertIsNone(result["activity"])
        self.assertIsNone(result["referrals"])

    def test_apps_are_separate_and_missing_is_not_zero(self):
        db=self.account(PO,PO_KEY)
        raw=raw_mail(OUTING+"\n\n"+PLACE)
        self.scan({1:raw},db=db,app=PO,key=PO_KEY)
        self.enqueue(raw,db=db,app=PO,key=PO_KEY)
        result=report.consolidate({GO:(self.db,KEY),PO:(db,PO_KEY)},now=NOW)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["applications"][GO]["referrals"]["pending"],0)
        self.assertEqual(result["applications"][PO]["referrals"]["pendingByMotor"],{"sorties":1,"lieux":1})
        missing=report.consolidate({GO:(self.db,KEY)},now=NOW)
        self.assertEqual(missing["status"],"partial")
        self.assertEqual(missing["applications"][PO]["status"],"unavailable")

    def test_failure_of_one_account_does_not_hide_the_other(self):
        db=self.account(PO,PO_KEY)
        result=report.consolidate({GO:(self.db,KEY),PO:(db,KEY)},now=NOW)
        self.assertEqual(result["status"],"partial")
        self.assertEqual(result["applications"][GO]["status"],"simulated")
        self.assertEqual(result["applications"][PO]["status"],"held")
