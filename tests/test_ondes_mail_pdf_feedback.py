"""Synthetic per-claim PDF feedback, separate from actual admission."""
import copy
import datetime as dt
import unittest
from unittest.mock import Mock, patch

from scripts import ondes_mail_pdf_feedback as fb
from scripts import ondes_mail_pdf_queue as queue
from scripts import ondes_mail_reporting as reporting
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_fixture_cycle as cycle
from test_ondes_mail_pdf_research import mail
from test_ondes_mail_event_blocks import OUTING, PLACE
from test_ondes_mail_organizers import GO, PO, KEY, entry
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest, PO_KEY
import test_ondes_mail_pdf_consumer as fixtures

LATER=fixtures.LATER
TEXT=fixtures.TEXT
TODAY=dt.date(2026,12,8)


class PDFFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.PDFConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db
        fb.initialize(self.db,GO,KEY)
        self.source=self.case.prepare()
        self.snapshots=self.case.case.case.case.go

    def run_feedback(self,*,route="concerts",reader=None,now=LATER,snapshots=None,
                     db=None,source=None,app=GO,key=KEY,attestor=attest):
        snapshots=self.snapshots if snapshots is None else snapshots
        result=fb.evaluate(db or self.db,app,key,source or self.source,route=route,
                           now=now,today=TODAY,snapshots=snapshots,attest_fixture=attestor,
                           document_reader=reader or (lambda *_:TEXT))
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["productionWrites"],0)
        self.assertFalse(result["motorOutcomesMeasured"])
        self.assertNotIn("Local Band",repr(result))
        return result

    def stock(self,now=LATER):
        return fb.audit(self.db,GO,KEY,now=now)

    def test_independent_route_feedback_and_idempotent_replay(self):
        with patch("socket.create_connection",side_effect=AssertionError):
            self.assertEqual(self.run_feedback()["recorded"],1)
            self.assertEqual(self.run_feedback()["unchanged"],1)
            self.assertEqual(self.run_feedback(route="festivals")["recorded"],1)
        report=self.stock()["byMotor"]
        self.assertEqual(report["concerts"]["potential_existing"],1)
        self.assertEqual(report["festivals"]["identity_review"],1)
        self.assertEqual(queue.audit(self.db,GO,KEY,now=LATER)["pendingClaims"],2)
        for payload, in self.db.execute("SELECT payload FROM fixture_pdf_feedback"):
            self.assertNotIn(b"Local Band",payload)
            self.assertNotIn(b"Fixture Alpha",payload)
            self.assertNotIn(b"2027-05-01",payload)
        snap=reporting.snapshot(self.db,GO,KEY,now=LATER)
        self.assertEqual(snap["fixturePDFDiagnostics"]["byMotor"],report)
        self.assertIsNone(snap["outcomesByMotor"]["concerts"]["published"])

    def test_revised_snapshot_changes_one_diagnostic(self):
        self.run_feedback()
        changed=copy.deepcopy(self.snapshots)
        changed["current"]["events"]=[]
        result=self.run_feedback(snapshots=changed,now=LATER+dt.timedelta(minutes=1))
        self.assertEqual(result["revised"],1)
        self.assertEqual(self.stock(LATER+dt.timedelta(minutes=1))["byMotor"]["concerts"]["research_needed"],1)

    def test_extraction_mismatch_never_writes(self):
        result=self.run_feedback(reader=lambda *_:TEXT+"\f")
        self.assertEqual(result["heldClaims"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_pdf_feedback").fetchone()[0],0)

    def test_revocation_mid_diagnostic_rolls_back(self):
        original=consumer.diagnostic
        def revoke(*args):
            result=original(*args)
            org.record(self.db,GO,KEY,entry("revoke"))
            return result
        with patch.object(consumer,"diagnostic",side_effect=revoke):
            result=self.run_feedback()
        self.assertEqual(result["heldClaims"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_pdf_feedback").fetchone()[0],0)

    def test_snapshot_mutation_rejected_before_write(self):
        original=consumer.diagnostic
        def mutate(*args):
            result=original(*args)
            self.snapshots["current"]["events"]=[]
            return result
        with patch.object(consumer,"diagnostic",side_effect=mutate):
            self.assertEqual(self.run_feedback()["heldClaims"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_pdf_feedback").fetchone()[0],0)

    def test_expiry_revocation_and_purge(self):
        self.run_feedback()
        org.record(self.db,GO,KEY,entry("revoke"))
        self.assertEqual(self.stock()["staleOrUnavailable"],1)
        now=NOW+dt.timedelta(days=30)
        self.assertEqual(fb.purge(self.db,GO,KEY,now=now)["expiredDiagnosticsRemoved"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_pdf_batches").fetchone()[0],1)

    def test_bad_mac_fails_closed_in_reporting_and_purge(self):
        self.run_feedback()
        self.db.execute("UPDATE fixture_pdf_feedback SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(self.stock()["status"],"held")
        self.assertEqual(reporting.snapshot(self.db,GO,KEY,now=LATER)["status"],"held")
        self.assertEqual(fb.purge(self.db,GO,KEY,now=NOW+dt.timedelta(days=30))["status"],"held")

    def test_epoch_refresh_invalidates_old_diagnostic(self):
        self.run_feedback()
        now=LATER+dt.timedelta(hours=1)
        raw=self.source.read(1)
        path=self.case.case.case.case.root/(GO+".sqlite")
        result=cycle.run(path,GO,KEY,epoch=9,messages={1:raw},now=now,
                         bootstrap="history",attest_fixture=attest)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(self.stock(now)["staleOrUnavailable"],1)
        source=cycle.FixtureSource(9,{1:raw})
        self.assertEqual(queue.enqueue(self.db,GO,KEY,source,uid=1,now=now,
                         attest_fixture=attest,document_reader=lambda *_:TEXT)["refreshedBatches"],1)
        self.assertEqual(self.stock(now)["staleOrUnavailable"],1)
        self.assertEqual(self.run_feedback(source=source,now=now)["revised"],1)
        self.assertEqual(self.stock(now)["staleOrUnavailable"],0)

    def test_po_routes_and_wrong_account(self):
        case=self.case.case.case.case
        db=case.account(PO,PO_KEY)
        queue.initialize(db,PO,PO_KEY)
        fb.initialize(db,PO,PO_KEY)
        text=OUTING+"\n\n"+PLACE
        source=self.case.case.case.prepare(mail(),app=PO,key=PO_KEY,reader=lambda *_:text)
        self.assertEqual(queue.enqueue(db,PO,PO_KEY,source,uid=1,now=LATER,
                         attest_fixture=attest,document_reader=lambda *_:text)["newClaims"],2)
        for route in ("sorties","lieux"):
            result=self.run_feedback(route=route,reader=lambda *_:text,db=db,source=source,
                                     app=PO,key=PO_KEY,snapshots=case.po)
            self.assertEqual(result["recorded"],1)
        self.assertEqual(self.run_feedback(route="sorties",db=db,source=source,
                         app=PO,key=KEY,snapshots=case.po)["status"],"held")

    def test_potential_enrichment_only_specific_unconflicted_daily_signals(self):
        metrics=consumer.go.empty_report()
        metrics["festivalExistingEditionHint"]=1
        metrics["festivalDailyAdditionsReview"]=1
        self.assertEqual(fb.classify("festivals",metrics),"potential_enrichment")
        metrics["festivalDailyConflict"]=1
        self.assertEqual(fb.classify("festivals",metrics),"identity_review")
        metrics["festivalDailyConflict"]=0
        metrics["festivalDailyAdditionsReview"]=0
        metrics["festivalLineupChangeReview"]=1
        self.assertEqual(fb.classify("festivals",metrics),"identity_review")

    def test_capacity_failure_is_atomic_and_wrong_provenance_held(self):
        with patch.object(fb,"MAX_ROWS",0):
            self.assertEqual(self.run_feedback()["heldClaims"],1)
        self.assertEqual(self.run_feedback(attestor=lambda *_:(None,None))["heldClaims"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_pdf_feedback").fetchone()[0],0)
