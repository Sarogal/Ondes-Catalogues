"""Offline tests, no credentials or network."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import festivals_intake_recovery as r

NOW = dt.datetime(2026, 11, 29, 12, 18, tzinfo=dt.timezone.utc)


def row(stamp, ident=1, **kwargs):
    return dict({"id": ident, "name": r.INTAKE_NAME, "head_branch": "main",
                 "head_repository": {"full_name": r.REPO}, "event": "schedule",
                 "status": "completed", "conclusion": "success",
                 "created_at": stamp}, **kwargs)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.old = row("2026-11-28T23:58:02Z")
        self.ok = lambda i, n: True

    def test_real_missing_morning_slot(self):
        self.assertEqual(r.decide([self.old], NOW, self.ok),
                         (True, "intake-slot-missing-or-failed"))
        before = dt.datetime(2026, 11, 29, 7, 53, tzinfo=dt.timezone.utc)
        self.assertFalse(r.decide([self.old], before, self.ok)[0])
        self.assertTrue(r.decide([self.old], before + dt.timedelta(minutes=1), self.ok)[0])

    def test_national_catchup_already_worked(self):
        new = row("2026-11-29T08:00:00Z", 2, event="workflow_dispatch")
        self.assertFalse(r.decide([self.old, new], NOW, self.ok)[0])
        self.assertTrue(r.decide([self.old, new], NOW, lambda i, n: i != 2)[0])

    def test_active_or_unknown_never_duplicates(self):
        for status in r.ACTIVE | {"unknown"}:
            for stamp in ("2026-11-29T06:00:00Z", "2026-11-29T11:50:00Z"):
                active = row(stamp, 2, status=status, conclusion=None)
                self.assertFalse(r.decide([self.old, active], NOW, self.ok)[0])

    def test_failure_cooldown(self):
        failed = row("2026-11-29T11:50:00Z", 2, conclusion="failure")
        self.assertFalse(r.decide([self.old, failed], NOW, self.ok)[0])
        self.assertTrue(r.decide([self.old, failed], NOW + dt.timedelta(hours=2), self.ok)[0])

    def test_untrusted_and_empty_history(self):
        self.assertFalse(r.decide([], NOW, self.ok)[0])
        for override in ({"head_repository": {"full_name": "fork/other"}},
                         {"head_branch": "test"}, {"event": "pull_request"},
                         {"name": "unrelated"}):
            fake = row("2026-11-29T08:00:00Z", 2, **override)
            self.assertTrue(r.decide([self.old, fake], NOW, self.ok)[0])
            self.assertFalse(r.decide([fake], NOW, self.ok)[0])

    def test_future_timestamp_refused(self):
        with self.assertRaises(ValueError):
            r.decide([row("2026-11-29T12:30:00Z")], NOW, self.ok)

    def heartbeat(self):
        return {"repository": {"full_name": r.REPO}, "workflow_run": {
            "name": r.SOURCE, "path": r.SOURCE_PATH, "head_branch": "main",
            "head_repository": {"full_name": r.REPO}, "event": "schedule",
            "status": "completed", "conclusion": "success"}}

    def test_only_trusted_heartbeat_no_cycle(self):
        self.assertTrue(r.trusted(self.heartbeat()))
        for key, value in (("event", "workflow_run"), ("event", "pull_request"),
                           ("head_branch", "test"), ("path", "other"),
                           ("conclusion", "failure"), ("status", "in_progress"),
                           ("head_repository", {"full_name": "fork/other"})):
            p = self.heartbeat()
            p["workflow_run"][key] = value
            self.assertFalse(r.trusted(p))
        p = self.heartbeat()
        p["repository"] = {"full_name": "fork/other"}
        self.assertFalse(r.trusted(p))

    def test_dispatch_fixed_target_only(self):
        env = {"GITHUB_REPOSITORY": r.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "push", "GH_TOKEN": "dummy"}
        with patch.dict(os.environ, env), patch.object(sys, "argv", ["recovery", "--execute"]), patch.object(r, "request", side_effect=[{"workflow_runs": []}, None]) as api, patch.object(r, "decide", return_value=(True, "missing")):
            r.main()
            self.assertEqual(api.call_count, 2)
            self.assertEqual(api.call_args.args[1:], (r.API + "/actions/workflows/" + r.INTAKE + "/dispatches", {"ref": "main", "inputs": {"phase": "catchup"}}))

    def test_bad_context_never_calls_api(self):
        env = {"GITHUB_REPOSITORY": r.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "pull_request", "GH_TOKEN": "dummy"}
        with patch.dict(os.environ, env), patch.object(sys, "argv", ["recovery", "--execute"]), patch.object(r, "request") as api:
            with self.assertRaises(ValueError):
                r.main()
            api.assert_not_called()
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "event.json"
                path.write_text(json.dumps({}), encoding="utf-8")
                with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_run", "GITHUB_EVENT_PATH": str(path)}):
                    with self.assertRaises(ValueError):
                        r.main()
                api.assert_not_called()

    def test_shared_lock_and_readonly_pr(self):
        root = Path(__file__).resolve().parents[1] / ".github/workflows"
        fallback = (root / "grossesondes-festivals-intake-recovery.yml").read_text()
        national = (root / "ondes-national-schedule-catchup.yml").read_text()
        self.assertIn("group: ondes-national-schedule-catchup", national)
        self.assertIn("group: ondes-national-schedule-catchup", fallback)
        self.assertIn("cancel-in-progress: false", fallback)
        self.assertIn("actions: write", fallback)
        self.assertIn("contents: read", fallback)
        self.assertNotIn("pull_request_target", fallback)


if __name__ == "__main__":
    unittest.main()
