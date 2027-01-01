import copy
from datetime import date
from fractions import Fraction
from pathlib import Path
import unittest

from automation.concerts import adaptive_concert_efficiency as efficiency
from automation.concerts import adaptive_result_journal as journal
from automation.common import adaptive_source_shadow as shadow
import test_adaptive_result_journal as fixtures

DAY = date(2026, 12, 31)
SOURCES = {"schema": "grossesondes.concert.sourcelist.v1",
           "venues": [{"id": sid, "name": "Agenda " + sid.upper(), "priority": priority,
                       "department": region}
                      for sid, priority, region in (("a", "P2", "34"), ("b", "P2", "30"),
                                                     ("c", "P2", "75"), ("d", "P1", "34"),
                                                     ("e", "P2", "59"))]}
MATURE = ["2026-12-10T10:00:00Z", "2026-12-11T10:00:00Z", "2026-12-12T10:00:00Z"]
CURRENT = "2026-12-31T10:00:00Z"


def metrics(sid, when, **kwargs):
    report = fixtures.metric(sid, when=when, **kwargs)
    report["generatedAt"] = when
    return report


def current(*sids):
    result = metrics(sids[0], CURRENT)
    result["venueSources"] = [metrics(s, CURRENT)["venueSources"][0] for s in sids]
    return result


def event(index, when, sid="a", **kwargs):
    return fixtures.evidence("event" + str(index), "candidate" + str(index),
                             source=sid, when=when, approval=f"{index:064x}", **kwargs)


class EfficiencyTests(unittest.TestCase):
    def build(self, other=(), evidence=(), latest=None):
        latest = current("a", "b", "c", "d") if latest is None else latest
        state = journal.merge(None, [*other, latest], [fixtures.results(*evidence)], SOURCES, DAY)
        before = copy.deepcopy(state)
        report = efficiency.build(state, SOURCES, latest, DAY)
        self.assertEqual(state, before)
        self.assertFalse(report["selectionApplied"])
        self.assertFalse(report["publicationAllowed"])
        self.assertIsNone(report["sourceRewards"])
        return report

    def test_unknown_neutral_and_control_identical(self):
        report = self.build([metrics("a", day) for day in MATURE])
        stat = report["sources"]["concert:a"]
        self.assertEqual(stat["positiveShadowBonus"], "0")
        self.assertIsNone(stat["observedGitYieldFloorPerDispatch"])
        self.assertEqual(stat["matureAttemptsWithoutAttributedDelta"], 3)
        self.assertEqual(report["controlOptional"], report["proposedOptional"])
        self.assertEqual(report["mandatoryUnchanged"], ["concert:d"])
        self.assertEqual(report["explorationSlots"], 2)

    def test_exact_mature_cost_and_positive_bonus(self):
        history = [metrics("a", when) for when in MATURE]
        # Failed attempts count in cost but never prove a result.
        history.append(metrics("a", "2026-12-13T10:00:00Z", status="source_error"))
        out = self.build(history, [event(1, MATURE[0]), event(2, MATURE[1])])
        stat = out["sources"]["concert:a"]
        self.assertEqual(stat["matureDispatches"], 12)
        self.assertEqual(stat["matureAttributedAttempts"], 2)
        self.assertEqual(stat["matureAttributedGitDeltas"], 2)
        self.assertEqual(stat["observedGitYieldFloorPerDispatch"], "1/6")
        self.assertEqual(stat["positiveShadowBonus"], "1/11")
        self.assertEqual(stat["matureDeploymentObservations"], 0)
        self.assertEqual(out["positiveEvidenceSources"], 1)
        self.assertEqual(len(out["proposedOptional"]), out["optionalComparisonLimit"])
        self.assertEqual(out["controlOptional"][:2], out["proposedOptional"][:2])

    def test_positive_evidence_changes_only_exploitation_proposal(self):
        out = self.build([metrics("c", when) for when in MATURE],
                         [event(1, MATURE[0], sid="c"), event(2, MATURE[1], sid="c")])
        self.assertEqual(out["controlOptional"][:2], out["proposedOptional"][:2])
        self.assertNotEqual(out["controlOptional"], out["proposedOptional"])
        self.assertEqual(out["proposedOptional"][-1], "concert:c")
        self.assertEqual(out["actualObservedOptional"], ["concert:a", "concert:b", "concert:c"])

    def test_many_events_one_attempt_not_enough(self):
        out = self.build([metrics("a", day) for day in MATURE],
                         [event(1, MATURE[0]), event(2, MATURE[0])])
        self.assertEqual(out["sources"]["concert:a"]["positiveShadowBonus"], "0")

    def test_bonus_capped_and_one_source_cannot_fill_exploration(self):
        out = self.build([metrics("a", day, requests=1) for day in MATURE],
                         [event(i, MATURE[i % 3]) for i in range(1, 21)])
        self.assertEqual(out["sources"]["concert:a"]["positiveShadowBonus"], "1/10")
        self.assertEqual(len(set(out["proposedOptional"])), len(out["proposedOptional"]))
        self.assertIn("concert:e", out["proposedOptional"][:2])

    def test_recent_or_unmatched_delta_never_increases_score(self):
        out = self.build([metrics("a", day) for day in MATURE],
                         [event(1, MATURE[0], slot=2), event(2, "2026-12-29T10:00:00Z")])
        self.assertEqual(out["positiveEvidenceSources"], 0)
        self.assertIsNone(out["sources"]["concert:a"]["observedGitYieldFloorPerDispatch"])

    def test_stale_results_outside_window(self):
        when = "2026-11-15T10:00:00Z"
        out = self.build([metrics("a", when)], [event(1, when)])
        self.assertEqual(out["sources"]["concert:a"]["matureAttributedGitDeltas"], 0)

    def test_current_unpersisted_measurement_refused(self):
        latest = current("a")
        state = journal.merge(None, [], [], SOURCES, DAY)
        with self.assertRaises(ValueError):
            efficiency.build(state, SOURCES, latest, DAY)

    def test_shadow_rank_bonus_validation(self):
        for bonus in ({"unknown": Fraction(1,10)}, {"a": Fraction(-1,10)},
                      {"a": Fraction(1,5)}, {"a": 0.1}):
            with self.assertRaises(ValueError):
                shadow.ranking({"rows": []}, {"a": {"mandatory": False, "group": "g", "method": "m"}},
                               1, DAY, evidence_bonus=bonus)

    def test_private_workflow_only_after_successful_cost_checkpoint(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/"
                    "grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        self.assertEqual(workflow.count("python -m automation.concerts.adaptive_concert_efficiency"), 1)
        self.assertIn('archivage poursuivi."\n            else\n              if ! (cd public && python -m automation.concerts.adaptive_concert_efficiency', workflow)
        self.assertIn("git add --sparse -- automation/concerts/intake/adaptive-efficiency-shadow.json", workflow)
        self.assertIn("--private-checkout ../confidential", workflow)


if __name__ == "__main__":
    unittest.main()
