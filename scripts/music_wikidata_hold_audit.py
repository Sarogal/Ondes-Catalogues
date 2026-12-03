"""Read-only assessment of existing Wikidata holds before shared-gate rollout.

Inputs must come from authenticated committed snapshots. This is diagnostic,
not an authorization, a shared lock, or a request budget. Legacy name
research has no precise Retry-After timestamp: an unresolved failure blocks
activation until a separately qualified migration resolves it.
"""
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_scheduler as scheduler
from scripts import musicbrainz_batch_pilot as batch
from scripts import music_wikidata_shared_gate as gate

DISCOVERY_SCHEMA = "grossesondes.music.wikidata-cycle.v1"
NAME_SCHEMA = "grossesondes.concert.wikidata-research.v1"


def instant(value):
    scope.require(isinstance(value, str))
    parsed = dt.datetime.fromisoformat(value)
    scope.require(parsed.tzinfo is not None)
    return scheduler.timestamp(int(parsed.timestamp()))


def assess(discovery, names, reciprocal, batch_state, shared_state, *, now):
    now = scheduler.timestamp(now)
    scope.require(isinstance(discovery, dict) and discovery.get("schema") == DISCOVERY_SCHEMA
                  and discovery.get("publicationAllowed") is False
                  and type(discovery.get("approvalsProposed")) is int
                  and discovery["approvalsProposed"] == 0
                  and "notBefore" in discovery and "lastAttempt" in discovery)
    attempted = None if discovery["lastAttempt"] is None else instant(discovery["lastAttempt"])
    until = 0 if discovery["notBefore"] is None else instant(discovery["notBefore"])
    scope.require(attempted is None or attempted <= now and until >= attempted)
    scope.require(isinstance(names, dict) and names.get("schema") == NAME_SCHEMA
                  and names.get("publicationAllowed") is False
                  and type(names.get("approvalsProposed")) is int
                  and names["approvalsProposed"] == 0
                  and "serviceFailureKind" in names and "serviceRetryAfterKey" in names)
    as_of = dt.date.fromisoformat(names["asOf"])
    scope.require(names["asOf"] == as_of.isoformat()
                  and as_of <= scheduler.day_for(now) + dt.timedelta(days=1))
    failure, cursor = names["serviceFailureKind"], names["serviceRetryAfterKey"]
    scope.require((failure is None and cursor is None)
                  or (isinstance(failure, str) and bool(failure)
                      and isinstance(cursor, str) and bool(cursor)))
    scheduler.validate(reciprocal)
    holds = {"discovery": until, "reciprocal_admission": reciprocal["nextAllowedAt"]}
    reservations = ["reciprocal_admission"] if reciprocal["reservation"] is not None else []
    blockers = []
    legacy_hold = False
    if "serviceNotBefore" in names or "serviceHoldObservedAt" in names:
        name_until = scheduler.timestamp(names.get("serviceNotBefore"))
        observed = scheduler.timestamp(names.get("serviceHoldObservedAt"))
        scope.require(observed <= now and name_until >= observed
                      and ((failure is None and name_until == observed == 0)
                           or (failure is not None and name_until >= observed + 3600)))
        holds["name_research"] = name_until
    elif failure is not None:
        legacy_hold = True
        blockers.append("name_research_unresolved_legacy_hold")
    if batch_state is None:
        blockers.append("batch_state_not_initialized")
    else:
        batch.validate(batch_state)
        holds["batch_qualification"] = batch_state["nextAllowedAt"]
        if batch_state["reservation"] is not None:
            reservations.append("batch_qualification")
    if shared_state is None:
        blockers.append("shared_gate_not_initialized")
    else:
        gate.validate(shared_state)
        scope.require(shared_state["lastTransitionAt"] <= now)
        holds["shared_gate"] = shared_state["nextAllowedAt"]
        if shared_state["reservation"] is not None:
            reservations.append("shared_gate")
    for lane, hold in sorted(holds.items()):
        if hold > now:
            blockers.append(lane + "_cooldown")
    for lane in reservations:
        blockers.append(lane + "_reservation")
    return {"schema": "grossesondes.music.wikidata-hold-audit.v1",
            "blockers": sorted(blockers), "nextKnownAllowedAt": max(holds.values()),
            "legacyNameHoldUnresolved": legacy_hold,
            "networkQualificationAllowed": False, "eventPublicationAllowed": False}
