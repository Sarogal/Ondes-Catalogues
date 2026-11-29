"""Independent P'tites Ondes Publisher recovery; never admits or deploys data."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path

from concerts_schedule_catchup import iso, request
from ondes_schedule_catchup import ACTIVE, OUTINGS_STEP, OUTINGS_WRITE_STEP, REPO

API = "https://api.github.com/repos/" + REPO
INTAKE = "ptitesondes-private-intake-on-public-runners.yml"
PUBLISHER = "ptitesondes-cloud-sync.yml"
PUBLISH_TITLE = "P'tites Ondes Publisher — publish"
PREVIEW_TITLE = "P'tites Ondes Publisher — preview"
PLACE_STEP = "Attester la persistance de la recherche générique des lieux"
VERIFY_STEP = "Comparer les JSON réellement servis par GitHub Pages"
NOOP_VERIFY_STEP = "Attester les JSON Git et Pages sans nouveau déploiement"
SLOTS = ((9, 20), (12, 20), (16, 20), (20, 20))
GRACE = dt.timedelta(minutes=45)
RETRY = dt.timedelta(minutes=90)
HISTORY_LIMIT = 40
HEARTBEATS = {
    ".github/workflows/ondes-national-schedule-catchup.yml":
        "Ondes — rattrapage autonome Festivals et Sorties enfants",
    ".github/workflows/ptitesondes-places-schedule-recovery.yml":
        "P'tites Ondes — rattrapage indépendant des lieux permanents",
}


def trusted_heartbeat(payload):
    if not isinstance(payload, dict):
        return False
    run = payload.get("workflow_run")
    if not isinstance(run, dict):
        return False
    return (isinstance(payload.get("repository"), dict)
            and payload["repository"].get("full_name") == REPO
            and isinstance(run.get("head_repository"), dict)
            and run["head_repository"].get("full_name") == REPO
            and run.get("head_branch") == "main"
            and run.get("event") == "schedule"
            and run.get("status") == "completed"
            and run.get("conclusion") == "success"
            and run.get("path") in HEARTBEATS
            and run.get("name") == HEARTBEATS[run["path"]])


def trusted_rows(rows, workflow, events, now):
    if not isinstance(rows, list) or len(rows) > HISTORY_LIMIT:
        raise ValueError("Invalid run history")
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid run")
        if (row.get("path") != ".github/workflows/" + workflow
                or row.get("head_branch") != "main"
                or not isinstance(row.get("head_repository"), dict)
                or row["head_repository"].get("full_name") != REPO
                or row.get("event") not in events):
            continue
        stamp = iso(row.get("created_at"))
        if stamp > now + dt.timedelta(minutes=3):
            raise ValueError("Future workflow timestamp")
        if type(row.get("id")) is not int or row["id"] <= 0:
            raise ValueError("Invalid run id")
        result.append((stamp, row))
    return sorted(result, key=lambda item: item[0], reverse=True)


def job(doc, name):
    if (not isinstance(doc, dict) or not isinstance(doc.get("jobs"), list)
            or type(doc.get("total_count")) is not int
            or doc["total_count"] != len(doc["jobs"])
            or any(not isinstance(j, dict) for j in doc["jobs"])):
        raise ValueError("Incomplete job evidence")
    matches = [j for j in doc["jobs"] if j.get("name") == name]
    if len(matches) > 1:
        raise ValueError("Ambiguous job")
    return matches[0] if matches else {}


def step(j, name):
    steps = j.get("steps", [])
    if not isinstance(steps, list) or any(not isinstance(s, dict) for s in steps):
        raise ValueError("Invalid step evidence")
    matches = [s for s in steps if s.get("name") == name]
    if len(matches) > 1:
        raise ValueError("Ambiguous step")
    return matches[0] if matches else {}


def intake_write_at(row, read_jobs):
    j = job(read_jobs(row["id"]), "run-private")
    if j.get("conclusion") != "success":
        return None
    dispatch = step(j, OUTINGS_WRITE_STEP)
    if dispatch.get("conclusion") != "success":
        return None  # preview or non-persisted cycle
    if not any(step(j, name).get("conclusion") == "success"
               for name in (OUTINGS_STEP, PLACE_STEP)):
        return None
    # The existing intake dispatches before its own completion. Use the
    # post-persistence dispatch step start, not the later workflow updated_at.
    stamp = iso(dispatch.get("started_at"))
    if not iso(row["created_at"]) <= stamp <= iso(row["updated_at"]):
        raise ValueError("Invalid post-persistence timestamp")
    return stamp


def publish_success(row, read_jobs):
    if row.get("conclusion") != "success":
        return False
    title = row.get("display_title")
    manual = row["event"] == "workflow_dispatch"
    if manual and title == PREVIEW_TITLE:
        return False
    doc = read_jobs(row["id"])
    prepare = job(doc, "prepare")
    if prepare.get("conclusion") != "success":
        return False
    deploy = job(doc, "deploy")
    if (deploy.get("conclusion") == "success"
            and step(deploy, VERIFY_STEP).get("conclusion") == "success"):
        return True
    # A green prepare alone cannot distinguish a real no-op from drift
    # or disabled publication. Require the explicit non-preview attestation.
    return ((not manual or title == PUBLISH_TITLE)
            and deploy.get("conclusion") == "skipped"
            and step(prepare, NOOP_VERIFY_STEP).get("conclusion") == "success")


def decide(intakes, publishers, now, read_jobs):
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("Timezone required")
    now = now.astimezone(dt.timezone.utc)
    targets = trusted_rows(publishers, PUBLISHER,
                           {"schedule", "workflow_run", "workflow_dispatch", "push"}, now)
    for _, row in targets:
        if row.get("status") in ACTIVE:
            return False, "publisher-active"
        if row.get("status") != "completed":
            return False, "unknown-publisher-status"
    slots = [dt.datetime.combine((now - dt.timedelta(days=d)).date(),
                                 dt.time(h, m, tzinfo=dt.timezone.utc))
             for d in (0, 1) for h, m in SLOTS]
    due = max(s for s in slots if s + GRACE <= now)
    sources = trusted_rows(intakes, INTAKE,
                           {"schedule", "workflow_dispatch", "push"}, now)
    # The private queue may start before a slot and persist after it.
    # Compare completed writes, not creation order, and keep the latest.
    writes = []
    for stamp, row in sources:
        if row.get("status") != "completed" or row.get("conclusion") != "success":
            continue
        finished = iso(row.get("updated_at"))
        if finished < stamp or finished > now + dt.timedelta(minutes=3):
            raise ValueError("Invalid intake completion")
        if finished < due:
            continue
        write_at = intake_write_at(row, read_jobs)
        if write_at is None or write_at < due:
            continue
        if write_at > now:
            raise ValueError("Future private write")
        writes.append(write_at)
    if writes:
        latest_write = max(writes)
        if now - latest_write < GRACE:
            return False, "normal-chain-grace"
        due = max(due, latest_write)
    recent_attempt = False
    for stamp, row in targets:
        if stamp < due:
            break
        if row["event"] == "workflow_dispatch" and row.get("display_title") == PREVIEW_TITLE:
            continue
        if publish_success(row, read_jobs):
            return False, "publisher-already-processed"
        recent_attempt |= now - stamp < RETRY
    if recent_attempt:
        return False, "publisher-retry-grace"
    if len(publishers) == HISTORY_LIMIT and (not targets or targets[-1][0] >= due):
        return False, "publisher-history-incomplete"
    return True, "publisher-missing-or-failed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    event = os.getenv("GITHUB_EVENT_NAME")
    if (os.getenv("GITHUB_REPOSITORY") != REPO
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or event not in {"schedule", "workflow_run"}):
        raise ValueError("Untrusted recovery context")
    if event == "workflow_run":
        if not trusted_heartbeat(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))):
            raise ValueError("Untrusted heartbeat")
    if os.getenv("PTITESONDES_CLOUD_SYNC") != "enabled":
        print("Publisher recovery disabled")
        return
    token = os.environ["GH_TOKEN"]
    histories = [request(token, API + "/actions/workflows/" + w +
                         "/runs?branch=main&per_page=" + str(HISTORY_LIMIT))["workflow_runs"]
                 for w in (INTAKE, PUBLISHER)]
    wake, reason = decide(*histories, dt.datetime.now(dt.timezone.utc),
                          lambda rid: request(token, API + f"/actions/runs/{rid}/jobs?per_page=30", response_key="jobs"))
    print("P'tites Ondes Publisher recovery: " + reason + "; dispatch=" + str(wake))
    if wake and args.execute:
        request(token, API + "/actions/workflows/" + PUBLISHER + "/dispatches",
                {"ref": "main", "inputs": {"mode": "publish"}})
        print("Existing guarded Publisher dispatched; no direct publication.")


if __name__ == "__main__":
    main()
