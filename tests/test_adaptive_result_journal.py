import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

from automation.concerts import adaptive_result_journal as journal, intake_metrics
from automation.concerts.adaptive_source_results import SCHEMA
from automation.common.source_transport_observation import new_cost

DAY = date(2026, 12, 31)
WHEN = "2026-12-29T10:00:00+00:00"
SOURCES = {"schema": "grossesondes.concert.sourcelist.v1",
           "venues": [{"id": "a", "name": "Agenda A"}, {"id": "b", "name": "Agenda B"}]}


def metric(source="a", when=WHEN, slot=0, status="fetched", requests=3):
    cost = new_cost()
    cost["kinds"]["root"].update(logicalCalls=1, dispatches=requests, elapsedMs=50)
    return {"schema": "grossesondes.concert.intake.metrics.v1", "venueObservationAt": when,
            "venueScanSlot": slot, "venueSources": [{"name": "Agenda " + source.upper(),
              "sourceId": source, "status": status, "transportObservation": cost}]}


def evidence(eid="event", candidate="candidate", source="a", when=WHEN, slot=0,
             approval="b"*64, deployed=False):
    return {"eventId": eid, "candidateId": candidate, "sourceId": source,
            "firstObservedAt": when, "firstScanSlot": slot, "reviewedAt": "2026-12-30",
            "candidateIdentityDigest": "a"*64, "approvalDigest": approval,
            "catalogueObserved": True, "alsoObservedInSuppliedDeployment": deployed}


def results(*rows):
    return {"schema": SCHEMA, "sourceAttributedDeltas": len(rows), "publicationAllowed": False,
            "sourceRewards": None, "deploymentCompared": True, "evidence": list(rows)}


class ResultJournalTests(unittest.TestCase):
    def merge(self, previous=None, metrics=(), reports=(), day=DAY):
        inputs = (previous, list(metrics), list(reports), SOURCES, day)
        before = copy.deepcopy(inputs)
        out = journal.merge(*inputs)
        self.assertEqual(inputs, before)
        return out

    def summary(self, state):
        result = journal.summarize(state)
        self.assertIsNone(result["sourceRewards"])
        self.assertFalse(result["publicationAllowed"])
        return result

    def test_two_events_one_attempt_cost_once(self):
        report = results(evidence(), evidence("event2", "candidate2", approval="c"*64))
        state = self.merge(metrics=[metric()], reports=[report])
        totals = self.summary(state)["sources"]["a"]
        self.assertEqual(totals["dispatches"], 3)
        self.assertEqual(totals["measuredAttempts"], 1)
        self.assertEqual(totals["deltasWithMatchingAttempt"], 2)
        self.assertEqual(totals["attemptsWithAttributedDelta"], 1)
        self.assertEqual(self.merge(state, [metric()], [report]), state)

    def test_catalogue_and_deployment_upgrade_not_duplicate(self):
        state = self.merge(metrics=[metric()], reports=[results(evidence())])
        upgraded = self.merge(state, reports=[results(evidence(deployed=True))])
        self.assertEqual(self.summary(upgraded)["uniqueEventsEverObserved"], 1)
        self.assertEqual(self.summary(upgraded)["sources"]["a"]["deploymentObservationsWithMatchingAttempt"], 1)
        self.assertEqual(self.merge(upgraded, reports=[results(evidence())]), upgraded)

    def test_late_exact_attempt_arrival(self):
        state = self.merge(reports=[results(evidence())])
        self.assertEqual(self.summary(state)["sources"]["a"]["deltasWithoutRetainedMatchingAttempt"], 1)
        linked = self.merge(state, metrics=[metric()])
        self.assertEqual(self.summary(linked)["sources"]["a"]["deltasWithMatchingAttempt"], 1)

    def test_wrong_slot_or_time_no_match(self):
        for row in (metric(slot=1), metric(when="2026-12-29T10:00:01Z")):
            state = self.merge(metrics=[row], reports=[results(evidence())])
            self.assertEqual(self.summary(state)["sources"]["a"]["deltasWithoutRetainedMatchingAttempt"], 1)

    def test_timezone_same_instant_matches(self):
        state = self.merge(metrics=[metric(when="2026-12-29T11:00:00+01:00")],
                           reports=[results(evidence())])
        self.assertEqual(self.summary(state)["sources"]["a"]["deltasWithMatchingAttempt"], 1)

    def test_legacy_absent_slot_is_unknown(self):
        row = metric()
        row.pop("venueScanSlot")
        state = self.merge(metrics=[row], reports=[results(evidence())])
        self.assertEqual(state["attempts"], [])
        self.assertNotIn("dispatches", self.summary(state)["sources"]["a"])

    def test_failed_or_zero_dispatch_not_matched(self):
        for row in (metric(status="source_error"), metric(requests=0)):
            state = self.merge(metrics=[row], reports=[results(evidence())])
            totals = self.summary(state)["sources"]["a"]
            self.assertEqual(totals["measuredAttempts"], 1)
            self.assertEqual(totals["deltasWithoutRetainedMatchingAttempt"], 1)

    def test_duplicate_sources_and_invalid_transport_omit(self):
        row = metric()
        row["venueSources"] *= 2
        malformed = metric()
        malformed["venueSources"][0]["transportObservation"]["kinds"]["root"]["dispatches"] = True
        self.assertEqual(self.merge(metrics=[row, malformed])["attempts"], [])

    def test_conflicting_cost_or_reused_slot_fails_closed(self):
        state = self.merge(metrics=[metric()])
        for row in (metric(requests=4), metric(slot=2)):
            with self.assertRaisesRegex(ValueError, "Conflicting attempt"):
                self.merge(state, metrics=[row])

    def test_conflicting_source_or_approval_never_recredits(self):
        state = self.merge(reports=[results(evidence())])
        for row in (evidence(source="b"), evidence(approval="c"*64)):
            with self.assertRaisesRegex(ValueError, "Conflicting event attribution"):
                self.merge(state, reports=[results(row)])

    def test_same_candidate_under_new_event_id_conflicts(self):
        state = self.merge(reports=[results(evidence())])
        with self.assertRaisesRegex(ValueError, "Conflicting event identity"):
            self.merge(state, reports=[results(evidence(eid="new", approval="c"*64))])

    def test_attempt_retention_event_tombstone_and_replay(self):
        state = self.merge(metrics=[metric()], reports=[results(evidence())])
        later = DAY + timedelta(days=95)
        retained = self.merge(state, metrics=[metric()], reports=[results(evidence())], day=later)
        self.assertEqual(retained["attempts"], [])
        self.assertEqual(self.summary(retained)["uniqueEventsEverObserved"], 1)
        self.assertEqual(self.merge(retained, reports=[results(evidence())], day=later), retained)
        with self.assertRaises(ValueError):
            self.merge(retained, reports=[results(evidence(source="b"))], day=later)

    def test_future_and_rollback_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Future attempt"):
            self.merge(metrics=[metric(when="2027-01-02T10:00:00Z")])
        state = self.merge()
        with self.assertRaisesRegex(ValueError, "clock rollback"):
            self.merge(state, day=DAY-timedelta(days=1))

    def test_missing_result_not_zero_utility(self):
        state = self.merge(metrics=[metric("a"), metric("b")])
        report = self.summary(state)
        self.assertEqual(report["retainedMeasuredAttempts"], 2)
        self.assertNotIn("deltasWithMatchingAttempt", report["sources"]["a"])
        self.assertIsNone(report["sourceRewards"])

    def test_bad_evidence_never_records_deployment(self):
        row = results(evidence(deployed=True))
        row["deploymentCompared"] = False
        with self.assertRaisesRegex(ValueError, "Deployment not compared"):
            self.merge(reports=[row])

    def test_atomic_concurrent_replay_and_conflict_preserves_file(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "private-journal.json"
            def update():
                return journal.update_private(p, [metric()], [results(evidence())], SOURCES, DAY)
            with ThreadPoolExecutor(max_workers=4) as executor:
                reports = list(executor.map(lambda _: update(), range(8)))
            self.assertTrue(all(r == reports[0] for r in reports))
            before = p.read_bytes()
            with self.assertRaises(ValueError):
                journal.update_private(p, [metric(requests=4)], [], SOURCES, DAY)
            self.assertEqual(p.read_bytes(), before)

    def test_intake_metrics_retains_observed_slot_without_inference(self):
        bare = {"schema": "grossesondes.concert.discovery.v1", "candidates": [],
                "generatedAt": WHEN, "venueChecks": []}
        reg = {"schema": "grossesondes.concert.intake.v1", "items": {}}
        for slot, expected in ((2, 2), (True, None), (None, None)):
            discovery = {**bare, "scanSlot": slot}
            out = intake_metrics.build(discovery, bare, reg, {"results":[]},
                                       {"needsReview":[]}, [], WHEN)
            self.assertEqual(out["venueObservationAt"], WHEN)
            self.assertEqual(out["venueScanSlot"], expected)
