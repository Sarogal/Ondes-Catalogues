"""Synthetic PO bridge tests with the existing editorial classifier."""
import copy
import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_po_bridge as bridge
from test_ondes_mail_organizers import ORG, SENDER, GO, PO, KEY, entry, evidence
from test_ondes_mail_provenance import NOW, receipt, signed
from test_ondes_mail_event_blocks import OUTING, PLACE, CONCERT
from test_ondes_mail_go_bridge import raw_mail

PO_KEY=b"p"*32
TODAY=dt.date(2026,12,8)
SESSION={"id":"fixture-outing","title":"Conte fictif","date_start":"2027-04-04",
         "date_end":"2027-04-04","time":"10:00","city":"Ville fictive",
         "venue":"Médiathèque fictive"}
PLACE_ROW={"id":"fixture-place","name":"Médiathèque fictive","city":"Ville fictive",
           "kind":"lieu-permanent","category":"mediatheque-jeunesse",
           "address":"12 rue fictive, 34000 Ville fictive","postal_code":"34000"}


class PoBridgeTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=collector.open_state(Path(folder.name)/"po.sqlite",PO,PO_KEY)
        self.addCleanup(self.db.close)
        org.initialize(self.db,PO,PO_KEY)
        library={**ORG,"organizationType":"library"}
        org.record(self.db,PO,PO_KEY,entry("register",app=PO,organization=library))
        org.record(self.db,PO,PO_KEY,entry("verify_identity",app=PO,evidence=evidence()))
        self.outings={"version":1,"events":[copy.deepcopy(SESSION)]}
        self.places={"version":1,"places":[copy.deepcopy(PLACE_ROW)]}

    def simulate(self,text=OUTING,*,raw=None,today=TODAY,attested=True,wrong_app=False):
        raw=raw_mail(text) if raw is None else raw
        value=receipt(raw,app=GO if wrong_app else PO,
                      messageFingerprint=collector.fingerprint(PO_KEY,PO,b"message",raw)) if attested else None
        before=copy.deepcopy((self.outings,self.places))
        result=bridge.simulate(raw,self.db,PO_KEY,now=NOW,attestation=value,
            verify_attestation=signed(value) if attested else None,
            outings=self.outings,permanent_places=self.places,today=today)
        self.assertEqual((self.outings,self.places),before)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified"):
            self.assertFalse(result[flag])
        self.assertTrue(result["simulationOnly"])
        self.assertEqual(result["registryWrites"],0)
        self.assertEqual(result["publisherCalls"],0)
        self.assertNotIn("Conte fictif",repr(result))
        self.assertNotIn("example.invalid",repr(result))
        return result

    def test_existing_reading_and_exact_session_hint(self):
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.simulate()
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["readingHints"],1)
        self.assertEqual(result["outingCandidates"],1)
        self.assertEqual(result["outingSameSessionHints"],1)

    def test_performance_and_musical_routes_separate(self):
        result=self.simulate(OUTING.replace("Conte fictif","Spectacle jeune public"))
        self.assertEqual(result["performanceHints"],1)
        self.assertEqual(result["outingNoMatch"],1)
        result=self.simulate(OUTING.replace("Conte fictif","Concert pour enfants"))
        self.assertEqual(result["musicalPathHints"],1)
        self.assertEqual(result["readingHints"],0)

    def test_existing_primary_activity_veto_and_no_scope_expansion(self):
        for title in ("Marché de Noël","Soutien scolaire","Atelier scientifique",
                      "Goûter au parc","Sortie nature"):
            with self.subTest(title=title):
                result=self.simulate(OUTING.replace("Conte fictif",title))
                self.assertEqual(result["editorialHeld"],1)
                self.assertEqual(result["outingCandidates"],0)

    def test_child_access_is_not_inferred_from_venue_or_declared_type(self):
        no_age=OUTING.replace("Tranche d'âge : 3 à 8 ans\n","")
        result=self.simulate(no_age)
        self.assertEqual(result["editorialDecisions"]["no_explicit_family_audience_cue"],1)
        self.assertEqual(result["outingCandidates"],0)
        adult=OUTING.replace("3 à 8 ans","À partir de 18 ans")
        self.assertEqual(self.simulate(adult)["adultAgeHeld"],1)

    def test_past_and_other_session_not_suppressed(self):
        result=self.simulate(today=dt.date(2027,4,5))
        self.assertEqual(result["pastOutings"],1)
        self.assertEqual(result["outingCandidates"],0)
        result=self.simulate(OUTING.replace("10h","11h"))
        self.assertEqual(result["outingIdentityReview"],1)
        self.assertEqual(result["outingSameSessionHints"],0)
        self.outings["events"].append({**SESSION,"id":"another"})
        self.assertEqual(self.simulate()["outingIdentityReview"],1)

    def test_permanent_place_separate_no_dated_event(self):
        result=self.simulate(OUTING+"\n\n"+PLACE)
        self.assertEqual(result["outingCandidates"],1)
        self.assertEqual(result["permanentPlaceCandidates"],1)
        self.assertEqual(result["permanentPlaceExistingHints"],1)
        self.assertEqual(result["permanentPlaceAccessReview"],1)
        self.assertEqual(self.simulate(PLACE+"\nDate : 2027-04-04")["status"],"held")

    def test_permanent_place_conflict_unknown_and_ambiguity(self):
        result=self.simulate(PLACE+"\nAdresse : 13 rue fictive\nCode postal : 34000")
        self.assertEqual(result["permanentPlaceAddressConflict"],1)
        self.assertEqual(result["permanentPlaceExistingHints"],0)
        result=self.simulate(PLACE.replace("Nom : Médiathèque fictive","Nom : Autre lieu"))
        self.assertEqual(result["permanentPlaceNoMatch"],1)
        self.places["places"].append({**PLACE_ROW,"id":"another"})
        self.assertEqual(self.simulate(PLACE)["permanentPlaceAmbiguous"],1)

    def test_wrong_application_and_missing_provenance(self):
        self.assertEqual(self.simulate(attested=False)["reason"],"provenance_held")
        self.assertEqual(self.simulate(wrong_app=True)["reason"],"provenance_held")
        self.assertEqual(self.simulate(CONCERT)["reason"],"message_held")
        self.assertEqual(self.simulate(raw=raw_mail(OUTING,subject="Sous embargo"))["reason"],"message_held")
        org.record(self.db,PO,PO_KEY,entry("revoke",app=PO))
        self.assertEqual(self.simulate()["reason"],"provenance_held")

    def test_no_native_parser_or_fabricated_public_catalogue(self):
        with patch("scripts.ondes_mail_mime_pipeline.documents.analyze") as native:
            result=self.simulate(raw=raw_mail(OUTING,attachment=True))
            self.assertEqual(result["reason"],"plain_block_required")
            native.assert_not_called()
        self.places["places"][0]["category"]="unsupported"
        result=self.simulate(OUTING+"\n\n"+PLACE)
        self.assertEqual(result["reason"],"catalogue_held")
        self.assertEqual(result["outingCandidates"],0)
