"""Bounded international admission planning and completion.

The caller must serialize execution and persist reservations BEFORE network
I/O, under a trusted Publisher lock. Persist the returned state atomically.
A discovery pair is an untrusted scheduling hint, never a proof. This module
does not fetch or write storage itself and cannot publish events.
"""
import copy
import datetime as dt
import re

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_admission_registry as registry
from scripts import music_international_admission_client as client

SCHEMA = "grossesondes.music.international-admission-scheduler.v1"
MAX_HINTS = 50_000
# Conservative initial pilot: a single pair per reservation and at most
# twelve pairs in any UTC calendar day. Existing discovery budgets remain
# separate; integration must coordinate their shared service rate limits.
DAILY_LIMIT = 12
MIN_INTERVAL = 120
REVIEW_COOLDOWN = 30 * 86400
SERVICE_COOLDOWN = 3600


def empty():
    return {"schema": SCHEMA, "admissions": registry.empty(), "attempts": {},
            "nextAllowedAt": 0, "day": None, "dailyAttempts": 0,
            "reservation": None, "eventPublicationAllowed": False}


def timestamp(value):
    scope.require(type(value) is int and 0 <= value <= 253402300799)
    return value


def day_for(now):
    return dt.datetime.fromtimestamp(timestamp(now), dt.timezone.utc).date()


def pair_key(q, m):
    scope.require(contract.qid(q) and contract.mbid(m))
    return q + ":" + m


def split_key(key):
    scope.require(isinstance(key, str) and key.count(":") == 1)
    q, m = key.split(":")
    pair_key(q, m)
    return q, m


HOLD_SOURCES = {"wikidata", "musicbrainz", "unknown", "scheduler"}
HOLD_REASONS = {"unexpected_response", "unsupported_encoding",
                "unexpected_media_type", "network_unavailable",
                "invalid_response", "interrupted_reservation", "unknown"}


def hold_reason(value):
    return isinstance(value, str) and (value in HOLD_REASONS or
                                       re.fullmatch(r"http_[1-5][0-9]{2}", value) is not None)


def hold_diagnostic(exc):
    # No raw response, exception text, URLs, credentials or arbitrary strings.
    source = exc.source if isinstance(exc.source, str) and exc.source in HOLD_SOURCES else "unknown"
    reason = exc.status if hold_reason(exc.status) else "unknown"
    return {"source": source, "reason": reason}


def validate(state):
    scope.require(isinstance(state, dict) and state.get("schema") == SCHEMA
                  and state.get("eventPublicationAllowed") is False
                  and isinstance(state.get("attempts"), dict)
                  and type(state.get("dailyAttempts")) is int
                  and 0 <= state["dailyAttempts"] <= DAILY_LIMIT)
    owners, revoked_q, revoked_m = registry.validate(state.get("admissions"))
    timestamp(state.get("nextAllowedAt"))
    if state.get("day") is not None:
        registry.observed_date(state["day"])
    else:
        scope.require(state["dailyAttempts"] == 0)
    for key, row in state["attempts"].items():
        split_key(key)
        scope.require(isinstance(row, dict)
                      and row.get("status") in ("reserved", "held", "accepted", "unconfirmed"))
        timestamp(row.get("retryAt"))
        if "unconfirmedReason" in row:
            reason = row["unconfirmedReason"]
            scope.require(row["status"] == "unconfirmed" and isinstance(reason, str)
                          and reason in contract.UNCONFIRMED_REASONS)
        if "diagnostic" in row:
            diagnostic = row["diagnostic"]
            scope.require(row["status"] == "held" and isinstance(diagnostic, dict)
                          and set(diagnostic) == {"source", "reason"}
                          and isinstance(diagnostic["source"], str)
                          and diagnostic["source"] in HOLD_SOURCES
                          and hold_reason(diagnostic["reason"]))
    reservation = state.get("reservation")
    if reservation is not None:
        scope.require(isinstance(reservation, dict))
        key = reservation.get("key")
        split_key(key)
        timestamp(reservation.get("reservedAt"))
        scope.require(key in state["attempts"]
                      and state["attempts"][key]["status"] == "reserved"
                      and reservation["reservedAt"] + MIN_INTERVAL <= state["nextAllowedAt"])
    return owners, revoked_q, revoked_m


def reserve(state, hints, *, now):
    """Select and reserve one due pair; caller MUST persist before fetching."""
    owners, revoked_q, revoked_m = validate(state)
    day = day_for(now)
    scope.require(isinstance(hints, list) and len(hints) <= MAX_HINTS)
    result = copy.deepcopy(state)
    if state["day"] is not None:
        scope.require(registry.observed_date(state["day"]) <= day)
    if result["reservation"] is not None or now < result["nextAllowedAt"]:
        return result, None
    if result["day"] != day.isoformat():
        result.update(day=day.isoformat(), dailyAttempts=0)
    if result["dailyAttempts"] >= DAILY_LIMIT:
        return result, None
    # Counts are scheduling hints, not accepted evidence. Duplicates do not
    # accumulate priority and two conflicting pairs cannot overwrite identity.
    priorities = {}
    q_links, m_links = {}, {}
    admitted = result["admissions"]["artists"]
    for row in hints:
        scope.require(isinstance(row, dict))
        q, m = row.get("wikidataId"), row.get("musicbrainzId")
        key = pair_key(q, m)
        priority = row.get("blockedDates", 0)
        scope.require(type(priority) is int and 0 <= priority <= 100_000)
        q_links.setdefault(q, set()).add(m)
        m_links.setdefault(m, set()).add(q)
        priorities[key] = max(priority, priorities.get(key, 0))
    due = []
    for key, priority in priorities.items():
        q, m = split_key(key)
        if (q in admitted or m in owners or q in revoked_q or m in revoked_m
                or len(q_links[q]) != 1 or len(m_links[m]) != 1):
            continue
        attempt = result["attempts"].get(key)
        if attempt is not None and now < attempt["retryAt"]:
            continue
        due.append((-priority, key))
    if not due:
        return result, None
    key = min(due)[1]
    result["dailyAttempts"] += 1
    result["nextAllowedAt"] = timestamp(now + MIN_INTERVAL)
    result["attempts"][key] = {"status": "reserved",
                               "retryAt": timestamp(now + SERVICE_COOLDOWN)}
    result["reservation"] = {"key": key, "reservedAt": now}
    validate(result)
    return result, copy.deepcopy(result["reservation"])


def complete(state, reservation, *, now, genre_attested, transport=None):
    """Use a persisted reservation once and retain the independent result.

    Caller must prevent replay/concurrent use of the same persisted state.
    Only the independent client fetches the raw entities. Network holds are
    persisted globally; unconfirmed evidence is retried at a later date.
    """
    validate(state)
    day = day_for(now)
    scope.require(isinstance(reservation, dict)
                  and state["reservation"] == reservation
                  and now >= reservation["reservedAt"]
                  and callable(genre_attested))
    key = reservation["key"]
    q, m = split_key(key)
    result = copy.deepcopy(state)
    transport = transport if transport is not None else client.Client()
    try:
        wd, mb = transport.fetch_pair(q, m)
        result["admissions"] = registry.admit(
            result["admissions"], wd, mb, expected_qid=q, expected_mbid=m,
            today=day, genre_attested=genre_attested)
    except client.ServiceHeld as exc:
        delay = max(SERVICE_COOLDOWN, timestamp(exc.retry_after))
        retry = timestamp(now + delay)
        result["nextAllowedAt"] = max(result["nextAllowedAt"], retry)
        outcome = {"status": "held", "retryAt": retry,
                   "diagnostic": hold_diagnostic(exc)}
    except ValueError as exc:
        # Keep a bounded, privacy-safe reason. Never serialize exception text.
        reason = "invalid_or_conflicting_evidence"
        if isinstance(exc, contract.UnconfirmedEvidence):
            if isinstance(exc.reason, str) and exc.reason in contract.UNCONFIRMED_REASONS:
                reason = exc.reason
        outcome = {"status": "unconfirmed", "retryAt": timestamp(now + REVIEW_COOLDOWN),
                   "unconfirmedReason": reason}
    else:
        outcome = {"status": "accepted", "retryAt": now}
    result["attempts"][key] = outcome
    result["reservation"] = None
    validate(result)
    return result


def abandon(state, *, now):
    """Recover a crashed reservation without immediately replaying network I/O."""
    validate(state)
    timestamp(now)
    reservation = state["reservation"]
    scope.require(reservation is not None
                  and now >= state["attempts"][reservation["key"]]["retryAt"])
    result = copy.deepcopy(state)
    retry = timestamp(now + SERVICE_COOLDOWN)
    result["attempts"][reservation["key"]] = {"status": "held", "retryAt": retry,
                                               "diagnostic": {"source": "scheduler",
                                                              "reason": "interrupted_reservation"}}
    result["nextAllowedAt"] = max(result["nextAllowedAt"], retry)
    result["reservation"] = None
    validate(result)
    return result
