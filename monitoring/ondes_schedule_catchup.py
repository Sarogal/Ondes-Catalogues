#!/usr/bin/env python3
"""Independent, fail-closed schedule recovery for the two other Ondes motors.

Only scheduled trusted-main GitHub Actions can dispatch the EXISTING protected
Festivals or P'tites Ondes intake workflow. Never signs, approves or publishes.
No private data, credentials from external input, or untrusted PR code.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import json
from urllib.request import Request, urlopen
from types import MappingProxyType

from concerts_schedule_catchup import iso, request

REPO = "Sarogal/Ondes-Catalogues"
API = "https://api.github.com/repos/" + REPO
FAILURE_GAP = dt.timedelta(minutes=90)
# UTC slots of the existing trusted Festivals intake (not new pipelines).
FESTIVAL_SLOTS_UTC = ((6, 24), (18, 42))
FESTIVAL_SLOT_GRACE = dt.timedelta(minutes=45)
OUTINGS_SLOTS_UTC = ((7, 17), (10, 17), (14, 17), (18, 17))
OUTINGS_SLOT_GRACE = dt.timedelta(minutes=45)
OUTINGS_STEP = "Collecter les sorties et effectuer une vérification indépendante"
OUTINGS_WRITE_STEP = "Demander la synchronisation publique après écriture privée validée"
ACTIVE = {"requested", "queued", "in_progress", "pending", "waiting"}

# Verified workflow_dispatch inputs, committed in the trusted main branch.
# A call to either target only restarts its normal evidence/approval pipeline.
TARGETS = MappingProxyType({
    "festivals": {
        "workflow": "grossesondes-festivals-private-intake-on-public-runners.yml",
        "success_gap": dt.timedelta(hours=14),
        "active_gap": dt.timedelta(hours=14),
        "inputs": {"phase": "catchup"},
    },
    "sorties": {
        "workflow": "ptitesondes-private-intake-on-public-runners.yml",
        "success_gap": dt.timedelta(hours=7),
        "active_gap": dt.timedelta(hours=7),
        # The existing runner allows recovery=catchup only for outings.
        # 'write' is private intake persistence, NOT public publication.
        "inputs": {"cycle": "outings", "mode": "write", "recovery": "catchup"},
    },
})


def decide(rows, now, success_gap, active_gap):
    """Determine whether an intake workflow has truly gone stale.

    GitHub's created_at is a run start, not the theoretical schedule slot.
    Include manual/automated dispatch runs to avoid redundant recovery.
    Ignore PRs, foreign branches and unrelated workflows. Fail closed for
    malformed or future timestamps; never infer a successful publication.
    """
    if not isinstance(rows, list) or not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("Invalid run history or timezone")
    if not isinstance(success_gap, dt.timedelta) or success_gap <= dt.timedelta(0):
        raise ValueError("Invalid success gap")
    if not isinstance(active_gap, dt.timedelta) or active_gap <= dt.timedelta(0):
        raise ValueError("Invalid active gap")
    eligible = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Malformed GitHub run")
        if row.get("event") not in ("schedule", "workflow_dispatch", "push"):
            continue
        if row.get("head_branch") != "main":
            continue
        stamp = iso(row.get("created_at"))
        if stamp > now + dt.timedelta(minutes=3):
            return False, "clock-skew"
        eligible.append((stamp, row))
    if not eligible:
        return True, "no-run-on-trusted-main"
    stamp, last = max(eligible, key=lambda pair: pair[0])
    age = now.astimezone(dt.timezone.utc) - stamp
    status = last.get("status")
    if status in ("requested", "queued", "in_progress", "pending", "waiting"):
        return age >= active_gap, "active-or-stalled-intake"
    if status != "completed":
        return False, "unknown-run-status"
    if last.get("conclusion") == "success":
        return age >= success_gap, "last-success"
    return age >= FAILURE_GAP, "last-failure"


def festival_slot_decide(rows, now):
    """Rescue a *missed slot*, not merely an old last successful run.

    A source-engine push in the afternoon must not hide a missed evening
    schedule. A real main-branch intake created after the expected UTC slot
    (schedule, push or dispatch) satisfies the slot; a very recent failed
    attempt is allowed 90 minutes before retry. This function never calls
    a publisher, adds permissions, or interprets publication success.
    """
    if (not isinstance(rows, list) or not isinstance(now, dt.datetime)
            or now.tzinfo is None):
        raise ValueError("Invalid Festivals run history")
    utc = now.astimezone(dt.timezone.utc)
    slots = []
    for offset in (0, 1):
        day = (utc - dt.timedelta(days=offset)).date()
        for hour, minute in FESTIVAL_SLOTS_UTC:
            slot = dt.datetime.combine(
                day, dt.time(hour, minute, tzinfo=dt.timezone.utc))
            if slot + FESTIVAL_SLOT_GRACE <= utc:
                slots.append(slot)
    if not slots:
        return False, "slot-not-due"
    latest_slot = max(slots)
    eligible = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Malformed Festivals run")
        if (row.get("event") not in ("schedule", "workflow_dispatch", "push")
                or row.get("head_branch") != "main"):
            continue
        stamp = iso(row.get("created_at"))
        if stamp > utc + dt.timedelta(minutes=3):
            return False, "clock-skew"
        if stamp >= latest_slot:
            eligible.append((stamp, row))
    if not eligible:
        return True, "expected-festivals-slot-missing"
    stamp, newest = max(eligible, key=lambda item: item[0])
    status = newest.get("status")
    if status in ("requested", "queued", "in_progress", "pending", "waiting"):
        return False, "slot-started-active"
    if status != "completed":
        return False, "unknown-run-status"
    if newest.get("conclusion") == "success":
        return False, "slot-succeeded"
    if utc - stamp < FAILURE_GAP:
        return False, "slot-failure-retry-grace"
    return True, "expected-festivals-slot-failed"


def outings_job_result(doc):
    """Distinguish persisted outings from places-only and preview runs."""
    if (not isinstance(doc, dict) or not isinstance(doc.get("jobs"), list)
            or type(doc.get("total_count")) is not int
            or doc["total_count"] != len(doc["jobs"])
            or any(not isinstance(job, dict) for job in doc["jobs"])):
        raise ValueError("Incomplete outings job metadata")
    jobs = [job for job in doc["jobs"] if job.get("name") == "run-private"]
    if len(jobs) != 1:
        raise ValueError("Missing or ambiguous private job")
    job = jobs[0]
    if job.get("conclusion") == "skipped":
        return "not_outings"
    steps = job.get("steps")
    if not isinstance(steps, list) or any(not isinstance(step, dict) for step in steps):
        raise ValueError("Missing outings job steps")
    collection = [step for step in steps if step.get("name") == OUTINGS_STEP]
    write = [step for step in steps if step.get("name") == OUTINGS_WRITE_STEP]
    if len(collection) > 1 or len(write) > 1:
        raise ValueError("Duplicate outings job steps")
    if collection and collection[0].get("conclusion") == "skipped":
        return "not_outings"
    if (job.get("conclusion") == "success" and collection and write
            and collection[0].get("conclusion") == write[0].get("conclusion") == "success"):
        return "outings_write_success"
    if (job.get("conclusion") == "success" and collection and write
            and collection[0].get("conclusion") == "success" and write[0].get("conclusion") == "skipped"):
        return "preview"
    return "unknown_or_failed"


def outings_slot_decide(rows, now, read_jobs):
    """Catch up the latest due UTC outings slot, never a places/preview run.

    The existing intake catches up all unprocessed qualification batches for
    today's date. Do not claim separate collections or reassign yesterday's
    slots after Paris midnight. Any active intake retains the existing queue.
    """
    if (not isinstance(rows, list) or len(rows) > 60
            or not isinstance(now, dt.datetime) or now.tzinfo is None):
        raise ValueError("Invalid outings run history")
    utc = now.astimezone(dt.timezone.utc)
    from zoneinfo import ZoneInfo
    if utc.astimezone(ZoneInfo("Europe/Paris")).date() != utc.date():
        return False, "outings-paris-day-ended"
    slots = [dt.datetime.combine(utc.date(), dt.time(h, m, tzinfo=dt.timezone.utc))
             for h, m in OUTINGS_SLOTS_UTC]
    due = [slot for slot in slots if slot + OUTINGS_SLOT_GRACE <= utc]
    if not due:
        return False, "outings-slot-not-due"
    latest = max(due)
    eligible = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Malformed outings run")
        if (row.get("head_branch") != "main"
                or row.get("event") not in ("schedule", "workflow_dispatch", "push")):
            continue
        head = row.get("head_repository")
        if head is not None and (not isinstance(head, dict) or head.get("full_name") != REPO):
            continue
        stamp = iso(row.get("created_at"))
        if stamp > utc + dt.timedelta(minutes=3):
            return False, "clock-skew"
        if row.get("status") in ACTIVE:
            return False, "trusted-intake-active"
        if stamp < latest:
            continue
        if row.get("status") != "completed":
            return False, "unknown-run-status"
        eligible.append((stamp, row))
    recent_failure = False
    for stamp, row in sorted(eligible, key=lambda item: item[0], reverse=True):
        rid = row.get("id")
        if type(rid) is not int or rid <= 0 or read_jobs is None:
            raise ValueError("Missing outings job evidence")
        result = outings_job_result(read_jobs(rid))
        if row.get("conclusion") == "success" and result == "outings_write_success":
            return False, "outings-slot-succeeded"
        if result == "unknown_or_failed" or row.get("conclusion") != "success":
            recent_failure |= utc - stamp < FAILURE_GAP
    if recent_failure:
        return False, "outings-failure-retry-grace"
    if len(rows) == 60 and eligible and min(stamp for stamp, _ in eligible) >= latest:
        return False, "outings-history-window-incomplete"
    return True, "expected-outings-slot-missing"


def plan(run_history, now, *, read_outings_jobs=None, outings_paused=False):
    """Diagnostic-only, with fixed predefined workflow names."""
    if not isinstance(run_history, dict) or set(run_history) != set(TARGETS):
        raise ValueError("Unexpected target history")
    decision = {}
    for key, spec in TARGETS.items():
        age_due, age_reason = decide(
            run_history[key], now, spec["success_gap"], spec["active_gap"])
        if key == "festivals":
            slot_due, slot_reason = festival_slot_decide(run_history[key], now)
            decision[key] = {
                "dispatch": age_due or slot_due,
                "reason": slot_reason if slot_due else age_reason,
            }
        else:
            if outings_paused:
                decision[key] = {"dispatch": False, "reason": "outings-paused"}
            else:
                slot_due, slot_reason = outings_slot_decide(run_history[key], now, read_outings_jobs)
                decision[key] = {"dispatch": slot_due, "reason": slot_reason}
    return decision


def read_outings_jobs(token, run_id):
    """Read the fixed jobs endpoint, not the workflow_runs response schema."""
    if type(run_id) is not int or run_id <= 0:
        raise ValueError("Invalid outings run ID")
    req = Request(API + "/actions/runs/" + str(run_id) + "/jobs?per_page=30",
                  headers={"Authorization": "Bearer " + token,
                           "Accept": "application/vnd.github+json",
                           "X-GitHub-Api-Version": "2022-11-28"})
    with urlopen(req, timeout=20) as response:
        raw = response.read(1_000_001)
        if response.status != 200 or len(raw) > 1_000_000:
            raise ValueError("Invalid GitHub jobs response")
    doc = json.loads(raw)
    # Preserve the existing completeness, ambiguity and step checks.
    outings_job_result(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if (os.getenv("GITHUB_REPOSITORY") != REPO
            or os.getenv("GITHUB_EVENT_NAME") != "schedule"
            or os.getenv("GITHUB_REF") != "refs/heads/main"):
        raise ValueError("Only the trusted scheduled main workflow may dispatch")
    token = os.getenv("GH_TOKEN")
    if not token:
        raise ValueError("GitHub Actions token missing")
    history = {}
    for name, spec in TARGETS.items():
        url = API + "/actions/workflows/" + spec["workflow"] + "/runs?branch=main&per_page=60"
        rows = request(token, url)["workflow_runs"]
        history[name] = rows
    decisions = plan(history, dt.datetime.now(dt.timezone.utc),
                     read_outings_jobs=lambda rid: read_outings_jobs(token, rid),
                     outings_paused=os.getenv("PTITESONDES_PUBLIC_INTAKE") == "paused")
    for key, spec in TARGETS.items():
        result = decisions[key]
        print(key + ": " + result["reason"] + "; catchup=" + str(result["dispatch"]))
        if result["dispatch"] and args.execute:
            url = API + "/actions/workflows/" + spec["workflow"] + "/dispatches"
            request(token, url, {"ref": "main", "inputs": spec["inputs"]})
            print(key + ": protected existing intake dispatched, never publication")
    if not args.execute:
        print("Dry-run only: no workflow dispatched")


if __name__ == "__main__":
    main()
