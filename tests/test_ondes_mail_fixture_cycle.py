"""End-to-end offline rehearsal; only fictitious organizers and messages."""
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_fixture_cycle as cycle
from test_ondes_mail_organizers import ORG, GO, PO, KEY, entry, evidence
from test_ondes_mail_provenance import NOW, receipt, signed
from test_ondes_mail_event_blocks import CONCERT, FESTIVAL, OUTING, PLACE
from test_ondes_mail_go_bridge import raw_mail
from test_ondes_mail_evidence import mail as calendar_mail
from test_ondes_mail_calendar import event

PO_KEY=b"p"*32


def attest(raw,app,key,now):
    value=receipt(raw,app=app,messageFingerprint=collector.fingerprint(key,app,b"message",raw),
                  checkedAt=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return value,signed(value)


class FixtureCycleTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.path=self.account(GO,KEY)

    def account(self,app,key):
        path=self.root/(app+".sqlite")
        db=collector.open_state(path,app,key)
        try:
            org.initialize(db,app,key)
            row=ORG if app==GO else {**ORG,"organizationType":"library"}
            org.record(db,app,key,entry("register",app=app,organization=row))
            org.record(db,app,key,entry("verify_identity",app=app,evidence=evidence()))
            cycle.initialize(db,app,key)
        finally:
            db.close()
        return path

    def run_cycle(self,messages,*,app=GO,key=KEY,path=None,epoch=8,now=NOW,
                  attestor=attest,reader=None,bootstrap="history"):
        result=cycle.run(path or self.path,app,key,epoch=epoch,messages=messages,
                         now=now,bootstrap=bootstrap,attest_fixture=attestor,
                         document_reader=reader)
        self.assertTrue(result["simulationOnly"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("example.invalid",repr(result))
        self.assertNotIn("Fixture Alpha",repr(result))
        return result

    def query(self,sql):
        db=collector.open_state(self.path,GO,KEY)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def test_collection_referrals_documents_calendar_and_report(self):
        raw=raw_mail(CONCERT+"\n\n"+FESTIVAL)
        messages={1:raw,2:raw,3:raw_mail(CONCERT,subject="Sous embargo"),
                  4:raw_mail(CONCERT,attachment=True),5:calendar_mail(event())}
        reader=Mock(return_value="Concert punk 2027-05-01")
        with patch("socket.create_connection",side_effect=AssertionError):
            first=self.run_cycle(messages,reader=reader)
            self.assertEqual(first["status"],"simulated")
            self.assertEqual(first["collection"]["scanned"],5)
            self.assertEqual(first["collection"]["duplicates"],1)
            self.assertEqual(first["replay"]["newReferrals"],2)
            self.assertEqual(first["replay"]["duplicateReferrals"],2)
            self.assertEqual(first["report"]["referrals"]["pendingByMotor"],
                             {"concerts":1,"festivals":1})
            self.assertEqual(first["report"]["reviewQueue"]["pending"],2)
            reader.assert_not_called()
            second=self.run_cycle(messages,now=NOW+dt.timedelta(hours=1),reader=reader)
        self.assertEqual(second["status"],"simulated")
        self.assertEqual(second["collection"]["scanned"],0)
        self.assertEqual(second["review"]["reviewed"],2)
        self.assertEqual(second["replay"]["documentReviewOnly"],1)
        self.assertEqual(second["replay"]["calendarIdentities"],1)
        self.assertEqual(second["report"]["referrals"]["pending"],2)
        reader.assert_called_once()

    def test_po_cycle_and_go_are_independent(self):
        path=self.account(PO,PO_KEY)
        result=self.run_cycle({1:raw_mail(OUTING+"\n\n"+PLACE)},app=PO,key=PO_KEY,path=path)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["report"]["referrals"]["pendingByMotor"],{"sorties":1,"lieux":1})
        self.assertEqual(self.query("SELECT count(*) FROM mail_referrals"),[(0,)])
        wrong=self.run_cycle({1:raw_mail(OUTING)},app=PO,key=KEY,path=path)
        self.assertEqual(wrong["status"],"held")

    def test_interruption_after_referral_commit_replay_is_idempotent(self):
        messages={1:raw_mail(CONCERT)}
        with patch.object(cycle,"checkpoint",side_effect=RuntimeError("fixture interruption")):
            first=self.run_cycle(messages)
        self.assertEqual(first["status"],"partial")
        self.assertEqual(first["stage"],"replay")
        self.assertIsNone(first["replay"])
        self.assertEqual(self.query("SELECT value FROM meta WHERE name='cursor'"),[("1",)])
        self.assertEqual(self.query("SELECT count(*) FROM mail_referrals"),[(1,)])
        self.assertEqual(self.query("SELECT count(*) FROM fixture_cycle_progress"),[(0,)])
        resumed=self.run_cycle(messages)
        self.assertEqual(resumed["status"],"simulated")
        self.assertEqual(resumed["collection"]["scanned"],0)
        self.assertEqual(resumed["replay"]["newReferrals"],0)
        self.assertEqual(resumed["replay"]["duplicateReferrals"],1)
        self.assertEqual(resumed["report"]["referrals"]["pending"],1)

    def test_missing_provenance_deferred_and_fresh_fixture_attestation_replays(self):
        messages={1:raw_mail(CONCERT)}
        first=self.run_cycle(messages,attestor=lambda *_:(None,None))
        self.assertEqual(first["replay"]["deferred"],1)
        self.assertEqual(first["report"]["referrals"]["pending"],0)
        early=self.run_cycle(messages,now=NOW+dt.timedelta(minutes=59))
        self.assertEqual(early["replay"]["processedReceipts"],0)
        result=self.run_cycle(messages,now=NOW+dt.timedelta(hours=1))
        self.assertEqual(result["replay"]["newReferrals"],1)
        self.assertEqual(result["report"]["referrals"]["pending"],1)

    def test_fingerprint_mismatch_after_collection_never_attests_changed_bytes(self):
        messages={1:raw_mail(CONCERT)}
        first=self.run_cycle(messages,attestor=Mock(side_effect=RuntimeError("fixture")))
        self.assertEqual(first["status"],"partial")
        reader=Mock()
        second=self.run_cycle({1:raw_mail(FESTIVAL)},attestor=reader)
        self.assertEqual(second["replay"]["held"],1)
        self.assertEqual(second["report"]["referrals"]["pending"],0)
        reader.assert_not_called()

    def test_bounded_replay_progresses_through_retained_receipts(self):
        messages={i:raw_mail(CONCERT,subject=f"Annonce fictive {i}") for i in range(1,6)}
        with patch.object(cycle,"MAX_WORK",2):
            reports=[self.run_cycle(messages) for _ in range(3)]
        self.assertEqual([r["replay"]["processedReceipts"] for r in reports],[2,2,1])
        self.assertEqual([r["collection"]["scanned"] for r in reports],[5,0,0])
        self.assertEqual(reports[-1]["report"]["referrals"]["pending"],1)

    def test_epoch_recovery_refreshes_reference(self):
        raw=raw_mail(CONCERT)
        self.run_cycle({1:raw})
        result=self.run_cycle({3:raw},epoch=9)
        self.assertTrue(result["collection"]["uidValidityChanged"])
        self.assertEqual(result["replay"]["refreshedReferrals"],1)
        self.assertEqual(result["replay"]["newReferrals"],0)
        self.assertEqual(result["report"]["referrals"]["pending"],1)

    def test_no_live_source_or_native_parser_and_explicit_fixture_setup(self):
        fake=Mock()
        result=self.run_cycle(fake)
        self.assertEqual(result["status"],"held")
        result=self.run_cycle({1:raw_mail(CONCERT)},reader=cycle.pipeline.documents.isolated_text)
        self.assertEqual(result["status"],"held")
        path=self.root/"not-initialized.sqlite"
        result=self.run_cycle({1:raw_mail(CONCERT)},path=path)
        self.assertEqual(result["status"],"held")
        self.assertIsNone(result["collection"])
        with collector.cycle_lock(self.path):
            result=self.run_cycle({1:raw_mail(CONCERT)})
        self.assertEqual(result["status"],"held")

    def test_new_only_bootstrap_never_replays_old_fixture_messages(self):
        messages={1:raw_mail(CONCERT)}
        first=self.run_cycle(messages,bootstrap="new_only")
        self.assertEqual(first["collection"]["scanned"],0)
        self.assertEqual(first["replay"]["processedReceipts"],0)
        messages[2]=raw_mail(FESTIVAL)
        second=self.run_cycle(messages,bootstrap="new_only")
        self.assertEqual(second["report"]["referrals"]["pendingByMotor"],
                         {"concerts":0,"festivals":1})
