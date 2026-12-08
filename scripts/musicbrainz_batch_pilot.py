"""Private, bounded pilot reservation and one-shot qualification.

Caller MUST serialize with the existing Publisher and directory discovery
service budgets, persist reservation before network I/O, and atomically
persist completion with the private proof report. No public admission or
publication. A previous interrupted reservation is recovered, never replayed.
"""
import copy
import datetime as dt
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_international_admission_client as client
from scripts import musicbrainz_batch_selection as selection
from scripts import musicbrainz_batch_qualification as batch
from scripts import musicbrainz_match_history as history
from scripts import musicbrainz_artist_dump as dump

SCHEMA = "grossesondes.music.private-batch-pilot.v1"
MAX_ATTEMPTS = 50000
# Initial pilot: one protected qualification lot/day, no parallel calls.
DAILY_LIMIT = 1
RESERVATION_TTL = 3600


def empty():
    return {"schema": SCHEMA, "day": None, "dailyRequests": 0,
            "nextAllowedAt": 0, "reservation": None, "attempts": {},
            "eventPublicationAllowed": False}


def validate(state):
    scope.require(isinstance(state, dict) and set(state) == set(empty())
                  and state["schema"] == SCHEMA and state["eventPublicationAllowed"] is False
                  and type(state["dailyRequests"]) is int
                  and 0 <= state["dailyRequests"] <= DAILY_LIMIT)
    scheduler.timestamp(state["nextAllowedAt"])
    if state["day"] is None:
        scope.require(state["dailyRequests"] == 0 and not state["attempts"])
    else:
        history.day(state["day"])
    attempts = state["attempts"]
    scope.require(isinstance(attempts, dict) and len(attempts) <= MAX_ATTEMPTS)
    for key, row in attempts.items():
        scheduler.split_key(key)
        scope.require(isinstance(row, dict) and set(row) == {"status", "retryAt"}
                      and row["status"] in ("reserved", "held", "unconfirmed", "qualified"))
        scheduler.timestamp(row["retryAt"])
    ticket = state["reservation"]
    reserved = {k for k, v in attempts.items() if v["status"] == "reserved"}
    if ticket is None:
        scope.require(not reserved)
        return
    scope.require(isinstance(ticket, dict) and set(ticket) == {"keys", "reservedAt", "sourceSha256"}
                  and history.digest(ticket["sourceSha256"])
                  and isinstance(ticket["keys"], list)
                  and all(isinstance(k, str) for k in ticket["keys"])
                  and 1 <= len(ticket["keys"]) <= batch.MAX_BATCH_IDS
                  and ticket["keys"] == sorted(set(ticket["keys"]))
                  and reserved == set(ticket["keys"]))
    now = scheduler.timestamp(ticket["reservedAt"])
    scope.require(state["day"] == scheduler.day_for(now).isoformat()
                  and state["dailyRequests"] == 1
                  and state["nextAllowedAt"] >= now + RESERVATION_TTL
                  and all(attempts[k]["retryAt"] == now + RESERVATION_TTL for k in reserved))
    pairs = [scheduler.split_key(k) for k in reserved]
    scope.require(len({q for q, m in pairs}) == len(pairs)
                  and len({m for q, m in pairs}) == len(pairs))


def reserve(state, memory, checkpoint, reciprocal, single, *, now, expected_sha, intake=None):
    validate(state)
    day = scheduler.day_for(now).isoformat()
    scope.require(state["day"] is None or state["day"] <= day)
    result = copy.deepcopy(state)
    if state["reservation"] is not None or now < state["nextAllowedAt"]:
        return result, None
    if state["day"] != day:
        result.update(day=day, dailyRequests=0)
    if result["dailyRequests"] >= DAILY_LIMIT:
        return result, None
    # Exclude old qualified or held pairs BEFORE truncating the pool.
    # Otherwise a growing history can hide all remaining fresh candidates.
    excluded = {k for k,row in result["attempts"].items()
                if row["status"] == "qualified" or now < row["retryAt"]}
    # A service hold (or an abandoned reservation) ends the previous lot.
    # Its held rows share the persisted cooldown deadline. Reduce the next
    # lot to a single request; a normally completed lot restores full size.
    # No extra daily attempt, no retry in the same reservation, no new state.
    previous_held = any(row["status"] == "held" and
                        row["retryAt"] == state["nextAllowedAt"]
                        for row in state["attempts"].values())
    limit = batch.MAX_REQUEST_IDS if previous_held else batch.MAX_BATCH_IDS
    pool = selection.select(memory, checkpoint, reciprocal, single, now=now,
                            expected_sha=expected_sha, limit=limit,
                            intake=intake, excluded_keys=excluded)
    keys = []
    for row in pool:
        key = scheduler.pair_key(row["wikidataId"], row["musicbrainzId"])
        old = result["attempts"].get(key)
        if old is not None and (old["status"] == "qualified" or now < old["retryAt"]):
            continue
        keys.append(key)
        if len(keys) == limit:
            break
    if not keys:
        return result, None
    until = scheduler.timestamp(now + RESERVATION_TTL)
    ticket = {"keys": sorted(keys), "reservedAt": now, "sourceSha256": expected_sha}
    result.update(dailyRequests=1, nextAllowedAt=until, reservation=ticket)
    for key in keys:
        result["attempts"][key] = {"status": "reserved", "retryAt": until}
    validate(result)
    return result, copy.deepcopy(ticket)


def execute(state, ticket, *, now, archive, archive_date, expected_sha, genre_attested,
            transport=None, observe_hold=None, on_qualified=None):
    """Call only from the same authorized job after committing reservation.

    Successful proofs remain private and require editorial admission.
    The caller must commit the report and state together; if persistence
    fails, the reserved state remains and must be abandoned after TTL.
    """
    validate(state)
    scope.require(state["reservation"] is not None and state["reservation"] == ticket
                  and ticket["reservedAt"] <= now < ticket["reservedAt"] + RESERVATION_TTL
                  and ticket["sourceSha256"] == expected_sha
                  and scheduler.day_for(now) == scheduler.day_for(ticket["reservedAt"])
                  and type(archive_date) is dt.date
                  and dt.timedelta(0) <= scheduler.day_for(now)-archive_date <= batch.MAX_ARCHIVE_AGE
                  and callable(genre_attested)
                  and (on_qualified is None or callable(on_qualified)))
    # Authenticate the actual downloaded bytes before spending the external
    # request. The signed manifest and date remain caller trust boundaries.
    scope.require(isinstance(archive, (str, Path)))
    archive = Path(archive)
    scope.require(dump.digest(archive) == expected_sha)
    pairs = [dict(zip(("wikidataId", "musicbrainzId"), scheduler.split_key(k)))
             for k in ticket["keys"]]
    result = copy.deepcopy(state)
    transport = transport if transport is not None else batch.WikidataBatchClient()
    try:
        entities = transport.fetch_entities([p["wikidataId"] for p in pairs])
        report = batch.qualify(pairs, entities, archive=archive,
                               expected_sha=expected_sha, archive_date=archive_date,
                               today=scheduler.day_for(now), genre_attested=genre_attested,
                               **({"on_qualified":on_qualified} if on_qualified else {}))
    except client.ServiceHeld as exc:
        if observe_hold is not None:
            observe_hold(batch.hold_reason(exc))
        until = scheduler.timestamp(now + max(scheduler.SERVICE_COOLDOWN,
                                               scheduler.timestamp(exc.retry_after)))
        result["nextAllowedAt"] = max(result["nextAllowedAt"], until)
        for key in ticket["keys"]:
            result["attempts"][key] = {"status": "held", "retryAt": until}
        report = None
    else:
        qualified = {scheduler.pair_key(p["wikidataId"], p["musicbrainzId"])
                     for p in report["privateProofs"]}
        scope.require(qualified.issubset(ticket["keys"]))
        for key in ticket["keys"]:
            result["attempts"][key] = {
                "status": "qualified" if key in qualified else "unconfirmed",
                "retryAt": now if key in qualified else scheduler.timestamp(now+scheduler.REVIEW_COOLDOWN)}
    result["reservation"] = None
    validate(result)
    return result, report


def abandon(state, *, now):
    validate(state)
    ticket = state["reservation"]
    scope.require(ticket is not None and now >= ticket["reservedAt"] + RESERVATION_TTL)
    result = copy.deepcopy(state)
    until = scheduler.timestamp(now + scheduler.SERVICE_COOLDOWN)
    for key in ticket["keys"]:
        result["attempts"][key] = {"status": "held", "retryAt": until}
    result.update(reservation=None, nextAllowedAt=max(result["nextAllowedAt"], until))
    validate(result)
    return result
