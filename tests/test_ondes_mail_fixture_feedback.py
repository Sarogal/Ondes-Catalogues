"""Fixture feedback: durable diagnostic stock, not admissions or publications."""
import copy
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_fixture_cycle as cycle
from scripts import ondes_mail_fixture_feedback as feedback
from scripts import ondes_mail_reporting as reporting
from scripts import ondes_mail_referrals as referrals
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_common_name_index import CAT
from test_ondes_mail_go_bridge import LOCAL, OLD, VENUE, raw_mail
from test_ondes_mail_po_bridge import SESSION, PLACE_ROW
from test_ondes_mail_event_blocks import CONCERT, FESTIVAL, OUTING, PLACE
from test_ondes_mail_organizers import ORG, GO, PO, KEY, entry, evidence
from test_ondes_mail_provenance import NOW
from test_ondes_mail_fixture_cycle import attest, PO_KEY

TODAY=dt.date(2026,12,8)


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.db=self.account(GO,KEY)
        current=copy.deepcopy(CAT)
        current["venues"]=[copy.deepcopy(VENUE)]
        current["events"].append({"id":"fixture-concert","date":"2027-05-01",
             "venueId":"fixture-venue","artistIds":["local"],"status":"confirmed"})
        self.go={"current":current,"history":historical.advance(historical.empty(),CAT,genre_attested=genre),
                 "single_state":single.empty(),"international_state":international.empty(),
                 "festivals":{"festivals":[copy.deepcopy(OLD)]},"genre_attested":genre}
        self.po={"outings":{"version":1,"events":[copy.deepcopy(SESSION)]},
                 "permanent_places":{"version":1,"places":[copy.deepcopy(PLACE_ROW)]}}

    def account(self,app,key):
        db=collector.open_state(self.root/(app+".sqlite"),app,key)
        self.addCleanup(db.close)
        org.initialize(db,app,key)
        row=ORG if app==GO else {**ORG,"organizationType":"library"}
        org.record(db,app,key,entry("register",app=app,organization=row))
        org.record(db,app,key,entry("verify_identity",app=app,evidence=evidence()))
        cycle.initialize(db,app,key)
        feedback.initialize(db,app,key)
        return db

    def populate(self,raw,*,app=GO,key=KEY,epoch=8):
        result=cycle.run(self.root/(app+".sqlite"),app,key,epoch=epoch,
                         messages={1:raw},now=NOW,bootstrap="history",attest_fixture=attest)
        self.assertEqual(result["status"],"simulated")
        return cycle.FixtureSource(epoch,{1:raw})

    def evaluate(self,source,*,db=None,app=GO,key=KEY,now=NOW,today=TODAY,offset=0):
        db=db or self.db
        snapshots=self.go if app==GO else self.po
        before=copy.deepcopy(snapshots)
        result=feedback.evaluate(db,app,key,source,now=now,today=today,snapshots=snapshots,
                                 attest_fixture=attest,offset=offset)
        self.assertEqual(snapshots,before)
        self.assertTrue(result["simulationOnly"])
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["motorOutcomesMeasured"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        return result

    def test_go_per_claim_durable_diagnostics_and_idempotence(self):
        source=self.populate(raw_mail(LOCAL+"\n\n"+FESTIVAL))
        self.assertEqual(self.evaluate(source)["recorded"],2)
        self.assertEqual(self.evaluate(source)["unchanged"],2)
        rows=feedback.audit(self.db,GO,KEY,now=NOW)["byMotor"]
        self.assertEqual(rows["concerts"]["potential_existing"],1)
        self.assertEqual(rows["festivals"]["identity_review"],1)
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=NOW)["pending"],2)
        self.assertNotIn("Fixture Alpha",repr(self.db.execute("SELECT * FROM fixture_feedback").fetchall()))

    def test_po_editorial_disposition_and_reports_separate(self):
        db=self.account(PO,PO_KEY)
        source=self.populate(raw_mail(OUTING+"\n\n"+PLACE+"\n\n"+
                             OUTING.replace("Conte fictif","Marché de Noël")),app=PO,key=PO_KEY)
        result=self.evaluate(source,db=db,app=PO,key=PO_KEY)
        self.assertEqual(result["recorded"],3)
        report=reporting.snapshot(db,PO,PO_KEY,now=NOW)
        counts=report["fixtureDiagnostics"]["byMotor"]
        self.assertEqual(counts["sorties"]["editorial_held"],1)
        self.assertEqual(counts["sorties"]["potential_existing"],1)
        self.assertEqual(counts["lieux"]["potential_existing"],1)
        self.assertTrue(all(v is None for values in report["outcomesByMotor"].values() for v in values.values()))
        self.assertEqual(reporting.snapshot(self.db,GO,KEY,now=NOW)["fixtureDiagnostics"]["byMotor"]["concerts"]["potential_existing"],0)

    def test_snapshot_revision_replaces_not_increments(self):
        source=self.populate(raw_mail(LOCAL))
        self.assertEqual(self.evaluate(source)["recorded"],1)
        self.go["current"]["events"]=[r for r in self.go["current"]["events"] if r["id"]!="fixture-concert"]
        self.assertEqual(self.evaluate(source,now=NOW+dt.timedelta(minutes=1))["revised"],1)
        counts=feedback.audit(self.db,GO,KEY,now=NOW+dt.timedelta(minutes=1))["byMotor"]["concerts"]
        self.assertEqual(counts["research_needed"],1)
        self.assertEqual(counts["potential_existing"],0)

    def test_revocation_and_expiry_invalidate_diagnostics(self):
        source=self.populate(raw_mail(LOCAL))
        self.evaluate(source)
        org.record(self.db,GO,KEY,entry("revoke"))
        self.assertEqual(feedback.audit(self.db,GO,KEY,now=NOW)["staleOrUnavailable"],1)
        later=NOW+dt.timedelta(days=30)
        self.assertEqual(feedback.purge(self.db,GO,KEY,now=later)["expiredDiagnosticsRemoved"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mail_referrals").fetchone()[0],1)

    def test_refresh_reference_invalidates_previous_diagnostic(self):
        raw=raw_mail(LOCAL)
        self.evaluate(self.populate(raw))
        source=self.populate(raw,epoch=9)
        self.assertEqual(feedback.audit(self.db,GO,KEY,now=NOW)["staleOrUnavailable"],1)
        self.assertEqual(self.evaluate(source)["revised"],1)

    def test_tampered_feedback_cannot_be_reported_or_overwritten(self):
        source=self.populate(raw_mail(LOCAL))
        self.evaluate(source)
        self.db.execute("UPDATE fixture_feedback SET tag=?",("0"*64,))
        self.db.commit()
        self.assertEqual(feedback.audit(self.db,GO,KEY,now=NOW)["status"],"held")
        self.assertEqual(reporting.snapshot(self.db,GO,KEY,now=NOW)["status"],"held")
        result=self.evaluate(source)
        # Whole-state preflight refuses corrupted feedback before selecting work.
        self.assertEqual(result["status"],"held")
        self.assertEqual(result["examined"],0)
        self.assertEqual(result["revised"],0)
        self.assertEqual(self.db.execute("SELECT tag FROM fixture_feedback").fetchone()[0],"0"*64)

    def test_mid_diagnostic_revocation_prevents_write(self):
        source=self.populate(raw_mail(LOCAL))
        original=feedback.consumer.diagnostic
        def revoke(*args):
            result=original(*args)
            org.record(self.db,GO,KEY,entry("revoke"))
            return result
        with patch.object(feedback.consumer,"diagnostic",side_effect=revoke):
            result=self.evaluate(source)
        self.assertEqual(result["held"],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_feedback").fetchone()[0],0)

    def test_mismatch_and_wrong_key_never_create_feedback(self):
        self.populate(raw_mail(LOCAL))
        result=self.evaluate(cycle.FixtureSource(8,{1:raw_mail(FESTIVAL)}))
        self.assertEqual(result["held"],1)
        self.assertEqual(self.evaluate(cycle.FixtureSource(8,{1:raw_mail(LOCAL)}),key=b"x"*32)["status"],"held")
        self.assertEqual(self.db.execute("SELECT count(*) FROM fixture_feedback").fetchone()[0],0)

    def test_page_and_past_diagnostics_remain_separate(self):
        source=self.populate(raw_mail(LOCAL+"\n\n"+FESTIVAL))
        with patch.object(feedback.consumer,"MAX_BATCH",1):
            first=self.evaluate(source,today=dt.date(2028,1,1))
            second=self.evaluate(source,today=dt.date(2028,1,1),offset=first["nextOffset"])
        self.assertEqual(first["recorded"]+second["recorded"],2)
        counts=feedback.audit(self.db,GO,KEY,now=NOW)["byMotor"]
        self.assertEqual(counts["concerts"]["past"],1)
        self.assertEqual(counts["festivals"]["past"],1)
