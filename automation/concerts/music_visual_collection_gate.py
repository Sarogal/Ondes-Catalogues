"""Persistent transition contract for a bounded private logo acquisition.

Pure operations only. The caller must commit and remotely read back the
reservation under the shared private-writer lock before any network call.
A persisted ticket is never automatically replayed after interruption.
"""
import copy
import re

import music_visual_collection_preview as preview
import music_visual_asset_storage as storage
from scripts import music_international_admission_scheduler as clock
from scripts import music_publisher_registry_git as git_store

SCHEMA = "grossesondes.music.visual-collection-gate.v1"
DAILY_LIMIT = 4
TTL = 600
GLOBAL_INTERVAL = 900
ORIGIN_INTERVAL = 3600
HOLD = 86400
FAIL_RETRY = 7 * 86400
MAX_KEYS = 50000
KEY = re.compile(r"[0-9a-f]{64}")
ORIGIN = re.compile(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")
OUTCOMES = {"stored", "held", "unsupported"}


def require(ok):
    if not ok:
        raise ValueError("Invalid visual collection gate")


def empty():
    return {"schema": SCHEMA, "day": None, "dailyAttempts": 0,
            "lastTransitionAt": 0, "nextAllowedAt": 0,
            "origins": {}, "attempts": {}, "reservation": None,
            "eventPublicationAllowed": False}


def identity(reference):
    return storage.asset_path(reference)[len(storage.PREFIX):-5]


def validate(state):
    require(isinstance(state, dict) and set(state) == set(empty())
            and state["schema"] == SCHEMA
            and state["eventPublicationAllowed"] is False
            and type(state["dailyAttempts"]) is int
            and 0 <= state["dailyAttempts"] <= DAILY_LIMIT)
    last = clock.timestamp(state["lastTransitionAt"])
    clock.timestamp(state["nextAllowedAt"])
    if state["day"] is None:
        require(state == empty())
    else:
        require(state["day"] == clock.day_for(last).isoformat())
    for name, pattern in (("origins", ORIGIN), ("attempts", KEY)):
        rows = state[name]
        require(isinstance(rows, dict) and len(rows) <= MAX_KEYS)
        for key, until in rows.items():
            require(isinstance(key, str) and pattern.fullmatch(key))
            clock.timestamp(until)
    ticket = state["reservation"]
    if ticket is not None:
        require(isinstance(ticket, dict) and set(ticket) == {
            "referenceKey", "referenceSha256", "origin", "reservedAt",
            "runId", "runAttempt"})
        require(isinstance(ticket["referenceKey"],str) and KEY.fullmatch(ticket["referenceKey"])
                and isinstance(ticket["referenceSha256"],str) and KEY.fullmatch(ticket["referenceSha256"])
                and isinstance(ticket["origin"],str) and ORIGIN.fullmatch(ticket["origin"])
                and type(ticket["runId"]) is int and ticket["runId"] > 0
                and type(ticket["runAttempt"]) is int and ticket["runAttempt"] > 0
                and clock.timestamp(ticket["reservedAt"]) == last
                and state["dailyAttempts"] > 0
                and state["nextAllowedAt"] >= last + TTL
                and state["origins"].get(ticket["origin"],0) >= last + TTL
                and state["attempts"].get(ticket["referenceKey"],0) >= last + TTL)
    return state


def allowed(state, reference, route, *, now):
    validate(state)
    now = clock.timestamp(now)
    require(now >= state["lastTransitionAt"])
    if route is None or route != preview.route(reference):
        return False
    if state["reservation"] is not None or now < state["nextAllowedAt"]:
        return False
    if state["day"] == clock.day_for(now).isoformat() and state["dailyAttempts"] >= DAILY_LIMIT:
        return False
    return now >= max(state["origins"].get(route["origin"],0),
                      state["attempts"].get(identity(reference),0))


def reserve(state, selected, *, now, run_id, run_attempt):
    validate(state)
    require(type(run_id) is int and run_id > 0
            and type(run_attempt) is int and run_attempt > 0)
    if selected is None:
        return copy.deepcopy(state), None
    require(isinstance(selected, dict) and set(selected) == {"reference","route"})
    ref, route = selected["reference"], selected["route"]
    if not allowed(state, ref, route, now=now):
        return copy.deepcopy(state), None
    import hashlib
    key, origin = identity(ref), route["origin"]
    result = copy.deepcopy(state)
    day = clock.day_for(now).isoformat()
    if day != state["day"]:
        result.update(day=day, dailyAttempts=0)
    ticket = {"referenceKey":key,
              "referenceSha256":hashlib.sha256(git_store.encode(ref)).hexdigest(),
              "origin":origin, "reservedAt":now,
              "runId":run_id, "runAttempt":run_attempt}
    result.update(reservation=ticket, dailyAttempts=result["dailyAttempts"]+1,
                  lastTransitionAt=now, nextAllowedAt=clock.timestamp(now+TTL))
    result["origins"][origin] = clock.timestamp(now+TTL)
    result["attempts"][key] = clock.timestamp(now+TTL)
    validate(result)
    return result, copy.deepcopy(ticket)


def finish(state, ticket, *, now, run_id, run_attempt, outcome, retry_after=0):
    validate(state)
    now, retry_after = clock.timestamp(now), clock.timestamp(retry_after)
    require(ticket is not None and ticket == state["reservation"]
            and ticket["reservedAt"] <= now < ticket["reservedAt"]+TTL
            and type(run_id) is int and type(run_attempt) is int
            and (run_id,run_attempt) == (ticket["runId"],ticket["runAttempt"])
            and outcome in OUTCOMES and (outcome == "held" or retry_after == 0))
    return _close(state, ticket, now=now, outcome=outcome, retry_after=retry_after)


def _close(state, ticket, *, now, outcome, retry_after):
    result = copy.deepcopy(state)
    day = clock.day_for(now).isoformat()
    if day != state["day"]:
        result.update(day=day,dailyAttempts=1)
    origin_delay = max(HOLD,retry_after) if outcome == "held" else ORIGIN_INTERVAL
    reference_delay = (max(FAIL_RETRY,retry_after) if outcome != "stored"
                       else FAIL_RETRY)
    result.update(reservation=None,lastTransitionAt=now,
                  nextAllowedAt=max(state["nextAllowedAt"],clock.timestamp(now+GLOBAL_INTERVAL)))
    result["origins"][ticket["origin"]] = clock.timestamp(now+origin_delay)
    result["attempts"][ticket["referenceKey"]] = clock.timestamp(now+reference_delay)
    validate(result)
    return result


def abandon(state, *, now):
    validate(state)
    now = clock.timestamp(now)
    ticket = state["reservation"]
    require(ticket is not None and now >= ticket["reservedAt"]+TTL)
    return _close(state,ticket,now=now,outcome="held",retry_after=0)
