"""GO mail bridge rehearsal with existing music index and fictional snapshots."""
import copy
import datetime as dt
from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as org
from scripts import ondes_mail_go_bridge as bridge
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_common_name_index import CAT
from test_music_publisher_directory_scope import wd_state, reciprocal_state
from test_ondes_mail_organizers import ORG, SENDER, GO, KEY, entry, evidence
from test_ondes_mail_provenance import NOW, receipt, signed
from test_ondes_mail_event_blocks import CONCERT, FESTIVAL

TODAY=dt.date(2026,12,8)
VENUE={"id":"fixture-venue","name":"Salle fictive A","city":"Ville fictive A",
       "address":"12 rue fictive","postalCode":"34000"}
LOCAL=CONCERT.replace("Fixture Alpha ; Fixture Beta","Local Band")
OLD={"slug":"fixture-2027","name":"Festival fictif 2027",
     "startDate":"2027-06-01","endDate":"2027-06-03","city":"Commune fictive",
     "lineup":["Fixture Alpha","Fixture Beta","Fixture Gamma"],
     "lineupByDate":{"2027-06-01":["Fixture Gamma"]}}


def raw_mail(text,*,sender=SENDER,subject="Annonce fictive",attachment=False):
    msg=EmailMessage()
    msg["From"]=sender
    msg["Subject"]=subject
    msg.set_content(text)
    if attachment:
        msg.add_attachment(b"%PDF-1.7\nfixture",maintype="application",
                           subtype="pdf",filename="press.pdf")
    return msg.as_bytes()


class GoBridgeTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=collector.open_state(Path(folder.name)/"go.sqlite",GO,KEY)
        self.addCleanup(self.db.close)
        org.initialize(self.db,GO,KEY)
        org.record(self.db,GO,KEY,entry("register",organization=ORG))
        org.record(self.db,GO,KEY,entry("verify_identity",evidence=evidence()))
        self.current=copy.deepcopy(CAT)
        self.current["venues"]=[copy.deepcopy(VENUE)]
        self.current["events"].append({"id":"fixture-concert","date":"2027-05-01",
             "venueId":"fixture-venue","artistIds":["local"],"status":"confirmed"})
        self.history=historical.advance(historical.empty(),CAT,genre_attested=genre)
        self.festivals={"festivals":[copy.deepcopy(OLD)]}

    def simulate(self,text=LOCAL,*,raw=None,attested=True,ss=None,rs=None,today=TODAY):
        raw=raw_mail(text) if raw is None else raw
        value=receipt(raw) if attested else None
        before=copy.deepcopy((self.current,self.history,self.festivals))
        result=bridge.simulate(raw,self.db,KEY,now=NOW,attestation=value,
            verify_attestation=signed(value) if attested else None,
            current=self.current,history=self.history,
            single_state=single.empty() if ss is None else ss,
            international_state=international.empty() if rs is None else rs,
            festivals=self.festivals,genre_attested=genre,today=today)
        self.assertEqual((self.current,self.history,self.festivals),before)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified"):
            self.assertFalse(result[flag])
        self.assertEqual(result["registryWrites"],0)
        self.assertEqual(result["publisherCalls"],0)
        self.assertTrue(result["simulationOnly"])
        self.assertTrue(result["independentEventVerificationRequired"])
        self.assertNotIn("Local Band",repr(result))
        return result

    def test_existing_music_index_and_exact_bill_slot_hint(self):
        with patch("socket.create_connection",side_effect=AssertionError):
            result=self.simulate()
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["concertCandidates"],1)
        self.assertEqual(result["artistStatuses"]["accepted_identity_candidate"],1)
        self.assertEqual(result["knownVenueHint"],1)
        self.assertEqual(result["concertExactBillSlotHints"],1)

    def test_unknown_and_international_artist_hints_not_event_approval(self):
        text=LOCAL.replace("Local Band","Example Band ; Unknown Support")
        result=self.simulate(text,ss=wd_state())
        self.assertEqual(result["artistStatuses"]["accepted_identity_candidate"],1)
        self.assertEqual(result["artistStatuses"]["unknown"],1)
        self.assertEqual(result["concertSlotReview"],1)
        self.assertEqual(result["concertExactBillSlotHints"],0)

    def test_cross_registry_homonym_and_revocation_not_overridden(self):
        result=self.simulate(LOCAL.replace("Local Band","Example Band"),ss=wd_state(),
                             rs=reciprocal_state())
        self.assertEqual(result["artistStatuses"]["ambiguous"],1)
        self.assertEqual(result["concertExactBillSlotHints"],0)
        self.current["retiredArtistIds"]=["local"]
        result=self.simulate()
        self.assertEqual(result["artistStatuses"]["known_not_accepted"],1)
        self.assertEqual(result["concertSlotReview"],1)

    def test_address_conflict_and_ambiguous_venue_not_geo_proof(self):
        result=self.simulate(LOCAL.replace("12 rue fictive","13 rue fictive"))
        self.assertEqual(result["venueConflict"],1)
        self.assertEqual(result["concertExactBillSlotHints"],0)
        self.current["venues"].append({**VENUE,"id":"another-venue"})
        result=self.simulate()
        self.assertEqual(result["ambiguousVenue"],1)
        self.assertEqual(result["concertExactBillSlotHints"],0)

    def test_festival_partial_lineup_and_date_conflict_preserve_original(self):
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["festivalCandidates"],1)
        self.assertEqual(result["festivalExistingEditionHint"],1)
        self.assertEqual(result["festivalPartialLineupHeld"],1)
        self.assertEqual(self.festivals["festivals"][0],OLD)
        changed=FESTIVAL.replace("2027-06-03","2027-06-04").replace(
            "Fixture Alpha + Fixture Beta","Fixture Alpha + Fixture Delta")
        result=self.simulate(changed)
        self.assertEqual(result["festivalDateConflict"],1)
        self.assertEqual(result["festivalLineupChangeReview"],1)

    def test_new_edition_hints_no_inherited_lineup(self):
        self.festivals["festivals"][0].update(name="Festival fictif 2026",
                    startDate="2026-06-01",endDate="2026-06-03")
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["festivalPriorEditionHint"],1)
        self.assertEqual(result["festivalExistingEditionHint"],0)
        self.assertEqual(result["festivalPartialLineupHeld"],0)

    def test_past_candidates_and_unknown_slot(self):
        result=self.simulate(LOCAL,today=dt.date(2027,5,2))
        self.assertEqual(result["pastCandidates"],1)
        self.assertEqual(result["concertCandidates"],0)
        result=self.simulate(LOCAL.replace("1er mai 2027","3 mai 2027"))
        self.assertEqual(result["concertNoSlotMatch"],1)

    def test_missing_provenance_revoked_restricted_and_attachment_no_handoff(self):
        self.assertEqual(self.simulate(attested=False)["reason"],"provenance_held")
        self.assertEqual(self.simulate(raw=raw_mail(LOCAL,subject="Sous embargo"))["reason"],"message_held")
        with patch.object(bridge.pipeline.documents,"analyze") as native:
            self.assertEqual(self.simulate(raw=raw_mail(LOCAL,attachment=True))["reason"],
                             "plain_block_required")
            native.assert_not_called()
        org.record(self.db,GO,KEY,entry("revoke"))
        self.assertEqual(self.simulate()["reason"],"provenance_held")

    def test_multi_event_and_festival_ambiguous(self):
        result=self.simulate(LOCAL+"\n\n"+FESTIVAL)
        self.assertEqual(result["concertCandidates"],1)
        self.assertEqual(result["festivalCandidates"],1)
        self.festivals["festivals"].append({**OLD,"slug":"other"})
        self.assertEqual(self.simulate(FESTIVAL)["festivalEditionAmbiguous"],1)


    def test_existing_dated_edition_without_location_is_not_a_new_festival(self):
        old=self.festivals["festivals"][0]
        old.update(city=None,lineup=None)
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["status"],"simulated")
        self.assertEqual(result["festivalExistingEditionHint"],1)
        self.assertEqual(result["festivalIncompleteLocationHint"],1)
        self.assertEqual(result["festivalNoEditionMatch"],0)
        self.assertEqual(result["festivalLineupChangeReview"],1)
        self.assertEqual(result["festivalArtistLookups"],2)
        old["startDate"]="2027-06-02"
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["festivalIncompleteEditionReview"],1)
        from scripts import ondes_mail_fixture_feedback as feedback
        self.assertEqual(feedback.classify("festivals",result),"identity_review")
        self.assertEqual(result["festivalDateConflict"],1)
        self.assertEqual(result["festivalExistingEditionHint"],0)

    def test_explicit_same_year_undated_edition_can_be_completed_not_duplicated(self):
        old=self.festivals["festivals"][0]
        old.update(startDate=None,endDate=None,lineup=[])
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["festivalExistingEditionHint"],1)
        self.assertEqual(result["festivalMissingDateHint"],1)
        self.assertEqual(result["festivalMissingEndDateHint"],1)
        self.assertEqual(result["festivalDateConflict"],0)
        old.update(name="Festival fictif",slug="fixture")
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["festivalUndatedFamilyReview"],1)
        from scripts import ondes_mail_fixture_feedback as feedback
        self.assertEqual(feedback.classify("festivals",result),"identity_review")
        self.assertEqual(result["festivalNoEditionMatch"],0)

    def test_known_other_city_is_conflict_not_an_automatic_new_edition(self):
        self.festivals["festivals"][0]["city"]="Autre commune"
        result=self.simulate(FESTIVAL)
        self.assertEqual(result["festivalLocationConflict"],1)
        from scripts import ondes_mail_fixture_feedback as feedback
        self.assertEqual(feedback.classify("festivals",result),"identity_review")
        self.assertEqual(result["festivalExistingEditionHint"],0)
        self.assertEqual(result["festivalNoEditionMatch"],0)
        self.festivals["festivals"].append({**OLD,"slug":"other"})
        self.assertEqual(self.simulate(FESTIVAL)["festivalEditionAmbiguous"],1)

    def test_festival_music_research_even_when_edition_absent_or_bill_unknown(self):
        self.festivals["festivals"]=[]
        text=FESTIVAL.replace("Fixture Alpha + Fixture Beta","Local Band + Unknown Support")
        result=self.simulate(text)
        self.assertEqual(result["festivalNoEditionMatch"],1)
        self.assertEqual(result["festivalArtistLookups"],2)
        self.assertEqual(result["concertArtistLookups"],0)
        self.assertEqual(result["artistStatuses"]["accepted_identity_candidate"],1)
        self.assertEqual(result["artistStatuses"]["unknown"],1)
        no_bill=self.simulate(FESTIVAL.replace("Programmation : Fixture Alpha + Fixture Beta\n",""))
        self.assertEqual(no_bill["status"],"simulated")
        self.assertEqual(no_bill["festivalCandidates"],1)
        self.assertEqual(no_bill["festivalArtistLookups"],0)
