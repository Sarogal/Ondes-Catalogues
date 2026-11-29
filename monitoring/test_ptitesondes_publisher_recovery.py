"""Offline incident simulations; no GitHub API or production writes."""
import datetime as dt
import unittest
from unittest.mock import patch
import os

import ptitesondes_publisher_recovery as r

NOW = dt.datetime(2026, 11, 29, 15, 0, tzinfo=dt.timezone.utc)


def row(i, time, workflow=r.PUBLISHER, event="schedule", status="completed",
        conclusion="success", title=None, repo=r.REPO):
    stamp = NOW.replace(hour=time[0], minute=time[1]).isoformat()
    return dict(id=i, path=".github/workflows/" + workflow, head_branch="main",
                head_repository={"full_name": repo}, event=event, status=status,
                conclusion=conclusion, display_title=title, created_at=stamp,
                updated_at=stamp)


def doc(*jobs):
    return {"total_count": len(jobs), "jobs": list(jobs)}


def j(name, conclusion="success", steps=()):
    return dict(name=name, conclusion=conclusion, steps=list(steps))


def s(name, conclusion="success", at=(13, 0)):
    return dict(name=name, conclusion=conclusion,
                started_at=NOW.replace(hour=at[0], minute=at[1]).isoformat())


def verified_noop():
    return doc(j("prepare", steps=[s(r.NOOP_VERIFY_STEP)]), j("deploy", "skipped"))


class Recovery(unittest.TestCase):
    def decision(self, sources=(), targets=(), jobs=None):
        return r.decide(list(sources), list(targets), NOW,
                        lambda i: (jobs or {})[i])

    def test_missed_scheduled_publisher(self):
        self.assertEqual(self.decision(), (True, "publisher-missing-or-failed"))

    def test_old_success_cannot_mask_missed_slot(self):
        self.assertTrue(self.decision(targets=[row(1, (9, 30))])[0])

    def test_scheduled_noop_counts(self):
        self.assertFalse(self.decision(targets=[row(1, (12, 30))],
                                       jobs={1: verified_noop()})[0])

    def test_manual_publish_noop_counts(self):
        self.assertFalse(self.decision(targets=[row(1, (13, 0), event="workflow_dispatch",
                                                       title=r.PUBLISH_TITLE)],
                                       jobs={1: verified_noop()})[0])

    def test_green_prepare_without_noop_attestation_does_not_count(self):
        target = row(1, (13, 0))
        for proof in (doc(j("prepare"), j("deploy", "skipped")),
                      doc(j("prepare", steps=[s(r.NOOP_VERIFY_STEP, "skipped")]),
                          j("deploy", "skipped")),
                      doc(j("prepare", steps=[s(r.NOOP_VERIFY_STEP)]),
                          j("deploy", "failure")),
                      doc(j("prepare"), j("deploy", steps=[s(r.VERIFY_STEP, "skipped")]))):
            self.assertTrue(self.decision(targets=[target], jobs={1: proof})[0])

    def test_preview_and_legacy_cannot_claim_verified_noop(self):
        for title in (r.PREVIEW_TITLE, None):
            target = row(1, (13, 0), event="workflow_dispatch", title=title)
            self.assertTrue(self.decision(targets=[target], jobs={1: verified_noop()})[0])

    def test_workflow_attestation_is_guarded_and_checks_committed_pair(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parents[1] /
                    ".github/workflows/ptitesondes-cloud-sync.yml").read_text()
        block = workflow.split("- name: " + r.NOOP_VERIFY_STEP, 1)[1].split("- name:", 1)[0]
        for proof in ("steps.decision.outputs.deploy == 'false'",
                      "vars.PTITESONDES_CLOUD_SYNC == 'enabled'",
                      "inputs.mode == 'publish'", "git diff --exit-code HEAD",
                      "python scripts/ptitesondes_pages_verify.py"):
            self.assertIn(proof, block)

    def test_preview_never_counts_or_blocks_retry(self):
        self.assertTrue(self.decision(targets=[row(1, (14, 55), event="workflow_dispatch",
                                                      title=r.PREVIEW_TITLE)])[0])

    def test_active_preview_still_retains_queue(self):
        self.assertEqual(self.decision(targets=[row(1, (14, 55), event="workflow_dispatch",
                     title=r.PREVIEW_TITLE, status="in_progress")]), (False, "publisher-active"))

    def test_legacy_dispatch_verified_deploy_counts(self):
        self.assertFalse(self.decision(targets=[row(1, (13, 0), event="workflow_dispatch")],
            jobs={1: doc(j("prepare"), j("deploy", steps=[s(r.VERIFY_STEP)]))})[0])

    def test_legacy_ambiguous_noop_does_not_count(self):
        self.assertTrue(self.decision(targets=[row(1, (13, 0), event="workflow_dispatch")],
                                       jobs={1: doc(j("prepare"), j("deploy", "skipped"))})[0])

    def test_failed_deploy_retried_only_after_grace(self):
        self.assertTrue(self.decision(targets=[row(1, (13, 0), conclusion="failure")])[0])
        self.assertEqual(self.decision(targets=[row(1, (14, 0), conclusion="failure")]),
                         (False, "publisher-retry-grace"))

    def test_skipped_prepare_not_a_success(self):
        self.assertTrue(self.decision(targets=[row(1, (13, 0))],
                                       jobs={1: doc(j("prepare", "skipped"))})[0])

    def test_places_write_after_old_publisher_needs_recovery(self):
        source = row(2, (13, 0), workflow=r.INTAKE)
        jobs = {2: doc(j("run-private", steps=[s(r.PLACE_STEP), s(r.OUTINGS_WRITE_STEP)]))}
        self.assertTrue(self.decision([source], [row(1, (12, 30))], jobs)[0])

    def test_outings_write_and_publisher_started_before_intake_end(self):
        source = row(2, (13, 0), workflow=r.INTAKE)
        source["updated_at"] = NOW.replace(hour=13, minute=5).isoformat()
        jobs = {2: doc(j("run-private", steps=[s(r.OUTINGS_STEP), s(r.OUTINGS_WRITE_STEP)])),
                1: verified_noop()}
        self.assertFalse(self.decision([source], [row(1, (13, 1))], jobs)[0])

    def test_intake_started_before_slot_but_persisted_after_it(self):
        source = row(2, (12, 0), workflow=r.INTAKE)
        source["updated_at"] = NOW.replace(hour=13, minute=5).isoformat()
        jobs = {2: doc(j("run-private", steps=[s(r.OUTINGS_STEP), s(r.OUTINGS_WRITE_STEP)]))}
        self.assertTrue(self.decision([source], [row(1, (12, 30))], jobs)[0])

    def test_latest_write_is_not_latest_creation(self):
        earlier = row(2, (12, 0), workflow=r.INTAKE)
        earlier["updated_at"] = NOW.replace(hour=14, minute=5).isoformat()
        later = row(3, (13, 0), workflow=r.INTAKE)
        jobs = {2: doc(j("run-private", steps=[s(r.OUTINGS_STEP, at=(14, 0)),
                                               s(r.OUTINGS_WRITE_STEP, at=(14, 0))])),
                3: doc(j("run-private", steps=[s(r.PLACE_STEP), s(r.OUTINGS_WRITE_STEP)]))}
        self.assertTrue(self.decision([later, earlier], [row(1, (13, 30))], jobs)[0])

    def test_recent_write_allows_normal_chain(self):
        source = row(2, (14, 50), workflow=r.INTAKE)
        jobs = {2: doc(j("run-private", steps=[s(r.OUTINGS_STEP, at=(14, 50)),
                                               s(r.OUTINGS_WRITE_STEP, at=(14, 50))]))}
        self.assertEqual(self.decision([source], jobs=jobs), (False, "normal-chain-grace"))

    def test_intake_preview_does_not_mask_missed_publisher(self):
        source = row(2, (14, 50), workflow=r.INTAKE)
        jobs = {2: doc(j("run-private", steps=[s(r.OUTINGS_STEP),
                                               s(r.OUTINGS_WRITE_STEP, "skipped")]))}
        self.assertTrue(self.decision([source], jobs=jobs)[0])

    def test_foreign_and_wrong_workflow_are_ignored(self):
        self.assertTrue(self.decision(targets=[row(1, (14, 50), repo="fork/repo"),
                                              row(2, (14, 50), workflow=r.INTAKE)])[0])

    def test_truncated_history_fails_closed(self):
        targets = [row(i, (13, 0), conclusion="failure") for i in range(1, 41)]
        self.assertEqual(self.decision(targets=targets), (False, "publisher-history-incomplete"))

    def test_incomplete_job_metadata_fails_closed(self):
        with self.assertRaises(ValueError):
            self.decision(targets=[row(1, (13, 0))], jobs={1: {"total_count": 2, "jobs": []}})

    def test_trusted_heartbeat_is_scheduled_same_repo_only(self):
        path, name = next(iter(r.HEARTBEATS.items()))
        run = row(1, (13, 0))
        run.update(path=path, name=name)
        payload = {"repository": {"full_name": r.REPO}, "workflow_run": run}
        self.assertTrue(r.trusted_heartbeat(payload))
        run["event"] = "push"
        self.assertFalse(r.trusted_heartbeat(payload))

    def test_jobs_http_response_reaches_publisher_decision(self):
        import json
        from unittest.mock import MagicMock
        import concerts_schedule_catchup as client
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps(verified_noop()).encode()
        with patch.object(client, "urlopen") as http:
            http.return_value.__enter__.return_value = response
            result = r.decide([], [row(1, (13, 0))], NOW,
                              lambda rid: r.request("dummy", r.API +
                                  f"/actions/runs/{rid}/jobs?per_page=30", response_key="jobs"))
            self.assertEqual(result, (False, "publisher-already-processed"))
            self.assertEqual(http.call_count, 1)

    def test_untrusted_event_cannot_touch_network(self):
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": r.REPO,
             "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "pull_request"}, clear=True),              patch.object(r, "request") as request, patch("sys.argv", ["recovery", "--execute"]):
            with self.assertRaises(ValueError):
                r.main()
            request.assert_not_called()

    def test_disabled_recovery_cannot_touch_network(self):
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": r.REPO,
             "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "schedule"}, clear=True),              patch.object(r, "request") as request, patch("sys.argv", ["recovery", "--execute"]):
            r.main()
            request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
