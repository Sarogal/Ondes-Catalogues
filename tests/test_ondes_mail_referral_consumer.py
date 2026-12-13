"""Synthetic-only individual referral consumption, never real motor writes."""
import copy
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_fixture_cycle as cycle
from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_referral_consumer as consumer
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


class ConsumerTests(unittest.TestCase):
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
        return db

    def populate(self,raw,*,app=GO,key=KEY,epoch=8):
        result=cycle.run(self.root/(app+".sqlite"),app,key,epoch=epoch,
                         messages={1:raw},now=NOW,bootstrap="history",attest_fixture=attest)
        self.assertEqual(result["status"],"simulated")
        return cycle.FixtureSource(epoch,{1:raw})

    def preview(self,source,*,db=None,app=GO,key=KEY,now=NOW,offset=0,attestor=attest):
        db=db or self.db
        snapshots=self.go if app==GO else self.po
        before=copy.deepcopy(snapshots)
        result=consumer.preview(db,app,key,source,now=now,today=TODAY,snapshots=snapshots,
                                attest_fixture=attestor,offset=offset)
        self.assertEqual(snapshots,before)
        self.assertTrue(result["simulationOnly"])
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["motorOutcomesMeasured"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Fixture Alpha",repr(result))
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_individual_claims_not_whole_message_repeated(self):
        source=self.populate(raw_mail(LOCAL+"\n\n"+FESTIVAL))
        before=self.db.total_changes
        self.db.execute("PRAGMA query_only=ON")
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.preview(source)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["diagnosedByMotor"],{"concerts":1,"festivals":1})
        self.assertEqual(result["diagnostics"]["concertCandidates"],1)
        self.assertEqual(result["diagnostics"]["concertExactBillSlotHints"],1)
        self.assertEqual(result["diagnostics"]["festivalCandidates"],1)
        self.assertEqual(result["diagnostics"]["festivalPartialLineupHeld"],1)
        self.assertEqual(self.db.total_changes,before)

    def test_bounded_pages_do_not_mix_claims(self):
        source=self.populate(raw_mail(LOCAL+"\n\n"+FESTIVAL))
        with patch.object(consumer,"MAX_BATCH",1):
            first=self.preview(source)
            second=self.preview(source,offset=first["nextOffset"])
        self.assertEqual(first["diagnosed"],1)
        self.assertEqual(second["diagnosed"],1)
        self.assertIsNone(second["nextOffset"])
        for page in (first,second):
            self.assertEqual(page["diagnostics"]["concertCandidates"]+
                             page["diagnostics"]["festivalCandidates"],1)

    def test_po_routes_and_editorial_veto(self):
        db=self.account(PO,PO_KEY)
        text=OUTING+"\n\n"+PLACE+"\n\n"+OUTING.replace("Conte fictif","Marché de Noël")
        source=self.populate(raw_mail(text),app=PO,key=PO_KEY)
        result=self.preview(source,db=db,app=PO,key=PO_KEY)
        self.assertEqual(result["diagnosedByMotor"],{"sorties":2,"lieux":1})
        self.assertEqual(result["diagnostics"]["outingCandidates"],1)
        self.assertEqual(result["diagnostics"]["editorialHeld"],1)
        self.assertEqual(result["diagnostics"]["permanentPlaceExistingHints"],1)

    def test_mismatch_and_unavailable_source_never_attest(self):
        self.populate(raw_mail(CONCERT))
        attestor=Mock()
        for source in (cycle.FixtureSource(8,{1:raw_mail(FESTIVAL)}),
                       cycle.FixtureSource(8,{})):
            result=self.preview(source,attestor=attestor)
            self.assertEqual(result["held"],1)
            self.assertEqual(result["diagnosed"],0)
        attestor.assert_not_called()

    def test_revocation_and_expiry_excluded(self):
        source=self.populate(raw_mail(CONCERT))
        org.record(self.db,GO,KEY,entry("revoke"))
        attestor=Mock()
        result=self.preview(source,attestor=attestor)
        self.assertEqual(result["skipped"]["revokedOrUnknown"],1)
        self.assertEqual(result["diagnosed"],0)
        result=self.preview(source,now=NOW+dt.timedelta(days=30),attestor=attestor)
        self.assertEqual(result["skipped"]["expired"],1)
        attestor.assert_not_called()

    def test_valid_tag_but_claim_not_present_is_held(self):
        source=self.populate(raw_mail(CONCERT))
        identifier,payload,tag,expires=self.db.execute("SELECT * FROM mail_referrals").fetchone()
        row=referrals.validate(payload,GO,KEY,tag)
        row["claim"]="f"*64
        payload=org.canonical(row)
        tag=collector.fingerprint(KEY,GO,b"referral-row",payload)
        new_id=referrals.row_id(KEY,GO,row)
        self.db.execute("UPDATE mail_referrals SET id=?,payload=?,tag=? WHERE id=?",
                        (new_id,payload,tag,identifier))
        self.db.commit()
        result=self.preview(source)
        self.assertEqual(result["held"],1)
        self.assertEqual(result["diagnosed"],0)

    def test_revocation_during_diagnostic_discards_result(self):
        source=self.populate(raw_mail(LOCAL))
        original=consumer.diagnostic
        def revoke(*args):
            result=original(*args)
            org.record(self.db,GO,KEY,entry("revoke"))
            return result
        with patch.object(consumer,"diagnostic",side_effect=revoke):
            result=self.preview(source)
        self.assertEqual(result["held"],1)
        self.assertEqual(result["diagnostics"]["concertCandidates"],0)

    def test_wrong_binding_and_corrupted_reference_fail_closed(self):
        source=self.populate(raw_mail(CONCERT))
        self.assertEqual(self.preview(source,key=b"z"*32)["status"],"held")
        self.db.execute("UPDATE mail_referrals SET tag=?",("0"*64,))
        self.db.commit()
        result=self.preview(source)
        self.assertEqual(result["status"],"held")
        self.assertIsNone(result["diagnostics"])

    def test_repeat_preview_does_not_acknowledge_queue(self):
        source=self.populate(raw_mail(CONCERT))
        first=self.preview(source)
        second=self.preview(source)
        self.assertEqual(first,second)
        self.assertEqual(referrals.audit(self.db,GO,KEY,now=NOW)["pending"],1)
