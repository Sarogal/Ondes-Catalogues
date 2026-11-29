"""Recover a missed Festivals Publisher after a trusted successful intake.

No editorial data, private tokens or publication writes. Only dispatch the
existing guarded Publisher with its normal publish mode when explicitly enabled.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from concerts_schedule_catchup import iso, request

REPO = "Sarogal/Ondes-Catalogues"
API = "https://api.github.com/repos/" + REPO
INTAKE = "grossesondes-festivals-private-intake-on-public-runners.yml"
PUBLISHER = "grossesondes-cloud-sync.yml"
INTAKE_NAME = "Grosses Ondes — moteur Festivals public, état privé protégé"
PUBLISHER_NAME = "Grosses Ondes — synchronisation cloud securisee"
PUBLISH_TITLE = "Festivals Publisher — publish"
PREVIEW_TITLE = "Festivals Publisher — preview"
PUBLISHER_PATH = ".github/workflows/" + PUBLISHER
HEARTBEAT_NAME = "Ondes — rattrapage autonome Festivals et Sorties enfants"
HEARTBEAT_PATH = ".github/workflows/ondes-national-schedule-catchup.yml"
CONCERT_HEARTBEAT_NAME = "Grosses Ondes — concerts, synchronisation cloud sécurisée"
CONCERT_HEARTBEAT_PATH = ".github/workflows/grossesondes-concerts-cloud-sync.yml"
GRACE = dt.timedelta(minutes=20)
RETRY = dt.timedelta(minutes=90)
PUBLISHER_SLOTS_UTC = ((10, 47), (17, 45))
SLOT_GRACE = dt.timedelta(minutes=45)
ACTIVE = {"requested", "queued", "in_progress", "pending", "waiting"}


def rows_for(rows, name, events, now):
    if not isinstance(rows, list):
        raise ValueError("Invalid workflow history")
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid workflow run")
        matches_name = row.get("name") == name
        if name == PUBLISHER_NAME:
            # GitHub exposes run-name in the name field for workflow_dispatch.
            # Bind aliases to the exact workflow path and trusted dispatch event.
            matches_name = row.get("path") == PUBLISHER_PATH and (
                matches_name or (row.get("event") == "workflow_dispatch"
                                 and row.get("name") in (PUBLISH_TITLE, PREVIEW_TITLE)))
        if (not matches_name or row.get("head_branch") != "main"
                or (row.get("head_repository") or {}).get("full_name") != REPO
                or row.get("event") not in events):
            continue
        stamp = iso(row.get("created_at"))
        if stamp > now + dt.timedelta(minutes=3):
            raise ValueError("Future workflow timestamp")
        if type(row.get("id")) is not int or row["id"] <= 0:
            raise ValueError("Invalid workflow run id")
        result.append((stamp, row))
    return sorted(result, key=lambda pair: pair[0], reverse=True)


def scheduled_rotation(targets, now, job_ok):
    """Check the latest elapsed independent Publisher slot.

    Called only after a trusted intake has already been processed. A
    successful publish-mode run after the slot satisfies it, regardless
    of trigger. Do not count previews, skipped prepare jobs or failures.
    """
    utc = now.astimezone(dt.timezone.utc)
    slots = [
        dt.datetime.combine((utc - dt.timedelta(days=offset)).date(),
                            dt.time(hour, minute, tzinfo=dt.timezone.utc))
        for offset in (0, 1) for hour, minute in PUBLISHER_SLOTS_UTC
    ]
    latest = max(slot for slot in slots if slot + SLOT_GRACE <= utc)
    # Check active/unknown states globally, including earlier starts.
    for _, pub in targets:
        if pub.get("status") in ACTIVE:
            return False, "publisher-already-active"
        if pub.get("status") != "completed":
            return False, "unknown-publisher-status"
    for stamp, pub in targets:
        if stamp < latest:
            continue
        if pub["event"] == "workflow_dispatch" and pub.get("display_title") != PUBLISH_TITLE:
            continue
        if pub.get("conclusion") == "success" and job_ok(pub["id"], "prepare"):
            return False, "publisher-rotation-already-processed"
        if now - stamp < RETRY:
            return False, "publisher-rotation-retry-grace"
    return True, "publisher-scheduled-rotation-missing"


def decide(intakes, publishers, now, job_ok):
    if now.tzinfo is None:
        raise ValueError("Timezone required")
    sources = rows_for(intakes, INTAKE_NAME,
                       {"schedule", "workflow_dispatch", "push"}, now)
    if not sources:
        return False, "no-trusted-intake"
    _, intake = sources[0]
    if intake.get("status") != "completed" or intake.get("conclusion") != "success":
        return False, "latest-intake-not-successful"
    finished = iso(intake.get("updated_at"))
    if finished < sources[0][0] or finished > now + dt.timedelta(minutes=3):
        raise ValueError("Invalid intake completion")
    if now - finished < GRACE:
        return False, "normal-chain-grace"
    if not job_ok(intake["id"], "watch"):
        return False, "intake-watch-not-successful"
    targets = rows_for(publishers, PUBLISHER_NAME,
                       {"schedule", "workflow_run", "workflow_dispatch", "push"}, now)
    for stamp, pub in targets:
        status = pub.get("status")
        if status in ACTIVE:
            return False, "publisher-already-active"
        if status != "completed":
            return False, "unknown-publisher-status"
        if stamp < finished:
            continue
        if (pub["event"] == "workflow_dispatch"
                and pub.get("display_title") != PUBLISH_TITLE):
            continue  # An explicit preview never satisfies publication recovery.
        if pub.get("conclusion") == "success" and job_ok(pub["id"], "prepare"):
            return scheduled_rotation(targets, now, job_ok)
        if now - stamp < RETRY:
            return False, "publisher-retry-grace"
    return True, "successful-intake-without-publisher"


def job_ok(token, run_id, name):
    # Fixed endpoint, numeric ID obtained from trusted same-repo run history.
    req = Request(API + f"/actions/runs/{run_id}/jobs?per_page=100",
                  headers={"Authorization": "Bearer " + token,
                           "Accept": "application/vnd.github+json",
                           "X-GitHub-Api-Version": "2022-11-28"})
    with urlopen(req, timeout=20) as response:
        raw = response.read(2_000_001)
        if response.status != 200 or len(raw) > 2_000_000:
            raise ValueError("Invalid jobs response")
    jobs = json.loads(raw)["jobs"]
    if not isinstance(jobs, list):
        raise ValueError("Invalid job list")
    matches = [j for j in jobs if j.get("name") == name]
    return len(matches) == 1 and matches[0].get("conclusion") == "success"


def trusted_heartbeat(payload):
    """Trusted existing main heartbeats only; never editorial authority."""
    if not isinstance(payload, dict):
        return False
    run = payload.get("workflow_run")
    if not isinstance(run, dict):
        return False
    repo = run.get("head_repository")
    trusted_source = (
        (run.get("name") == HEARTBEAT_NAME and run.get("path") == HEARTBEAT_PATH
         and run.get("event") == "schedule")
        or (run.get("name") == CONCERT_HEARTBEAT_NAME
            and run.get("path") == CONCERT_HEARTBEAT_PATH
            and run.get("event") in ("schedule", "workflow_run", "workflow_dispatch", "push"))
    )
    return (trusted_source and isinstance(repo, dict) and repo.get("full_name") == REPO
            and run.get("head_branch") == "main"
            and run.get("status") == "completed"
            and run.get("conclusion") == "success")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    event = os.getenv("GITHUB_EVENT_NAME")
    if (os.getenv("GITHUB_REPOSITORY") != REPO
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or event not in {"schedule", "push", "workflow_run"}):
        raise ValueError("Untrusted publisher recovery context")
    if event == "workflow_run":
        path = os.getenv("GITHUB_EVENT_PATH")
        if not path or not trusted_heartbeat(json.loads(Path(path).read_text(encoding="utf-8"))):
            raise ValueError("Untrusted publisher recovery heartbeat")
    if os.getenv("GROSSES_ONDES_CLOUD_SYNC") != "enabled":
        print("Publisher recovery disabled")
        return
    token = os.environ["GH_TOKEN"]
    histories = [request(token, API + "/actions/workflows/" + w +
                         "/runs?branch=main&per_page=40")["workflow_runs"]
                 for w in (INTAKE, PUBLISHER)]
    wake, reason = decide(*histories, dt.datetime.now(dt.timezone.utc),
                          lambda i, n: job_ok(token, i, n))
    print("Festivals Publisher recovery: " + reason + "; dispatch=" + str(wake))
    if wake and args.execute:
        request(token, API + "/actions/workflows/" + PUBLISHER + "/dispatches",
                {"ref": "main", "inputs": {"mode": "publish"}})
        print("Existing guarded Publisher dispatched; no direct publication.")


if __name__ == "__main__":
    main()
