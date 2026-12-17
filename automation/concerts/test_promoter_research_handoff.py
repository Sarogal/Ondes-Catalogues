"""Offline checks for producer research-only nominations."""
import copy
import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organizer_feedback_cycle as cycle
import promoter_research_handoff as handoff
import promoter_agenda_probe as p
import open_world_musicbrainz as mb
import open_world_frontier as frontier

DAY = dt.date(2026, 12, 17)
URL = p.promoter.BASE + "example/"
REG = {"schema": "grossesondes.concert.intake.v1", "items": {}}
CAT = {"schemaVersion": 1, "artists": [], "venues": [], "events": []}


def fixture(title="Example A + Example B + Example C"):
    row = {"sourceUrl": URL, "title": title, "date": "2027-01-24",
           "venueHint": "Example Hall", "cityHint": "Example City",
           "sensitiveNotice": False, "publicationAllowed": False,
           "exactCatalogueTitleHints": [], "privateReviewHints": []}
    sig = p.index_signature(row)
    detail = dict(row, issues=[], genreToConfirm=True)
    entry = {"indexSignature": sig, "lastAttemptStatus": "read",
             "lastReadOn": DAY.isoformat(), "lastAttemptOn": DAY.isoformat(),
             "lastRead": detail}
    snapshot = {"schema": "grossesondes.concert.promoter-agenda-review.v1",
                "source": p.promoter.BASE, "asOf": DAY.isoformat(),
                "publicationAllowed": False, "approvalsProposed": 0,
                "rows": [row], "indexSignatures": {URL: sig},
                "detailHistory": {URL: entry}}
    state = {"schema": cycle.SCHEMA, "publicationAllowed": False,
             "approvalsProposed": 0, "sources": {"producer": {
                 "attemptedOn": DAY.isoformat(), "status": "read", "snapshot": snapshot}}}
    return state, row, detail, entry


class PromoterResearchHandoffTests(unittest.TestCase):
    def test_existing_research_workers_receive_entire_bill_without_authority(self):
        state, _, _, _ = fixture()
        original = copy.deepcopy(REG)
        result = handoff.overlay(REG, state, DAY)
        self.assertEqual(REG, original)
        self.assertEqual(len(result["items"]), 1)
        record = next(iter(result["items"].values()))
        candidate = record["candidate"]
        self.assertTrue(record["researchOnly"])
        self.assertFalse(candidate["publicationAllowed"])
        self.assertFalse(candidate["sourceAuthorityVerified"])
        self.assertFalse(candidate["officialDetailFound"])
        for field in ("officialArtistNames", "sourceUrl", "classification"):
            self.assertNotIn(field, candidate)
        self.assertNotIn("stableObservations", record)
        self.assertEqual(set(mb.candidate_names(result, DAY).values()),
                         {"Example A", "Example B", "Example C"})
        graph = frontier.build(CAT, result, DAY)
        self.assertEqual({a["name"] for a in graph["artistResearch"]},
                         {"Example A", "Example B", "Example C"})
        self.assertTrue(all(a["researchOnly"] for a in graph["artistResearch"]))

    def test_single_event_titles_placeholders_and_ambiguous_labels_held(self):
        for title in ("Festival de Test", "Example + TBA",
                      "Example + Example", "Example ft. Guest + Other",
                      "Example + [Guest]", "Example + X / Y",
                      "Example + Other + Special Guest",
                      " + ".join(f"Band {i}" for i in range(13))):
            state, _, _, _ = fixture(title)
            self.assertEqual(handoff.nominations(state, DAY), [], title)

    def test_disagreeing_detail_date_bill_or_status_held(self):
        for mutation in (
                lambda row, detail, entry: detail.update(title="Example A + Example B"),
                lambda row, detail, entry: detail.update(date="2027-01-25"),
                lambda row, detail, entry: detail.update(issues=["INDEX_DETAIL_BILL_DIFFERENT"]),
                lambda row, detail, entry: detail.update(cityHint="Different City"),
                lambda row, detail, entry: entry.update(lastAttemptStatus="detail_held"),
                lambda row, detail, entry: row.update(title="Changed + Other")):
            state, row, detail, entry = fixture()
            mutation(row, detail, entry)
            self.assertEqual(handoff.nominations(state, DAY), [])

    def test_stale_snapshot_or_old_detail_not_forwarded(self):
        state, _, _, entry = fixture()
        self.assertEqual(handoff.nominations(state, DAY+dt.timedelta(days=1)), [])
        entry.update(lastReadOn="2026-12-01", lastAttemptOn="2026-12-01")
        self.assertEqual(handoff.nominations(state, DAY), [])
        state, _, _, entry = fixture()
        entry.update(lastReadOn="2026-12-10", lastAttemptOn="2026-12-10")
        self.assertEqual(len(handoff.nominations(state, DAY)), 1)
        state["sources"]["producer"]["status"] = "held"
        self.assertEqual(handoff.nominations(state, DAY), [])

    def test_city_conflict_only_names_not_location(self):
        state, row, _, _ = fixture()
        row["privateReviewHints"] = [{"cityDiffers": True}]
        result = handoff.nominations(state, DAY)
        self.assertEqual(len(result), 1)
        self.assertNotIn("venue", result[0])
        self.assertNotIn("city", result[0])

    def test_exact_published_match_not_reseeded(self):
        state, row, _, _ = fixture()
        row["exactCatalogueTitleHints"] = ["event"]
        self.assertEqual(handoff.nominations(state, DAY), [])

    def test_colliding_registry_entry_rejected_without_mutating_inputs(self):
        state, _, _, _ = fixture()
        cid = handoff.nominations(state, DAY)[0]["candidateId"]
        registry = dict(REG, items={cid: {"status": "rejected"}})
        before = copy.deepcopy(registry)
        with self.assertRaises(ValueError):
            handoff.overlay(registry, state, DAY)
        self.assertEqual(registry, before)

    def test_dated_description_can_nominate_singleton_and_support_names(self):
        for names in (["Example A"], ["Example A", "Example B", "Example C"]):
            state, _, detail, _ = fixture("Example A")
            detail.update(explicitDescriptionBillHints=names,
                          descriptionBillScope="dated_event_paragraph_research_only",
                          fullBillVerified=False)
            result = handoff.overlay(REG, state, DAY)
            self.assertEqual(set(mb.candidate_names(result, DAY).values()), set(names))
            self.assertEqual(REG["items"], {})

    def test_inconsistent_or_unscoped_description_hints_held(self):
        for hints, scope, verified in (
                (["Unrelated", "Example B"], "dated_event_paragraph_research_only", False),
                (["Example A", "TBA"], "dated_event_paragraph_research_only", False),
                (["Example A", "Example B"], "biography", False),
                (["Example A", "Example B"], "dated_event_paragraph_research_only", True),
                (["Example A", "Example A"], "dated_event_paragraph_research_only", False)):
            state, _, detail, _ = fixture("Example A")
            detail.update(explicitDescriptionBillHints=hints, descriptionBillScope=scope,
                          fullBillVerified=verified)
            self.assertEqual(handoff.nominations(state, DAY), [])

    def test_description_does_not_override_multiartist_title(self):
        state, _, detail, _ = fixture("Example A + Example B")
        detail.update(explicitDescriptionBillHints=["Example A", "Example B", "Example C"],
                      descriptionBillScope="dated_event_paragraph_research_only",
                      fullBillVerified=False)
        self.assertEqual(handoff.nominations(state, DAY), [])
