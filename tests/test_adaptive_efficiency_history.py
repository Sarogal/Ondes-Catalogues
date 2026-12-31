import copy
from datetime import timedelta, datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from automation.concerts import adaptive_efficiency_history as history
from automation.concerts import adaptive_concert_efficiency as efficiency
from automation.concerts import adaptive_result_journal as journal
from automation.concerts.adaptive_cost_checkpoint import CHECKPOINT, METRICS
import test_adaptive_concert_efficiency as fixtures

DAY = fixtures.DAY
SOURCES = fixtures.SOURCES


def cycle(when=fixtures.CURRENT, sources=SOURCES, ids=("a", "b", "c", "d"), day=DAY, old=(), evidence=()):
    metrics = fixtures.current(*ids)
    metrics["venueObservationAt"] = metrics["generatedAt"] = when
    state = journal.merge(None, [*old, metrics], [fixtures.fixtures.results(*evidence)], sources, day)
    report = efficiency.build(state, sources, metrics, day)
    return state, report, metrics


class HistoryTests(unittest.TestCase):
    def entry(self, *args, **kwargs):
        _, report, metrics = cycle(*args, **kwargs)
        return history.entry(report, metrics, kwargs.get("sources", SOURCES), kwargs.get("day", DAY))

    def test_exact_cost_and_idempotent_comparison(self):
        row = self.entry()
        initial = history.merge(None, [row], DAY)
        self.assertEqual(history.merge(initial, [row], DAY), initial)
        report = history.summarize(initial)
        p = report["partitions"][0]
        self.assertEqual(report["retainedCycles"], 1)
        self.assertEqual(p["measuredOptionalSlots"], 3)
        self.assertEqual(p["measuredOptionalCost"]["dispatches"], 9)
        self.assertEqual(p["measuredMandatoryCost"]["dispatches"], 3)
        self.assertEqual(p["optionalWithoutMeasuredAttemptInHistory"], ["concert:e"])
        self.assertEqual(p["reservedExplorationSlots"], 2)
        self.assertIsNone(report["causalGain"])
        self.assertFalse(report["selectionApplied"])

    def test_same_timestamp_conflicting_comparison_rejected(self):
        row = self.entry()
        state = history.merge(None, [row], DAY)
        tampered = {**row, "scanSlot": 2}
        with self.assertRaises(ValueError):
            history.merge(state, [tampered], DAY)
        self.assertEqual(state["cycles"], [row])

    def test_cycle_retention_and_rollback(self):
        row = self.entry()
        state = history.merge(None, [row], DAY)
        with self.assertRaises(ValueError):
            history.merge(state, [], DAY - timedelta(days=1))
        self.assertEqual(history.merge(state, [row], DAY + timedelta(days=91))["cycles"], [])

    def test_partition_by_registry_no_mixed_pool_comparison(self):
        first = self.entry()
        changed = copy.deepcopy(SOURCES)
        changed["venues"][0]["department"] = "33"
        second = self.entry("2026-12-31T12:00:00Z", sources=changed)
        out = history.summarize(history.merge(None, [first, second], DAY))
        self.assertEqual(out["retainedCycles"], 2)
        self.assertEqual([p["cycles"] for p in out["partitions"]], [1, 1])

    def test_distinct_cycles_report_actual_frequency(self):
        first = self.entry()
        second = self.entry("2026-12-31T12:00:00Z", ids=("b", "e", "d"))
        out = history.summarize(history.merge(None, [first, second], DAY))["partitions"][0]
        self.assertEqual(out["cycles"], 2)
        self.assertEqual(out["measuredOptionalSlots"], 5)
        self.assertEqual(out["sourceFrequency"]["actual"]["concert:b"], 2)
        self.assertEqual(out["optionalWithoutMeasuredAttemptInHistory"], [])

    def test_no_optional_cost_is_unknown(self):
        row = self.entry(ids=("d",))
        out = history.summarize(history.merge(None, [row], DAY))["partitions"][0]
        self.assertIsNone(out["measuredOptionalCost"])
        self.assertEqual(out["cyclesWithoutMeasuredOptional"], 1)
        self.assertEqual(out["measuredOptionalSlots"], 0)

    def test_overlapping_cohort_counts_not_summed(self):
        old = [fixtures.metrics("a", when) for when in fixtures.MATURE]
        evidence = [fixtures.event(1, fixtures.MATURE[0]), fixtures.event(2, fixtures.MATURE[1])]
        first = self.entry(old=old, evidence=evidence)
        second = self.entry("2026-12-31T12:00:00Z", old=old, evidence=evidence)
        out = history.summarize(history.merge(None, [first, second], DAY))["partitions"][0]
        self.assertEqual(out["latestMatureCohort"]["observedGitDeltas"], 2)
        self.assertEqual(out["cyclesWithPositiveEvidence"], 2)

    def test_reject_applied_or_mismatched_comparison(self):
        _, report, metrics = cycle()
        for change in ({"selectionApplied": True}, {"actualObservedOptional": []},
                       {"explorationSlots": 0}, {"proposedCoverageGroups": {}}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    history.entry({**report, **change}, metrics, SOURCES, DAY)

    def test_natural_run_stores_history_and_replay(self):
        state, _, metrics = cycle()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / history.INTAKE).mkdir(parents=True)
            (root / CHECKPOINT).write_text(json.dumps(state))
            (root / METRICS).write_text(json.dumps(metrics))
            now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
            self.assertTrue(efficiency.run(root, SOURCES, now))
            saved = (root / history.HISTORY).read_bytes()
            self.assertTrue(efficiency.run(root, SOURCES, now))
            self.assertEqual((root / history.HISTORY).read_bytes(), saved)
            report = json.loads((root / efficiency.REPORT).read_text())
            self.assertEqual(report["historySummary"]["retainedCycles"], 1)
            changed = copy.deepcopy(metrics)
            changed["venueScanSlot"] = 2
            with self.assertRaises(ValueError):
                history.record(root, efficiency.build(state, SOURCES, metrics, DAY), changed, SOURCES, DAY)
            self.assertEqual((root / history.HISTORY).read_bytes(), saved)

    def test_workflow_stages_only_private_history(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/"
                    "grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        self.assertEqual(workflow.count("git add --sparse -- automation/concerts/intake/adaptive-efficiency-history.json"), 1)
        self.assertNotIn("git add --sparse -- automation/concerts/intake/adaptive-efficiency-history.json.lock", workflow)
        self.assertIn("working-directory: confidential", workflow)


if __name__ == "__main__":
    unittest.main()
