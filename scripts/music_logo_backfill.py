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
ORIGIN_CHECK = "countryOriginCheck"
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
                      and set(row) - {ORIGIN, ORIGIN_CHECK} == {"musicbrainzId", "observedOn", "status", "commonsFilenames"}
                      and contract.mbid(row["musicbrainzId"]))
        day = registry.observed_date(row["observedOn"])
        scope.require(last is not None and day <= last
                      and row["status"] in ("found", "no_logo", "identity_unconfirmed"))
        files = row["commonsFilenames"]
        scope.require(isinstance(files, list) and len(files) <= claims.MAX_LOGOS
                      and all(claims.valid_filename(n) for n in files)
                      and files == sorted(set(files)) and bool(files) == (row["status"] == "found"))
        origin_day = day
        if ORIGIN_CHECK in row:
            checked = row[ORIGIN_CHECK]
            scope.require(isinstance(checked, dict) and set(checked) == {"observedOn", "identityConfirmed"}
                          and type(checked["identityConfirmed"]) is bool)
            origin_day = registry.observed_date(checked["observedOn"])
            scope.require(day <= origin_day <= last)
        if ORIGIN in row:
            origins = row[ORIGIN]
            scope.require(isinstance(origins, dict) and len(origins) <= 100
                          and all(contract.qid(qid) and registry.observed_date(when) <= origin_day
                                  for qid, when in origins.items()))
    return state


def country_origin(row, artist, *, today):
    """Single consistent P495 observation, bound to an active admitted group.

    These are CC0 source claims, not verified country labels or editorial facts.
    Multiple historical claims remain in memory but never become a single hint.
    """
    if (row is None or row["status"] == "identity_unconfirmed"
            or not row.get(ORIGIN_CHECK, {"identityConfirmed": True})["identityConfirmed"]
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
    A hold records no group or country check. Reuse the same lease and
    Retry-After without an extra request. Never repeat on the same UTC day.
    """
    last = state["lastAttempt"]
    if last is None:
        return True
    observed = any(row["observedOn"] == last or row.get(ORIGIN_CHECK, {}).get("observedOn") == last
                   for row in state["groups"].values())
    interval = INTERVAL_DAYS if observed else HELD_INTERVAL_DAYS
    return (today-registry.observed_date(last)).days >= interval


def plan(memory, international, *, today, batch=None):
    """Combined logo/origin work first; spare places fill legacy origin checks.

    An origin-only check never resets the old logo timestamp or status.
    Legacy origin observations count as already checked. The same shared
    interval, fixed request and overall 50-QID cap cover both purposes.
    """
    registry.validate(international)
    state = read(memory, today=today)
    if not attempt_due(state, today=today):
        return [], []
    known = {(h["wikidataId"], h["musicbrainzId"])
             for report in (batch or {}).get("reports", {}).values()
             for h in report.get("logoFileHints", [])}
    due, origins = [], []
    for q, row in international["artists"].items():
        m = row["musicbrainzId"]
        if row["artistType"] != "Group" or registry.observed_date(row["admittedAt"]) > today:
            continue
        old = state["groups"].get(q)
        same = old is not None and old["musicbrainzId"] == m
        batch_known = (q, m) in known
        # A batch logo hint is not a country observation. In the absence of
        # a matching backfill row, include this pair in a normal combined
        # P154/P495 lookup, after groups with no batch logo hint.
        # An interrupted identity check can be retried on the ordinary
        # 90-day schedule. Keep batch logo evidence in its own memory.
        if (not same or (old["status"] != "found"
                and (not batch_known or old["status"] == "identity_unconfirmed")
                and (today-registry.observed_date(old["observedOn"])).days >= RETRY_DAYS)):
            due.append((int(batch_known), row["admittedAt"], q))
        elif (same and old["status"] in ("found", "no_logo")
                and ORIGIN_CHECK not in old and ORIGIN not in old
                and (today-registry.observed_date(old["observedOn"])).days >= INTERVAL_DAYS):
            origins.append((row["admittedAt"], q))
    logo_ids = sorted(q for _,_,q in sorted(due)[:LIMIT])
    origin_ids = sorted(q for _,q in sorted(origins)[:LIMIT-len(logo_ids)])
    return logo_ids, origin_ids


def select(memory, international, *, today, batch=None):
    logos, origins = plan(memory, international, today=today, batch=batch)
    return sorted(logos + origins)


def apply(memory, international, selected, response, *, today, batch=None):
    """Parent replays raw fixed-QID response; no fuzzy matching or scope change."""
    registry.validate(international)
    old = read(memory, today=today)
    scope.require(isinstance(selected, list) and 1 <= len(selected) <= LIMIT
                  and selected == sorted(set(selected))
                  and attempt_due(old, today=today))
    logos, country_only = plan(memory, international, today=today, batch=batch)
    scope.require(set(selected) <= set(logos + country_only))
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
        identity = False
        prior = old["groups"].get(q)
        origins = copy.deepcopy(prior.get(ORIGIN, {})) if (
            prior and prior["musicbrainzId"] == artist["musicbrainzId"]) else {}
        try:
            if (isinstance(entity, dict) and entity.get("id") == q and "missing" not in entity
                    and contract.claim_values(entity, "P434", "external-id") == {artist["musicbrainzId"]}
                    and contract.claim_values(entity, "P31", "wikibase-item") == {"Q215380"}):
                identity = True
                if q not in country_only:
                    files = claims.filenames(entity)
                    status = "found" if files else "no_logo"
        except (ValueError, TypeError, KeyError):
            pass
        # P495 is country of origin, not citizenship (P27), country (P17)
        # or place of formation (P740). Invalid claims must not affect logos.
        if identity:
            try:
                countries = contract.claim_values(entity, "P495", "wikibase-item")
                # A bounded history prevents silent replacement of a prior claim.
                for country in sorted(countries - set(origins))[:100-len(origins)]:
                    origins[country] = today.isoformat()
            except (ValueError, TypeError, KeyError):
                pass
        # A country-only response must not erase or redate the logo already held.
        row = copy.deepcopy(prior) if q in country_only else {
            "musicbrainzId": artist["musicbrainzId"], "observedOn": today.isoformat(),
            "status": status, "commonsFilenames": files}
        row[ORIGIN_CHECK] = {"observedOn": today.isoformat(), "identityConfirmed": identity}
        if origins:
            row[ORIGIN] = origins
        state["groups"][q] = row
    result[FIELD] = state
    read(result, today=today)
    return result


def metric_keys(report):
    """Validate old aggregate reports and new disjoint logo/origin counts."""
    checked, found = report.get("logoBackfillChecked"), report.get("logoBackfillFound")
    origins = report.get("countryOnlyChecked", 0)
    scope.require(type(checked) is int and type(found) is int and type(origins) is int
                  and 0 <= found <= checked and 0 <= origins and checked + origins <= LIMIT
                  and report.get("serviceHeld") is (checked + origins == 0))
    return {"logoBackfillChecked", "logoBackfillFound", "serviceHeld"} | (
        {"countryOnlyChecked"} if "countryOnlyChecked" in report else set())
