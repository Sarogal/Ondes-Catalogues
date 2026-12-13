"""Offline rotating sweep: real SQLite, simulated worker, no real mail."""
import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_sweep as sweep
from scripts import ondes_mail_spreadsheet_admission as admission
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_spreadsheet_office_audit as office
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from tests.test_ondes_mail_spreadsheet_proofs import mail,NOW
from test_ondes_mail_organizers import GO,KEY
import test_ondes_mail_referral_consumer as fixtures


def emulate(mode,data):
    return worker.encode(worker.research(mode,data))


class SpreadsheetSweepTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db
        self.path=self.case.root/(GO+".sqlite")
        self.messages={i:mail(office.csv_bytes(office.ANNUAL[GO]),subject="Fixture "+str(i))
                       for i in (1,2)}
        collector.collect(fixture.FixtureSource(8,self.messages),self.db,GO,KEY,
                          bootstrap="history",observed_at=int(NOW.timestamp()))
        sweep.initialize(self.db,GO,KEY)

    def invoke(self,epoch=8):
        r=sweep.run(self.path,GO,KEY,epoch=epoch,messages=self.messages,
                    now=NOW,today=fixtures.TODAY,snapshots=self.case.go)
        self.assertFalse(r["publicationAllowed"])
        self.assertFalse(r["receiptVerified"])
        self.assertEqual(r["productionWrites"],0)
        return r

    def cursor(self):
        return sweep.load(self.db,GO,KEY)[1]

    def count(self):
        return self.db.execute("SELECT count(*) FROM fixture_spreadsheet_proofs").fetchone()[0]

    def test_rotation_and_idempotent_revisit(self):
        with patch.object(admission,"MAX_SCAN",1), \
                patch.object(admission.documents,"sandbox_output",side_effect=emulate):
            a=self.invoke()
            self.assertEqual(self.cursor()["afterUid"],1)
            b=self.invoke()
            self.assertEqual(self.cursor()["afterUid"],2)
            c=self.invoke()
            self.assertEqual(self.cursor()["afterUid"],0)
            d=self.invoke()
        self.assertEqual([x["status"] for x in (a,b,c,d)],["simulated"]*4)
        self.assertTrue(c["wrapped"])
        self.assertIsNone(c["qualification"])
        self.assertEqual(a["qualification"]["diagnosed"],72)
        self.assertEqual(b["qualification"]["newBatches"],1)
        self.assertEqual(d["qualification"]["duplicateBatches"],1)
        self.assertEqual(self.count(),2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts WHERE status='quarantined'").fetchone()[0],2)

    def test_failure_after_proof_commit_replays_page(self):
        with patch.object(admission,"MAX_SCAN",1), \
                patch.object(admission.documents,"sandbox_output",side_effect=emulate):
            with patch.object(sweep,"checkpoint",side_effect=RuntimeError):
                r=self.invoke()
            self.assertEqual((r["status"],r["stage"],r["checkpointCommitted"]),
                             ("partial","checkpoint",False))
            self.assertEqual(self.cursor()["afterUid"],0)
            self.assertEqual(self.count(),1)
            r=self.invoke()
        self.assertEqual(r["qualification"]["duplicateBatches"],1)
        self.assertEqual(self.cursor()["afterUid"],1)
        self.assertEqual(self.count(),1)

    def test_worker_failure_and_tampered_checkpoint_hold(self):
        with patch.object(admission.documents,"sandbox_output",side_effect=ValueError):
            r=self.invoke()
        self.assertEqual(r["status"],"held")
        self.assertFalse(r["checkpointCommitted"])
        self.assertEqual(self.count(),0)
        self.db.execute("UPDATE fixture_spreadsheet_sweep SET tag=?",("0"*64,))
        self.db.commit()
        with patch.object(admission.documents,"sandbox_output") as launch:
            self.assertEqual(self.invoke()["status"],"held")
            launch.assert_not_called()

    def test_epoch_recovery_restarts_selection(self):
        with patch.object(admission,"MAX_SCAN",1), \
                patch.object(admission.documents,"sandbox_output",side_effect=emulate):
            self.invoke()
            collector.collect(fixture.FixtureSource(9,self.messages),self.db,GO,KEY,
                             bootstrap="history",observed_at=int(NOW.timestamp()))
            r=self.invoke(epoch=9)
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual(self.cursor()["epoch"],9)
        self.assertEqual(self.cursor()["afterUid"],1)
        self.assertEqual(r["qualification"]["newBatches"],0)
        self.assertEqual(r["qualification"]["refreshedBatches"],1)
        self.assertEqual(self.count(),1)

    def test_refresh_requires_committed_current_receipt_and_keeps_old_expiry(self):
        from scripts import ondes_mail_spreadsheet_proofs as proof
        with patch.object(admission,"MAX_SCAN",1), \
                patch.object(admission.documents,"sandbox_output",side_effect=emulate):
            self.assertEqual(self.invoke()["status"],"simulated")
            before=self.db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs").fetchone()
            fresh=fixture.FixtureSource(9,self.messages)
            rejected=proof.record(self.db,GO,KEY,fresh,uid=1,mode="discovery",
                                  now=NOW,worker_bound=True,receipt_refresh=True)
            self.assertEqual(rejected["status"],"held")
            self.assertEqual(self.db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs").fetchone(),before)
            collector.collect(fresh,self.db,GO,KEY,bootstrap="history",
                              observed_at=int(NOW.timestamp()))
            self.assertEqual(self.invoke(epoch=9)["qualification"]["refreshedBatches"],1)
            after=self.db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs").fetchone()
            self.assertEqual((after[0],after[3]),(before[0],before[3]))
            self.assertNotEqual(after[1],before[1])
            stale=fixture.FixtureSource(8,self.messages)
            self.assertEqual(proof.replay(self.db,GO,KEY,stale,uid=1,mode="discovery",
                                         now=NOW,worker_bound=True)["status"],"held")
