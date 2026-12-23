"""Offline receipt-bound selection. All worker launches are simulated."""
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_admission as admission
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_spreadsheet_office_audit as office
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from tests.test_ondes_mail_spreadsheet_proofs import mail,NOW
from test_ondes_mail_organizers import GO,PO,KEY
from test_ondes_mail_fixture_cycle import PO_KEY
import test_ondes_mail_referral_consumer as fixtures


def emulate(mode,data):
    return worker.encode(worker.research(mode,data))


def change():
    return mail("Type;Statut;Date initiale;Groupe;Salle;Ville;Nouvelle date\nConcert;Reporté;2027-05-01;Local Band;Salle fictive A;Ville fictive A;2027-06-01".encode())


class SpreadsheetAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db

    def annual(self,app=GO):
        return mail(office.csv_bytes(office.ANNUAL[app]))

    def collect(self,messages,*,app=GO,key=KEY,db=None,bootstrap="history"):
        source=fixture.FixtureSource(8,messages)
        collector.collect(source,db or self.db,app,key,bootstrap=bootstrap,
                          observed_at=int(NOW.timestamp()))
        return source

    def snapshot(self):
        return tuple(self.db.iterdump())

    def preview(self,messages,*,after=0,app=GO,key=KEY,now=NOW):
        result=admission.preview(self.case.root/(app+".sqlite"),app,key,
                                 epoch=8,messages=messages,now=now,after_uid=after)
        for flag in ("receiptVerified","senderAuthenticated","publicationAllowed",
                     "mutationAllowed"):
            self.assertFalse(result[flag])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        return result

    def test_exact_discovery_changes_and_no_quarantine_mutation(self):
        messages={1:self.annual(),2:change(),3:mail(b"invalid",subject="Sous embargo")}
        source=self.collect(messages)
        before=self.snapshot()
        with patch.object(admission.documents,"sandbox_output",side_effect=emulate) as launch:
            with collector.cycle_lock(self.case.root/(GO+".sqlite")):
                jobs,counts,cursor=admission.plan_locked(self.db,GO,KEY,source,now=NOW)
            report=self.preview(messages)
        self.assertEqual(jobs,((1,"discovery"),(2,"changes")))
        self.assertEqual(counts,{"examined":3,"envelopeHeld":1,"modeHeld":0,
                                 "discovery":1,"changes":1})
        self.assertIsNone(cursor)
        self.assertEqual(report["status"],"simulated",report)
        self.assertEqual(report["counts"],counts)
        self.assertEqual(launch.call_count,8)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts WHERE status='quarantined'").fetchone()[0],3)

    def test_no_receipt_or_new_only_or_expired_never_launches(self):
        messages={1:self.annual()}
        with patch.object(admission.documents,"sandbox_output") as launch:
            self.assertEqual(self.preview(messages)["status"],"held")
            self.collect(messages,bootstrap="new_only")
            self.assertEqual(self.preview(messages)["counts"]["examined"],0)
            messages[2]=mail(office.csv_bytes(office.ANNUAL[GO]),subject="Fixture second")
            self.collect(messages)
            result=self.preview(messages,now=NOW+dt.timedelta(days=30))
            self.assertEqual(result["counts"]["examined"],0)
            launch.assert_not_called()

    def test_worker_failure_and_ambiguous_mode_do_not_select(self):
        messages={1:self.annual()}
        self.collect(messages)
        before=self.snapshot()
        with patch.object(admission.documents,"sandbox_output",side_effect=ValueError):
            r=self.preview(messages)
        self.assertEqual((r["status"],r["counts"],r["nextAfterUid"]),("held",None,None))
        def ambiguous(mode,data):
            report=worker.research(mode,data)
            if report["status"]=="held":
                report.update(status="review",reason=None,claims=1,fieldProofs=1,
                              extractionDigest="a"*64)
            return worker.encode(report)
        with patch.object(admission.documents,"sandbox_output",side_effect=ambiguous):
            r=self.preview(messages)
        self.assertEqual(r["counts"]["modeHeld"],1)
        self.assertEqual(r["counts"]["discovery"],0)
        self.assertEqual(self.snapshot(),before)

    def test_changed_bytes_wrong_key_and_automatic_envelope_fail_closed(self):
        messages={1:self.annual(),2:mail(b"invalid",subject="Réponse automatique")}
        self.collect(messages)
        with patch.object(admission.documents,"sandbox_output",side_effect=emulate) as launch:
            self.assertEqual(self.preview({**messages,1:change()})["status"],"held")
            self.assertEqual(self.preview(messages,key=b"x"*32)["status"],"held")
            launch.assert_not_called()
            r=self.preview(messages)
        self.assertEqual(r["counts"]["envelopeHeld"],1)
        self.assertEqual(r["counts"]["discovery"],1)
        self.assertEqual(launch.call_count,2)

    def test_scope_and_bounded_pages(self):
        po=self.case.account(PO,PO_KEY)
        messages={1:self.annual(PO),2:self.annual(GO)}
        self.collect(messages,app=PO,key=PO_KEY,db=po)
        with patch.object(admission,"MAX_SCAN",1), \
                patch.object(admission.documents,"sandbox_output",side_effect=emulate):
            a=self.preview(messages,app=PO,key=PO_KEY)
            b=self.preview(messages,app=PO,key=PO_KEY,after=a["nextAfterUid"])
            c=self.preview(messages,app=PO,key=PO_KEY,after=b["nextAfterUid"])
        self.assertEqual(a["counts"]["discovery"],1)
        self.assertEqual(b["counts"]["modeHeld"],1)
        self.assertEqual(c["counts"]["examined"],0)
        self.assertIsNone(c["nextAfterUid"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts").fetchone()[0],0)
