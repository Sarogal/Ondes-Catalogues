import datetime as dt
import unittest
from pathlib import Path
from music_schedule_observation import (
    observe, trusted, REPO, SOURCE, SOURCES, INTAKE_SOURCE, FESTIVAL_PUBLISHER_SOURCE,
)

NOW = dt.datetime(2026, 12, 4, 9, 40, tzinfo=dt.timezone.utc)

def run(minutes, status="completed", event="schedule", **kw):
    stamp = (NOW-dt.timedelta(minutes=minutes)).isoformat()
    return dict({"head_branch":"main", "event":event, "status":status,
                 "conclusion":"success", "created_at":stamp, "updated_at":stamp}, **kw)

class MusicScheduleObservationTests(unittest.TestCase):
    def test_missing_and_grace(self):
        self.assertEqual(observe([], NOW), "missing_schedule_candidate")
        self.assertEqual(observe([], NOW-dt.timedelta(minutes=10)), "within_grace")
        self.assertEqual(observe([run(180)], NOW), "missing_schedule_candidate")

    def test_present_and_recent_manual(self):
        self.assertEqual(observe([run(30)], NOW), "scheduled_cycle_observed")
        self.assertEqual(observe([run(20,event="workflow_dispatch")], NOW), "recent_cycle")
        self.assertEqual(observe([run(75)], NOW), "recent_cycle")

    def test_all_active_runs_block_even_old(self):
        for status in ("requested","queued","in_progress","pending","waiting"):
            self.assertEqual(observe([run(30),run(1000,status=status)], NOW), "active_cycle")

    def test_unknown_clock_and_bad_inputs(self):
        self.assertEqual(observe([run(-10)], NOW), "clock_skew")
        self.assertEqual(observe([run(5,status="unknown")], NOW), "unknown_status")
        with self.assertRaises(ValueError):
            observe([run(5,updated_at="bad")], NOW)
        with self.assertRaises(ValueError):
            observe(["bad"], NOW)

    def test_unrelated_runs_never_count(self):
        self.assertEqual(observe([run(5,event="pull_request"),run(1,head_branch="dev")], NOW),
                         "missing_schedule_candidate")

    def test_trusted_wakeup(self):
        base={"name":SOURCE,"head_repository":{"full_name":REPO},"head_branch":"main",
              "event":"schedule","status":"completed","conclusion":"success"}
        for source in SOURCES:
            with self.subTest(source=source):
                self.assertTrue(trusted({"repository":{"full_name":REPO},
                                         "workflow_run":dict(base,name=source)}))
        for change in ({"event":"pull_request"},{"head_branch":"dev"},
                       {"conclusion":"failure"},{"head_repository":{"full_name":"other/repo"}},
                       {"name":"untrusted workflow"},{"name":[]},{"status":"in_progress"},
                       {"event":"workflow_dispatch"},{"event":"workflow_run"}):
            self.assertFalse(trusted({"repository":{"full_name":REPO},
                                      "workflow_run":dict(base,**change)}))

    def test_fixed_main_push_wakeups_and_intake_dispatch_only(self):
        base={"head_repository":{"full_name":REPO}, "head_branch":"main",
              "status":"completed", "conclusion":"success"}
        for event in ("push","workflow_dispatch"):
            for source in SOURCES:
                payload={"repository":{"full_name":REPO},
                         "workflow_run":dict(base,name=source,event=event)}
                expected = (source == INTAKE_SOURCE or
                            (source == FESTIVAL_PUBLISHER_SOURCE and event == "push"))
                self.assertEqual(trusted(payload),expected)
        for source in (INTAKE_SOURCE,FESTIVAL_PUBLISHER_SOURCE):
            for change in ({"head_branch":"feature"}, {"conclusion":"failure"},
                           {"head_repository":{"full_name":"other/repo"}},
                           {"event":"pull_request"}, {"status":"in_progress"}):
                row=dict(base,name=source,event="push")
                row.update(change)
                self.assertFalse(trusted({"repository":{"full_name":REPO},"workflow_run":row}))

    def test_workflow_wakeup_list_matches_python_allowlist(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/music-schedule-observation.yml"
        text = path.read_text(encoding="utf-8")
        section = text.split("  workflow_run:\n    workflows:\n",1)[1].split("\n    types:",1)[0]
        names = {line.strip()[2:].strip('"') for line in section.splitlines()}
        self.assertEqual(names, SOURCES)
        self.assertIn("    branches: [main]",text)

if __name__ == "__main__":
    unittest.main()
