import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from automation.concerts import adaptive_pilot_readiness as pilot
from automation.concerts import adaptive_efficiency_history as history
from automation.concerts import adaptive_concert_efficiency as efficiency
from automation.concerts import adaptive_result_journal as journal
import test_adaptive_concert_efficiency as fixtures

DAY = fixtures.DAY
SOURCES = {"schema": "grossesondes.concert.sourcelist.v1",
           "venues": [{"id": chr(i), "name": "Agenda " + chr(i).upper(), "priority": "P2",
                       "department": "34"} for i in range(ord("a"), ord("m"))]
                     + [{"id": "z", "name": "Agenda Z", "priority": "P1", "department": "30"}]}


def make_cycle(day, slot, trigger="schedule", minute=0, incomplete=False):
    when = datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(hours=(8, 14, 21)[slot], minutes=minute)
    expected = pilot.rotation(SOURCES, day, slot)
    selected = [s[8:] for s in expected] + ["z"]
    if incomplete:
        selected.pop(0)
    metrics = fixtures.current(*selected)
    metrics["venueObservationAt"] = metrics["generatedAt"] = when.isoformat()
    metrics["venueScanSlot"] = slot
    state = journal.merge(None, [metrics], [], SOURCES, day)
    report = efficiency.build(state, SOURCES, metrics, day)
    return history.entry(report, metrics, SOURCES, day, trigger), report


class ReadinessTests(unittest.TestCase):
    def assess(self, rows, report):
        state = history.merge(None, rows, DAY)
        return pilot.assess(state, report, SOURCES, rows[-1]["observedAt"], DAY)

    def test_push_manual_and_legacy_do_not_count(self):
        rows = [make_cycle(DAY, 0, "push")[0], make_cycle(DAY, 1, "workflow_dispatch")[0]]
        legacy, report = make_cycle(DAY, 2, "unknown")
        legacy.pop("trigger")
        out = self.assess(rows + [legacy], report)
        self.assertEqual(out["comparableScheduledCycles"], 0)
        self.assertFalse(out["activationAllowed"])
        self.assertIn("current_cycle_not_verified_scheduled", out["blockers"])
        self.assertEqual(history.merge(None, [legacy], DAY)["cycles"][0]["trigger"], "unknown")

    def test_scheduled_retries_one_cohort_only(self):
        first, _ = make_cycle(DAY, 0)
        second, report = make_cycle(DAY, 0, minute=5)
        out = self.assess([first, second], report)
        self.assertEqual(out["comparableScheduledCycles"], 1)
        self.assertIn("current_baseline_incomplete_or_replayed", out["blockers"])

    def test_incomplete_cost_measurement_not_comparable(self):
        row, report = make_cycle(DAY, 0, incomplete=True)
        out = self.assess([row], report)
        self.assertEqual(out["comparableScheduledCycles"], 0)
        self.assertFalse(out["observationThresholdsMet"])

    def test_full_fourteen_day_observation_still_no_activation(self):
        rows = []
        for delta in range(13, -1, -1):
            for slot in (0, 1, 2):
                row, report = make_cycle(DAY-timedelta(days=delta), slot)
                rows.append(row)
        out = self.assess(rows, report)
        self.assertTrue(out["observationThresholdsMet"])
        self.assertEqual(out["comparableScheduledCycles"], 42)
        self.assertEqual(out["distinctScheduledDays"], 14)
        self.assertEqual(out["optionalWithoutComparableMeasurement"], [])
        self.assertIsNone(out["boundedReplay"])
        self.assertIn("no_safe_same_department_replay", out["blockers"])
        self.assertFalse(out["activationAllowed"])
        self.assertIn("explicit_pilot_approval", out["stillRequired"])

    def test_registry_change_resets_comparison_pool(self):
        row, report = make_cycle(DAY, 0)
        new = copy.deepcopy(SOURCES)
        new["venues"][0]["department"] = "33"
        out = pilot.assess(history.merge(None, [row], DAY), report, new, row["observedAt"], DAY)
        self.assertEqual(out["comparableScheduledCycles"], 0)

    def test_single_swap_protects_prefix_and_department(self):
        baseline = ["concert:" + s for s in "abcdefg"]
        proposed = ["concert:" + s for s in "abcdefh"]
        stats = {"concert:h": {"utilityState": "positive_evidence", "positiveShadowBonus": "1/20",
                               "matureSuccessfulAttempts": 3, "matureAttributedAttempts": 2}}
        observed = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
        seen = {"concert:h": observed - timedelta(hours=25), "concert:g": observed - timedelta(hours=10)}
        result = pilot.bounded_replay(baseline, proposed, SOURCES, stats, seen, observed)
        self.assertEqual(result["protectedPrefix"], 4)
        self.assertEqual(result["hypotheticalOptionalOrder"], proposed)
        self.assertEqual(result["outgoing"], "concert:g")
        self.assertEqual(result["department"], "34")
        # A manual run also prevents a closely repeated hypothetical visit.
        self.assertIsNone(pilot.bounded_replay(baseline, proposed, SOURCES, stats, seen, observed,
                          all_seen={**seen, "concert:h": observed - timedelta(hours=2)}))
        self.assertIsNone(pilot.bounded_replay(baseline, proposed, SOURCES, stats,
                          {**seen, "concert:g": observed - timedelta(days=3)}, observed))
        changed = copy.deepcopy(SOURCES)
        changed["venues"][7]["department"] = "30"
        self.assertIsNone(pilot.bounded_replay(baseline, proposed, changed, stats, seen, observed))
        self.assertIsNone(pilot.bounded_replay(baseline, proposed, SOURCES, {}, seen, observed))

    def test_no_swap_of_protected_or_unmeasured_sources(self):
        baseline = ["concert:" + s for s in "abcdefg"]
        proposed = ["concert:" + s for s in "hbcdefg"]
        stats = {"concert:h": {"utilityState": "positive_evidence", "positiveShadowBonus": "1/20",
                               "matureSuccessfulAttempts": 3, "matureAttributedAttempts": 2}}
        observed = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
        seen = {"concert:h": observed - timedelta(hours=25), "concert:a": observed - timedelta(hours=10)}
        self.assertIsNone(pilot.bounded_replay(baseline, proposed, SOURCES, stats, seen, observed))
        self.assertIsNone(pilot.bounded_replay(baseline, ["concert:" + s for s in "abcdefh"], SOURCES,
                                             stats, seen, observed))

    def test_workflow_does_not_consume_readiness_as_selection(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/grossesondes-concerts-private-intake-on-public-runners.yml").read_text()
        self.assertIn('--trigger "${{ github.event_name }}"', workflow)
        self.assertNotIn("adaptive_pilot_readiness", (root / "automation/concerts/discover.py").read_text())
        self.assertNotIn("pilotReadiness", workflow)
        # Exact existing P2 rotation; the diagnostic also compares actual IDs.
        self.assertIn('max_p2=7, scan_slot=0', (root / "automation/concerts/discover.py").read_text())
        self.assertIn('((day.toordinal() + scan_slot) * max_p2) % len(p2)', (root / "automation/concerts/discover.py").read_text())


if __name__ == "__main__":
    unittest.main()
