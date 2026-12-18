"""Producer discovery is durable but remains an unapproved private claim."""
import copy
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import promoter_candidate_discovery as discovery
import promoter_research_handoff as handoff
import source_admission_intake as intake
from test_promoter_research_handoff import DAY, URL, REG, CAT, fixture
import intake_archive

NOW = "2026-12-17T12:00:00+00:00"


def prepared(title="Example A + Example B + Example C"):
    state, row, detail, entry = fixture(title)
    snap = state["sources"]["producer"]["snapshot"]
    snap.update(totalCards=1, heldCards=0)
    return state, row, detail, entry


class ProducerCandidateDiscoveryTests(unittest.TestCase):
    def test_archive_actual_claim_and_reuse_known_intake_without_approval(self):
        state, _, _, _ = prepared()
        originals = copy.deepcopy((REG, CAT, state))
        report = discovery.build(REG, state, CAT, DAY)
        self.assertEqual(len(report["candidates"]), 1)
        row = report["candidates"][0]
        self.assertEqual(row["sourceUrl"], URL)
        self.assertEqual(row["leadArtist"], "Example A + Example B + Example C")
        self.assertFalse(row["sourceAuthorityVerified"])
        self.assertFalse(row["officialDetailFound"])
        self.assertFalse(row["publicationAllowed"])
        self.assertTrue(row["genreToConfirm"])
        self.assertTrue(row["lineupToConfirm"])
        self.assertNotIn("officialArtistNames", row)
        self.assertNotIn("venueCatalogueId", row)
        archived, counts = discovery.apply(REG, state, CAT, DAY, NOW)
        self.assertEqual(counts["added"], 1)
        record = archived["items"][row["candidateId"]]
        self.assertEqual(record["status"], "pending_review")
        self.assertEqual(record["stableObservations"], 1)
        # Existing unknown-source pipeline now receives the announcement,
        # without granting a producer the authority of the physical venue.
        result = intake.build(archived, CAT, DAY, organizer_sources=[],
                              reviewed_venues={})
        self.assertEqual(result["candidateSourceHosts"], 1)
        host = result["reviewQueue"][0]
        self.assertEqual(host["eventLeads"], 1)
        self.assertFalse(host["automaticTrustGranted"])
        self.assertFalse(host["publicationAllowed"])
        self.assertEqual(handoff.overlay(archived,state,DAY), archived)
        self.assertEqual((REG,CAT,state),originals)

    def test_same_detail_read_replay_and_new_distinct_day(self):
        state, _, _, entry = prepared()
        archived, _ = discovery.apply(REG,state,CAT,DAY,NOW)
        replay, counts = discovery.apply(archived,state,CAT,DAY,NOW)
        self.assertIs(replay,archived)
        self.assertEqual(counts, {"added":0,"seenAgain":0})
        next_day=DAY+dt.timedelta(days=1)
        state["sources"]["producer"]["attemptedOn"]=next_day.isoformat()
        state["sources"]["producer"]["snapshot"]["asOf"]=next_day.isoformat()
        self.assertEqual(discovery.build(archived,state,CAT,next_day)["candidates"],[])
        entry.update(lastReadOn=next_day.isoformat(),lastAttemptOn=next_day.isoformat())
        new, counts=discovery.apply(archived,state,CAT,next_day,
                                    "2026-12-18T12:00:00+00:00")
        self.assertEqual(counts["seenAgain"],1)
        self.assertEqual(next(iter(new["items"].values()))["stableObservations"],2)
        self.assertEqual(len(new["items"]),1)

    def test_late_publication_and_partial_existing_bill_are_not_new_candidates(self):
        state, _, _, _=prepared()
        venue={"id":"hall","name":"Example Hall","city":"Example City"}
        artist={"id":"alpha","name":"Example A"}
        catalogue={**CAT,"venues":[venue],"artists":[artist],"events":[
            {"id":"existing","date":"2027-01-24","title":"Example A",
             "venueId":"hall","artistIds":["alpha"],"status":"confirmed",
             "officialUrl":"https://example.org/other"}]}
        report=discovery.build(REG,state,catalogue,DAY)
        self.assertEqual(report["candidates"],[])
        self.assertEqual(report["skipped"]["published_or_partial_bill"],1)
        # The original overlay keeps the names for lineup research.
        self.assertEqual(len(handoff.nominations(state,DAY)),1)
        catalogue["events"][0]["officialUrl"]=URL
        self.assertEqual(discovery.build(REG,state,catalogue,DAY)["candidates"],[])

    def test_place_conflict_stays_names_only_and_bad_detail_held(self):
        state,row,detail,_=prepared()
        # A separate site gives the same bill/date/venue but another city.
        reg={**REG,"items":{"other":{"status":"pending_review","candidate":{
            "date":row["date"],"name":row["title"],"leadArtist":row["title"],
            "city":"Another City","venue":row["venueHint"]}}}}
        self.assertEqual(discovery.build(reg,state,CAT,DAY)["candidates"],[])
        row["privateReviewHints"]=[{"cityDiffers":True}]
        self.assertNotIn("city",handoff.nominations(state,DAY)[0])
        self.assertEqual(discovery.build(REG,state,CAT,DAY)["candidates"],[])
        detail["issues"]=["INDEX_DETAIL_BILL_DIFFERENT"]
        self.assertEqual(discovery.build(REG,state,CAT,DAY)["candidates"],[])

    def test_terminal_decision_and_wrong_source_not_overwritten(self):
        state,_,_,entry=prepared()
        archived,_=discovery.apply(REG,state,CAT,DAY,NOW)
        row=next(iter(archived["items"].values()))
        row["status"]="rejected"
        self.assertEqual(discovery.build(archived,state,CAT,DAY)["candidates"],[])
        row["status"]="pending_review"
        row["candidate"]["source"]="other"
        with self.assertRaises(ValueError):
            discovery.build(archived,state,CAT,DAY)
