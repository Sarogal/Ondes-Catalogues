"""Optional recovery dispatcher. No private access and no direct publication.

Only the canonical protected production workflow may execute a cycle.
Re-read history immediately before dispatch; the persistent slot claim at
the destination is the final defense against delayed cron and API races.
Never retry an ambiguous POST.
"""
import datetime as dt
import json
import os
from urllib.request import Request, urlopen

from music_schedule_observation import REPO, TARGET, observe, timestamp, trusted

MIN_REMAINING = dt.timedelta(minutes=20)
FLAGS = {"MUSIC_MODE":"autonomous", "MUSIC_SCHEDULE_ENABLED":"enabled",
         "MUSIC_SLOT_GUARD_ENABLED":"enabled", "MUSIC_RECOVERY_ENABLED":"enabled"}
BASE = "https://api.github.com/repos/" + REPO + "/actions/workflows/" + TARGET

def decision(rows, now):
    outcome = observe(rows, now)
    if outcome != "missing_schedule_candidate":
        return None, outcome
    now = now.astimezone(dt.timezone.utc)
    slot = now.replace(hour=now.hour // 2 * 2, minute=49, second=0, microsecond=0)
    if slot > now:
        slot -= dt.timedelta(hours=2)
    if slot + dt.timedelta(hours=2) - now < MIN_REMAINING:
        return None, "too_late"
    if any(row.get("head_branch") == "main"
           and row.get("event") in ("schedule","workflow_dispatch")
           and timestamp(row.get("created_at")) >= slot for row in rows):
        return None, "slot_already_attempted"
    return {"ref":"main", "inputs":{"confirmation":"execute-catchup-slot",
                                   "recovery_slot":str(int(slot.timestamp()))}}, "missing_slot"

def request(token, *, body=None):
    url = BASE + ("/runs?branch=main&per_page=60" if body is None else "/dispatches")
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Authorization":"Bearer "+token, "Accept":"application/vnd.github+json",
               "X-GitHub-Api-Version":"2022-11-28", "User-Agent":"Ondes-music-slot-recovery"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method="GET" if data is None else "POST")
    with urlopen(req, timeout=20) as response:
        if data is not None:
            if response.status != 204:
                raise ValueError("Dispatch response not confirmed; no retry")
            return None
        raw = response.read(2_000_001)
        if response.status != 200 or len(raw)>2_000_000:
            raise ValueError("Run history unavailable")
    result=json.loads(raw)
    if not isinstance(result,dict) or not isinstance(result.get("workflow_runs"),list):
        raise ValueError("Invalid run history")
    return result["workflow_runs"]

def run(env, *, request_api, clock):
    if env.get("GITHUB_REPOSITORY") != REPO or env.get("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Untrusted repository/ref")
    event = env.get("GITHUB_EVENT_NAME")
    if event == "workflow_run":
        with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as stream:
            if not trusted(json.load(stream)):
                raise ValueError("Untrusted wakeup")
    elif event != "schedule":
        raise ValueError("Untrusted event")
    if any(env.get(k)!=v for k,v in FLAGS.items()):
        return "disabled"
    token=env["GH_TOKEN"]
    if not token:
        raise ValueError("Missing Actions token")
    rows=request_api(token)
    payload, reason=decision(rows,clock())
    if payload is None:
        return reason
    # Second fresh history check, including new slot/clock boundaries.
    current, reason=decision(request_api(token),clock())
    if current is None or current!=payload:
        return "changed_before_dispatch"
    request_api(token,body=payload)
    return "protected_dispatch_requested"

if __name__ == "__main__":
    print("Music recovery: "+run(os.environ, request_api=request,
                                clock=lambda:dt.datetime.now(dt.timezone.utc)))
