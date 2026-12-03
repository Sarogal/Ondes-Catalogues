"""Shared Wikidata operation gate, pure transitions, NOT deployed.

All Wikidata callers must eventually use the SAME authenticated, durable
state and serialized lock. Commit reservation before I/O, complete only
in the originating job, and preserve the reservation after any crash.
An operation may contain multiple requests: this is not a request quota.
"""
import copy

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_scheduler as clock

SCHEMA = "grossesondes.music.wikidata-shared-gate.v1"
LANES = frozenset(("discovery", "name_research", "reciprocal_admission", "batch_qualification"))
TTL = 3600
COOLDOWN = 3600
BATCH_DAILY_LIMIT = 1


def empty():
    return {"schema": SCHEMA, "day": None, "batchOperations": 0,
            "nextAllowedAt": 0, "lastTransitionAt": 0, "reservation": None,
            "eventPublicationAllowed": False}


def validate(state):
    scope.require(isinstance(state, dict) and set(state) == set(empty())
                  and state["schema"] == SCHEMA and state["eventPublicationAllowed"] is False
                  and type(state["batchOperations"]) is int
                  and 0 <= state["batchOperations"] <= BATCH_DAILY_LIMIT)
    last = clock.timestamp(state["lastTransitionAt"])
    until = clock.timestamp(state["nextAllowedAt"])
    if state["day"] is None:
        scope.require(state == empty())
    else:
        scope.require(state["day"] == clock.day_for(last).isoformat())
    ticket = state["reservation"]
    if ticket is not None:
        scope.require(isinstance(ticket, dict) and set(ticket) == {"lane", "reservedAt"}
                      and ticket["lane"] in LANES and clock.timestamp(ticket["reservedAt"]) == last
                      and until >= last + TTL
                      and (ticket["lane"] != "batch_qualification" or state["batchOperations"] == 1))


def reserve(state, lane, *, now, external_hold_until):
    """External hold is the maximum of all authenticated existing holds.

    Missing external hold information must be refused by the caller, not
    replaced by zero. No automatic replay, even after expiry.
    """
    validate(state)
    now = clock.timestamp(now)
    hold = clock.timestamp(external_hold_until)
    scope.require(lane in LANES and now >= state["lastTransitionAt"])
    result = copy.deepcopy(state)
    if state["reservation"] is not None or now < max(state["nextAllowedAt"], hold):
        return result, None
    day = clock.day_for(now).isoformat()
    if day != state["day"]:
        result.update(day=day, batchOperations=0)
    if lane == "batch_qualification":
        if result["batchOperations"] >= BATCH_DAILY_LIMIT:
            return copy.deepcopy(state), None
        result["batchOperations"] += 1
    ticket = {"lane": lane, "reservedAt": now}
    result.update(reservation=ticket, lastTransitionAt=now,
                  nextAllowedAt=clock.timestamp(now+TTL))
    validate(result)
    return result, copy.deepcopy(ticket)


def finish(state, ticket, *, now, retry_after=0):
    """Retry-After is measured from completion, not request start."""
    validate(state)
    now = clock.timestamp(now)
    retry_after = clock.timestamp(retry_after)
    scope.require(state["reservation"] is not None and state["reservation"] == ticket
                  and ticket["reservedAt"] <= now < ticket["reservedAt"] + TTL)
    result = copy.deepcopy(state)
    day = clock.day_for(now).isoformat()
    if day != state["day"]:
        # A batch crossing UTC midnight consumes the new day's slot too.
        result.update(day=day, batchOperations=int(ticket["lane"] == "batch_qualification"))
    result.update(reservation=None, lastTransitionAt=now,
                  nextAllowedAt=max(state["nextAllowedAt"],
                                    clock.timestamp(now+max(COOLDOWN, retry_after))))
    validate(result)
    return result


def abandon(state, *, now):
    """Recover expired lease; stop and persist a new hold before any use."""
    validate(state)
    now = clock.timestamp(now)
    ticket = state["reservation"]
    scope.require(ticket is not None and now >= ticket["reservedAt"] + TTL)
    result = copy.deepcopy(state)
    day = clock.day_for(now).isoformat()
    if day != state["day"]:
        result.update(day=day, batchOperations=int(ticket["lane"] == "batch_qualification"))
    result.update(reservation=None, lastTransitionAt=now,
                  nextAllowedAt=max(state["nextAllowedAt"], clock.timestamp(now+COOLDOWN)))
    validate(result)
    return result
