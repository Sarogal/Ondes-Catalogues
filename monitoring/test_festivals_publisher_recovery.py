"""Offline recovery tests: no API requests or credentials."""
import datetime as dt
import json
import tempfile
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import festivals_publisher_recovery as r

NOW = dt.datetime(2026, 11, 28, 22, 30, tzinfo=dt.timezone.utc)


def row(name, ident, minutes, event="schedule", status="completed",
        conclusion="success", branch="main", repo=r.REPO, title=None):
    start = NOW - dt.timedelta(minutes=minutes)
    return {"name": name, "id": ident, "head_branch": branch,
            "head_repository": {"full_name": repo}, "event": event,
            "status": status, "conclusion": conclusion,
            "created_at": start.isoformat(),
            "updated_at": (start + dt.timedelta(minutes=4)).isoformat(),
            "display_title": title or name}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.intake = row(r.INTAKE_NAME, 1, 60, "workflow_dispatch")
        self.old = row(r.PUBLISHER_NAME, 2, 120)
        self.ok = lambda i, n: True

    def decide(self, pubs, sources=None, check=None):
        return r.decide([self.intake] if sources is None else sources,
                        pubs, NOW, check or self.ok)[0]

    def test_actual_missing_chain(self):
        self.assertTrue(self.decide([self.old]))

    def test_success_after_intake(self):
        self.assertFalse(self.decide([row(r.PUBLISHER_NAME, 3, 25, "workflow_run")]))

    def test_pending_publisher_never_duplicates(self):
        for status in r.ACTIVE:
            self.assertFalse(self.decide([row(r.PUBLISHER_NAME, 3, 10,
                                             status=status, conclusion=None)]))

    def test_grace(self):
        self.assertFalse(self.decide([], [row(r.INTAKE_NAME, 1, 10)]))

    def test_failed_intake(self):
        self.assertFalse(self.decide([], [row(r.INTAKE_NAME, 1, 60, conclusion="failure")]))

    def test_skipped_watch(self):
        self.assertFalse(self.decide([], check=lambda i, n: False))

    def test_skipped_prepare_not_success(self):
        source = row(r.INTAKE_NAME, 1, 180)
        target = row(r.PUBLISHER_NAME, 3, 100, "workflow_run")
        self.assertTrue(self.decide([target], [source], lambda i, n: n == "watch"))

    def test_retry_cooldown(self):
        self.assertFalse(self.decide([row(r.PUBLISHER_NAME, 3, 25, conclusion="failure")]))

    def test_preview_not_counted(self):
        self.assertTrue(self.decide([row(r.PUBLISHER_NAME, 3, 25, "workflow_dispatch",
                                        title="Festivals Publisher — preview")]))
        self.assertFalse(self.decide([row(r.PUBLISHER_NAME, 3, 25, "workflow_dispatch",
                                         title=r.PUBLISH_TITLE)]))

    def test_untrusted_sources(self):
        for kwargs in ({"repo": "fork/other"}, {"branch": "test"}, {"event": "pull_request"}):
            self.assertFalse(self.decide([], [row(r.INTAKE_NAME, 1, 60, **kwargs)]))

    def test_untrusted_publisher_does_not_satisfy(self):
        self.assertTrue(self.decide([row(r.PUBLISHER_NAME, 3, 25, repo="fork/other")]))

    def test_future_timestamp_refused(self):
        with self.assertRaises(ValueError):
            self.decide([], [row(r.INTAKE_NAME, 1, -10)])

    def test_disabled_and_untrusted_never_call_api(self):
        env = {"GITHUB_REPOSITORY": r.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "schedule", "GH_TOKEN": "dummy",
               "GROSSES_ONDES_CLOUD_SYNC": "disabled"}
        with patch.dict(os.environ, env), patch.object(sys, "argv", ["recovery", "--execute"]), patch.object(r, "request") as api:
            r.main()
            api.assert_not_called()
            with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request"}):
                with self.assertRaises(ValueError):
                    r.main()
            api.assert_not_called()

    def test_only_fixed_protected_dispatch(self):
        env = {"GITHUB_REPOSITORY": r.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "push", "GH_TOKEN": "dummy",
               "GROSSES_ONDES_CLOUD_SYNC": "enabled"}
        with patch.dict(os.environ, env), patch.object(sys, "argv", ["recovery", "--execute"]), patch.object(r, "request", side_effect=[{"workflow_runs": []}, {"workflow_runs": []}, None]) as api, patch.object(r, "decide", return_value=(True, "missing")):
            r.main()
            self.assertEqual(api.call_count, 3)
            self.assertEqual(api.call_args.args[1:], (r.API + "/actions/workflows/" + r.PUBLISHER + "/dispatches", {"ref": "main", "inputs": {"mode": "publish"}}))

    def heartbeat(self):
        return {"workflow_run": {"name": r.HEARTBEAT_NAME, "path": r.HEARTBEAT_PATH,
                "head_repository": {"full_name": r.REPO}, "head_branch": "main",
                "event": "schedule", "status": "completed", "conclusion": "success"}}

    def test_heartbeat_only_trusted_scheduled_main_success(self):
        self.assertTrue(r.trusted_heartbeat(self.heartbeat()))
        for key, value in (("name", "other"), ("path", "other.yml"),
                           ("head_repository", {"full_name": "fork/other"}),
                           ("head_branch", "test"), ("event", "pull_request"),
                           ("event", "workflow_dispatch"), ("status", "in_progress"),
                           ("conclusion", "failure")):
            with self.subTest(key=key, value=value):
                payload = self.heartbeat()
                payload["workflow_run"][key] = value
                self.assertFalse(r.trusted_heartbeat(payload))
        for payload in (None, {}, {"workflow_run": []}):
            self.assertFalse(r.trusted_heartbeat(payload))

    def test_heartbeat_context_rejects_before_api_and_runs_normal_decision(self):
        env = {"GITHUB_REPOSITORY": r.REPO, "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "workflow_run", "GH_TOKEN": "dummy",
               "GROSSES_ONDES_CLOUD_SYNC": "enabled"}
        with tempfile.TemporaryDirectory() as folder:
            event_path = Path(folder) / "event.json"
            env["GITHUB_EVENT_PATH"] = str(event_path)
            with patch.dict(os.environ, env), patch.object(sys, "argv", ["recovery", "--execute"]), patch.object(r, "request") as api:
                event_path.write_text(json.dumps({}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    r.main()
                api.assert_not_called()
                event_path.write_text(json.dumps(self.heartbeat()), encoding="utf-8")
                api.side_effect = [{"workflow_runs": []}, {"workflow_runs": []}]
                r.main()
                self.assertEqual(api.call_count, 2)  # no trusted intake, no dispatch

    def test_workflow_separation(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/grossesondes-festivals-publisher-recovery.yml").read_text()
        pub = (root / ".github/workflows/grossesondes-cloud-sync.yml").read_text()
        self.assertIn("contents: read", workflow)
        self.assertIn(r.HEARTBEAT_NAME, workflow)
        self.assertIn("types: [completed]", workflow)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", workflow)
        self.assertIn("github.event.workflow_run.event == 'schedule'", workflow)
        self.assertIn("actions: write", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("GROSSES_ONDES_CLOUD_SYNC == 'enabled'", workflow)
        self.assertIn("Festivals Publisher — {0}", pub)


if __name__ == "__main__":
    unittest.main()
