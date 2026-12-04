"""Retry memory is private scheduling state and survives nominal refresh."""
import copy
import datetime as dt
import unittest

from scripts import music_targeted_review_attempts as attempts
from scripts import music_targeted_admission_plan as planner
from scripts import music_wikidata_protected_names as protected
from scripts import music_targeted_single_source_review as review
from test_music_targeted_single_source_review import inputs, directory, fresh, run
from test_music_targeted_admission_plan import DAY, lead, entry
from test_music_international_admission_contract import Q, M, WD
from test_music_wikidata_protected_names import prior, NOW


class TargetedReviewAttemptsTests(unittest.TestCase):
    def failed(self):
        args = inputs()
        raw = fresh()
        raw["claims"].pop("P136")
        out = run(args, directory(raw)[0])
        self.assertEqual(out["status"], "evidence_unconfirmed")
        self.assertEqual(out["registry"], args[2])
        return args, out["nameMemory"]

    def test_completed_failure_has_seven_day_hold(self):
        args, memory = self.failed()
        self.assertEqual(memory[attempts.FIELD][Q], {
            "attemptedOn": DAY.isoformat(),
            "retryOn": (DAY+dt.timedelta(days=7)).isoformat(),
            "outcome": "evidence_unconfirmed"})
        for days, expected in ((0, 0), (6, 0), (7, 1)):
            self.assertEqual(planner.plan(args[0], memory, args[2], args[3],
                today=DAY+dt.timedelta(days=days))["eligibleCandidates"], expected)

    def test_held_artist_does_not_monopolize_next_cycle(self):
        args, memory = self.failed()
        args[0]["items"]["two"] = lead("Other")
        memory["entries"]["two"] = entry("Other", "Q2")
        report = planner.plan(args[0], memory, args[2], args[3], today=DAY)
        self.assertEqual(report["candidates"][0]["wikidataIdHint"], "Q2")

    def test_reciprocal_candidate_does_not_block_single_source_lane(self):
        args = inputs()
        args[0]["items"]["two"] = lead("A Linked")
        args[0]["items"]["three"] = lead("A Linked", "2027-03-01")
        args[1]["entries"]["two"] = entry("A Linked", "Q2", [M])
        out = run(args, directory(fresh())[0])
        self.assertEqual(out["status"], "admission_proposed")
        self.assertEqual(out["nameMemory"], args[1])

    def test_fresh_link_failure_records_only_schedule(self):
        args = inputs()
        out = run(args, directory(WD)[0])
        self.assertEqual(out["status"], "reciprocal_required")
        self.assertEqual(out["nameMemory"][attempts.FIELD][Q]["outcome"], "reciprocal_required")
        self.assertEqual(out["nameMemory"]["entries"], args[1]["entries"])
        self.assertEqual(out["registry"], args[2])

    def test_transition_rejects_erasure_and_premature_retry(self):
        args, memory = self.failed()
        attempts.validate_transition(args[1], memory, qid=Q,
                                     outcome="evidence_unconfirmed", today=DAY)
        bad = copy.deepcopy(memory)
        bad["entries"].clear()
        with self.assertRaises(ValueError):
            attempts.validate_transition(args[1], bad, qid=Q,
                                         outcome="evidence_unconfirmed", today=DAY)
        with self.assertRaises(ValueError):
            attempts.record(memory, qid=Q, outcome="identity_unconfirmed", today=DAY)

    def test_nominal_refresh_preserves_memory_and_refreshes_once(self):
        args, memory = self.failed()
        req, calls = directory(fresh())
        day = DAY+dt.timedelta(days=7)
        refreshed = review.directory.build(args[0], day, prior=memory, request=req)
        self.assertEqual(len(calls), 3)
        self.assertEqual(refreshed[attempts.FIELD], memory[attempts.FIELD])
        self.assertEqual(review.directory.build(args[0], day+dt.timedelta(days=1),
            prior=refreshed, request=lambda _: self.fail("unexpected repeat"))["namesChecked"], 0)

    def test_normal_checkpoint_cannot_modify_retry_memory(self):
        old = prior()
        old["entries"] = inputs()[1]["entries"]
        old = attempts.record(old, qid=Q, outcome="identity_unconfirmed", today=DAY)
        new = copy.deepcopy(old)
        new.pop(attempts.FIELD)
        with self.assertRaises(ValueError):
            protected.validate_checkpoint(protected.git_store.encode(old),
                 protected.git_store.encode(new), now=NOW+1, reserved_at=NOW)
        protected.validate_checkpoint(protected.git_store.encode(old),
             protected.git_store.encode(old), now=NOW+1, reserved_at=NOW)
