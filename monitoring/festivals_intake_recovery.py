"""Secondary Festivals-only intake recovery; no private access or publication."""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
from pathlib import Path

from festivals_publisher_recovery import (
    REPO, API, INTAKE, INTAKE_NAME, ACTIVE, RETRY, rows_for, job_ok, request,
)
from ondes_schedule_catchup import FESTIVAL_SLOTS_UTC

SOURCE = "Grosses Ondes — rattrapage indépendant du Publisher Festivals"
SOURCE_PATH = ".github/workflows/grossesondes-festivals-publisher-recovery.yml"
# Give the existing national catchup (45 min grace) the first opportunity.
FALLBACK_GRACE = dt.timedelta(minutes=90)


def trusted(payload):
    if not isinstance(payload, dict):
        return False
    run = payload.get("workflow_run")
    repo = payload.get("repository")
    if not isinstance(run, dict) or not isinstance(repo, dict):
        return False
    head = run.get("head_repository")
    return (repo.get("full_name") == REPO and isinstance(head, dict)
            and head.get("full_name") == REPO and run.get("head_branch") == "main"
            and run.get("name") == SOURCE and run.get("path") == SOURCE_PATH
            and run.get("event") in {"schedule", "push"}
            and run.get("status") == "completed"
            and run.get("conclusion") == "success")


def decide(rows, now, check):
    if now.tzinfo is None:
        raise ValueError("Timezone required")
    runs = rows_for(rows, INTAKE_NAME, {"schedule", "push", "workflow_dispatch"}, now)
    if not runs:
        return False, "no-trusted-intake-history"
    for _, run in runs:
        status = run.get("status")
        if status in ACTIVE:
            return False, "intake-already-active"
        if status != "completed":
            return False, "unknown-intake-status"
    utc = now.astimezone(dt.timezone.utc)
    slots = [
        dt.datetime.combine((utc - dt.timedelta(days=offset)).date(),
                            dt.time(hour, minute, tzinfo=dt.timezone.utc))
        for offset in (0, 1) for hour, minute in FESTIVAL_SLOTS_UTC
    ]
    slot = max(s for s in slots if s + FALLBACK_GRACE <= utc)
    for stamp, run in runs:
        if stamp >= slot and run.get("conclusion") == "success" and check(run["id"], "watch"):
            return False, "intake-slot-already-processed"
    for stamp, _ in runs:
        if stamp >= slot and now - stamp < RETRY:
            return False, "intake-retry-grace"
    return True, "intake-slot-missing-or-failed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    event = os.getenv("GITHUB_EVENT_NAME")
    if (os.getenv("GITHUB_REPOSITORY") != REPO
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or event not in {"push", "workflow_run"}):
        raise ValueError("Untrusted Festivals intake fallback context")
    if event == "workflow_run":
        path = os.getenv("GITHUB_EVENT_PATH")
        if not path or not trusted(json.loads(Path(path).read_text(encoding="utf-8"))):
            raise ValueError("Untrusted Festivals intake fallback heartbeat")
    token = os.environ["GH_TOKEN"]
    rows = request(token, API + "/actions/workflows/" + INTAKE +
                   "/runs?branch=main&per_page=40")["workflow_runs"]
    wake, reason = decide(rows, dt.datetime.now(dt.timezone.utc),
                          lambda i, name: job_ok(token, i, name))
    print("Festivals secondary intake recovery: " + reason + "; dispatch=" + str(wake))
    if wake and args.execute:
        request(token, API + "/actions/workflows/" + INTAKE + "/dispatches",
                {"ref": "main", "inputs": {"phase": "catchup"}})
        print("Existing protected Festivals intake dispatched; no publication.")


if __name__ == "__main__":
    main()
