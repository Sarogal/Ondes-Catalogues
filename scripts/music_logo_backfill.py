"""One bounded logo backfill in an existing shared name-research slot.

Only previously admitted international groups are candidates. No extra
scheduled operation, independent quota, admission, image fetch or event proof.
Memory is a private extension of the existing Wikidata name checkpoint.
"""
import copy
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_registry as registry
from scripts import music_international_admission_contract as contract
from scripts import music_logo_claims as claims
from scripts import music_autonomous_slot_guard as slots

FIELD = "logoBackfill"
ORIGIN = "countryOriginObservations"
LIMIT = 50
INTERVAL_DAYS = 2
HELD_INTERVAL_DAYS = 1
RETRY_DAYS = 90


def priority_slot(now):
    """One ordinary name slot at 10:49 UTC; stable across runner delays.

    This is already a regular (non-archive-preferred) nominal slot.
    Eligibility and the two-day attempt interval still come from select().
    No request budget or scheduled trigger is created here.
    """
    return (slots.slot_at(now) - slots.OFFSET) // slots.PERIOD % 12 == 5


def read(memory, *, today=None):
    state = memory.get(FIELD, {"lastAttempt": None, "groups": {}})
    scope.require(isinstance(state, dict) and set(state) == {"lastAttempt", "groups"}
                  and isinstance(state["groups"], dict) and len(state["groups"]) <= 50000)
    last = state["lastAttempt"]
    if last is not None:
        last = registry.observed_date(last)
        scope.require(today is None or last <= today)
    for q, row in state["groups"].items():
        scope.require(contract.qid(q) and isinstance(row, dict)
                      and set(row) - {ORIGIN} == {"musicbrainzId", "observedOn", "status", "commonsFilenames"}
                      and contract.mbid(row["musicbrainzId"]))
        day = registry.observed_date(row["observedOn"])
        scope.require(last is not None and day <= last
                      and row["status"] in ("found", "no_logo", "identity_unconfirmed"))
        files = row["commonsFilenames"]
        scope.require(isinstance(files, list) and len(files) <= claims.MAX_LOGOS
                      and all(claims.valid_filename(n) for n in files)
                      and files == sorted(set(files)) and bool(files) == (row["status"] == "found"))
        if ORIGIN in row:
            origins = row[ORIGIN]
            scope.require(isinstance(origins, dict) and len(origins) <= 100
                          and all(contract.qid(qid) and registry.observed_date(when) <= day
                                  for qid, when in origins.items()))
    return state


def country_origin(row, artist, *, today):
    """Single consistent P495 observation, bound to an active admitted group.

    These are CC0 source claims, not verified country labels or editorial facts.
    Multiple historical claims remain in memory but never become a single hint.
    """
    if (row is None or row["status"] == "identity_unconfirmed"
            or artist["artistType"] != "Group"
            or row["musicbrainzId"] != artist["musicbrainzId"]):
        return None
    origins = row.get(ORIGIN, {})
    if len(origins) != 1:
        return None
    qid, observed = next(iter(origins.items()))
    if not registry.observed_date(artist["admittedAt"]) <= registry.observed_date(observed) <= today:
        return None
    return {"countryWikidataId": qid, "observedOn": observed,
            "sourceProperty": "P495", "sourceLicense": "CC0-1.0"}


def attempt_due(state, *, today):
    """Distinguish a service hold from a completed observation.

    Every successful response records at least one group on lastAttempt.
    A hold records no group. Reuse that existing invariant, without a new
    checkpoint field or extra request; the common lease and Retry-After
    remain mandatory. Never repeat an attempt on the same UTC day.
    """
    last = state["lastAttempt"]
    if last is None:
        return True
    observed = any(row["observedOn"] == last for row in state["groups"].values())
    interval = INTERVAL_DAYS if observed else HELD_INTERVAL_DAYS
    return (today-registry.observed_date(last)).days >= interval


def select(memory, international, *, today, batch=None):
    registry.validate(international)
    state = read(memory, today=today)
    if not attempt_due(state, today=today):
        return []
    known = {(h["wikidataId"], h["musicbrainzId"])
             for report in (batch or {}).get("reports", {}).values()
             for h in report.get("logoFileHints", [])}
    due = []
    for q, row in international["artists"].items():
        m = row["musicbrainzId"]
        if row["artistType"] != "Group" or registry.observed_date(row["admittedAt"]) > today or (q,m) in known:
            continue
        old = state["groups"].get(q)
        if old and old["musicbrainzId"] == m:
            if old["status"] == "found" or (today-registry.observed_date(old["observedOn"])).days < RETRY_DAYS:
                continue
        due.append((row["admittedAt"], q))
    return sorted(q for _,q in sorted(due)[:LIMIT])


def apply(memory, international, selected, response, *, today):
    """Parent replays raw fixed-QID response; no fuzzy matching or scope change."""
    registry.validate(international)
    old = read(memory, today=today)
    scope.require(isinstance(selected, list) and 1 <= len(selected) <= LIMIT
                  and selected == sorted(set(selected))
                  and attempt_due(old, today=today))
    scope.require(response is None or isinstance(response, dict) and set(response) == set(selected))
    result = copy.deepcopy(memory)
    state = copy.deepcopy(old)
    state["lastAttempt"] = today.isoformat()
    for q in selected:
        artist = international["artists"].get(q)
        scope.require(artist is not None and artist["artistType"] == "Group"
                      and registry.observed_date(artist["admittedAt"]) <= today)
        if response is None:
            continue
        entity = response[q]
        files = []
        status = "identity_unconfirmed"
        prior = old["groups"].get(q)
        origins = copy.deepcopy(prior.get(ORIGIN, {})) if (
            prior and prior["musicbrainzId"] == artist["musicbrainzId"]) else {}
        try:
            if (isinstance(entity, dict) and entity.get("id") == q and "missing" not in entity
                    and contract.claim_values(entity, "P434", "external-id") == {artist["musicbrainzId"]}
                    and contract.claim_values(entity, "P31", "wikibase-item") == {"Q215380"}):
                files = claims.filenames(entity)
                status = "found" if files else "no_logo"
        except (ValueError, TypeError, KeyError):
            pass
        # P495 is country of origin, not citizenship (P27), country (P17)
        # or place of formation (P740). Invalid claims must not affect logos.
        if status != "identity_unconfirmed":
            try:
                countries = contract.claim_values(entity, "P495", "wikibase-item")
                # A bounded history prevents silent replacement of a prior claim.
                for country in sorted(countries - set(origins))[:100-len(origins)]:
                    origins[country] = today.isoformat()
            except (ValueError, TypeError, KeyError):
                pass
        state["groups"][q] = {"musicbrainzId": artist["musicbrainzId"], "observedOn": today.isoformat(),
                              "status": status, "commonsFilenames": files,
                              **({ORIGIN: origins} if origins else {})}
    result[FIELD] = state
    read(result, today=today)
    return result
