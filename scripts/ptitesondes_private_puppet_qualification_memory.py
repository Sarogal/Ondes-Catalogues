"""Private qualification history: an adverse observation stays a hold.

A source claiming that a show is scheduled again is not independent proof of
reinstatement. Missing observations or incomplete evidence cannot clear a hold.
Store structured location/organizer variants separately; never infer a merged
identity from fields collected at different times. No publisher interface.
"""
from copy import deepcopy
from datetime import date
import json
import unicodedata

from proof import norm
from ptitesondes_immersive_period_memory import (
    REF, FLAGS, MAX_REPORTS, MAX_OBSERVATIONS, _day, _source_shape,
    _observation_key,
)
from ptitesondes_private_puppet_memory import (
    _identity, _validate_start, _validate_seen, MAX_CLAIMS,
    BASE_FIELDS, _validate_base,
)
from ptitesondes_private_puppet_sessions import MAX_SLOTS

SCHEMA = "ptitesondes.private_puppet_qualification_memory.v1"
MAX_MEMORY_BYTES = 5_000_000
SCREEN_FLAGS = {**FLAGS, "publisher_connected": False}
SCREEN_FIELDS = {"title_hint", "held_adverse_or_ambiguous_date_count",
                 "private_held_start_claims", "private_session_claims", *SCREEN_FLAGS}
ADVERSE = "adverse_structured_status_requires_review"
AMBIGUOUS = "same_page_structured_identity_ambiguous"
STRUCTURED = "same_page_structured_start_unverified"
VISIBLE = "visible_start_only"
IDENTITY_FIELDS = ("venue_claim", "city_claim", "organizer_claim")
OBS_FIELDS = {"day", "report_ref", "origin", "municipal_url", "status", *IDENTITY_FIELDS}


def _text_claim(value):
    return (type(value) is str and 1 <= len(value) <= 300 and bool(norm(value))
            and not any(unicodedata.category(c).startswith("C") for c in value))


def _validate_observation(obs, start_day, today):
    if (type(obs) is not dict or set(obs) != OBS_FIELDS
            or obs["status"] not in (ADVERSE, AMBIGUOUS, STRUCTURED, VISIBLE)
            or any(v is not None and (obs["status"] != STRUCTURED or not _text_claim(v))
                   for v in (obs[k] for k in IDENTITY_FIELDS))):
        raise ValueError("invalid_private_puppet_qualification_observation")
    origin = {k: obs[k] for k in ("day", "report_ref", "origin", "municipal_url")}
    _validate_seen(origin, start_day, today)


def _key(obs):
    return (*_observation_key(obs), obs["status"],
            *(obs[k] or "" for k in IDENTITY_FIELDS))


def qualification_hold_reason(row):
    """Derive a sticky hold from the validated history, never a clearance."""
    observations = row["observations"]
    if any(v["status"] == ADVERSE for v in observations):
        return "adverse_status_requires_independent_review"
    if any(v["status"] == AMBIGUOUS for v in observations):
        return "identity_conflict_requires_independent_review"
    for field in IDENTITY_FIELDS:
        if len({norm(v[field]) for v in observations if v[field] is not None}) > 1:
            return "identity_conflict_requires_independent_review"
    return None


def _index(previous, today):
    if previous is None:
        return {}
    if (type(previous) is not dict or set(previous) != {"schema", "claims"}
            or previous["schema"] != SCHEMA or type(previous["claims"]) is not list
            or len(previous["claims"]) > MAX_CLAIMS):
        raise ValueError("invalid_private_puppet_qualification_memory")
    indexed = {}
    for row in previous["claims"]:
        if (type(row) is not dict or set(row) != {
                "id", "source_url", "title_hint", "start", "observations"}
                or not _source_shape(row["source_url"]) or not _text_claim(row["title_hint"])
                or type(row["observations"]) is not list
                or not 1 <= len(row["observations"]) <= MAX_OBSERVATIONS):
            raise ValueError("invalid_private_puppet_qualification_claim")
        day = _validate_start(row["start"])
        ident = _identity(row["source_url"], row, row["start"])
        if ident != row["id"] or ident in indexed:
            raise ValueError("invalid_private_puppet_qualification_identity")
        keys = set()
        for obs in row["observations"]:
            _validate_observation(obs, day, today)
            if _key(obs) in keys:
                raise ValueError("duplicate_private_puppet_qualification_observation")
            keys.add(_key(obs))
        indexed[ident] = deepcopy(row)
    return indexed


def _screen_rows(row):
    screen = row.get("private_puppet_qualification_screen")
    if screen is None:
        return None, []
    if (type(screen) is not dict or set(screen) != SCREEN_FIELDS
            or not _text_claim(screen["title_hint"])
            or any(type(screen[k]) is not type(v) or screen[k] != v
                   for k, v in SCREEN_FLAGS.items())
            or type(screen["held_adverse_or_ambiguous_date_count"]) is not int
            or type(screen["private_held_start_claims"]) is not list
            or type(screen["private_session_claims"]) is not list):
        raise ValueError("invalid_private_puppet_qualification_screen")
    held = screen["private_held_start_claims"]
    positive = screen["private_session_claims"]
    if (len(held) != screen["held_adverse_or_ambiguous_date_count"]
            or not 1 <= len(held) + len(positive) <= MAX_SLOTS):
        raise ValueError("invalid_private_puppet_qualification_screen_count")
    hint = row.get("private_puppet_programme_hint")
    if positive:
        if (type(hint) is not dict or set(hint) != BASE_FIELDS | {"exact_start_claims"}
                or hint["title_hint"] != screen["title_hint"]
                or type(hint["exact_start_claims"]) is not list):
            raise ValueError("private_puppet_qualification_hint_mismatch")
        _validate_base(hint)
    elif hint is not None:
        raise ValueError("private_puppet_qualification_hint_mismatch")
    result = []
    seen = set()
    for entries, is_held in ((held, True), (positive, False)):
        for entry in entries:
            fields = {"date", "start_local", "status"} | (set() if is_held else set(IDENTITY_FIELDS))
            if (type(entry) is not dict or set(entry) != fields
                    or (entry["status"] != ADVERSE if is_held else
                        entry["status"] not in (AMBIGUOUS, STRUCTURED, VISIBLE))):
                raise ValueError("invalid_private_puppet_qualification_start")
            slot = {k: entry[k] for k in ("date", "start_local")}
            _validate_start(slot)
            key = (slot["date"], slot["start_local"])
            if key in seen:
                raise ValueError("duplicate_private_puppet_qualification_start")
            seen.add(key)
            result.append((slot, entry["status"],
                           {k: entry.get(k) for k in IDENTITY_FIELDS}))
    if positive and [slot for slot, status, _ in result if status != ADVERSE] != hint["exact_start_claims"]:
        raise ValueError("private_puppet_qualification_hint_mismatch")
    return screen["title_hint"], result


def reconcile_qualification_memory(previous, reports, today):
    """Validate all evidence, reconcile immutable observations, return only counts publicly."""
    if type(today) is not date or type(reports) is not list or len(reports) > MAX_REPORTS:
        raise ValueError("invalid_private_puppet_qualification_batch")
    indexed = _index(previous, today)
    before = len(indexed)
    new_obs = 0
    for report in reports:
        if (type(report) is not dict or type(report.get("ref")) is not str
                or not REF.fullmatch(report["ref"]) or type(report.get("review")) is not dict
                or report["review"].get("publication_ready") is not False
                or type(report["review"].get("public_writes")) is not int
                or report["review"]["public_writes"] != 0
                or _day(report.get("day")) > today):
            raise ValueError("invalid_private_puppet_qualification_report")
        for field, url_key, origin in (
                ("private_oa_url_reviews", "url", "oa_link"),
                ("private_research_reviews", "source_url", "municipal_link")):
            rows = report["review"].get(field, [])
            if type(rows) is not list or len(rows) > 5:
                raise ValueError("invalid_private_puppet_qualification_rows")
            for row in rows:
                if type(row) is not dict:
                    raise ValueError("invalid_private_puppet_qualification_row")
                title, entries = _screen_rows(row)
                if not entries:
                    continue
                source = row.get(url_key)
                if not _source_shape(source):
                    raise ValueError("invalid_private_puppet_qualification_source")
                for slot, status, fields in entries:
                    obs = {"day": report["day"], "report_ref": report["ref"],
                           "origin": origin, "municipal_url":
                           row.get("municipal_url") if origin == "municipal_link" else None,
                           "status": status, **fields}
                    _validate_observation(obs, _validate_start(slot), today)
                    ident = _identity(source, {"title_hint": title}, slot)
                    if ident not in indexed:
                        if len(indexed) >= MAX_CLAIMS:
                            raise ValueError("puppet_qualification_capacity_requires_partition")
                        indexed[ident] = {"id": ident, "source_url": source,
                                          "title_hint": title, "start": slot, "observations": []}
                    item = indexed[ident]
                    if _key(obs) not in {_key(x) for x in item["observations"]}:
                        if len(item["observations"]) >= MAX_OBSERVATIONS:
                            raise ValueError("puppet_qualification_observation_capacity_requires_partition")
                        item["observations"].append(obs)
                        new_obs += 1
    claims = [indexed[key] for key in sorted(indexed)]
    for row in claims:
        row["observations"].sort(key=_key)
    memory = {"schema": SCHEMA, "claims": claims}
    if len((json.dumps(memory, ensure_ascii=False, indent=2) + "\n").encode("utf-8")) > MAX_MEMORY_BYTES:
        raise ValueError("puppet_qualification_bytes_require_partition")
    future = [row for row in claims if _day(row["start"]["date"]) >= today]
    holds = [qualification_hold_reason(row) for row in future]
    return memory, {
        "puppet_qualification_claims_saved": len(claims),
        "puppet_qualification_claims_new": len(claims) - before,
        "puppet_qualification_observations_new": new_obs,
        "puppet_qualification_future_adverse_holds": holds.count(
            "adverse_status_requires_independent_review"),
        "puppet_qualification_future_identity_holds": holds.count(
            "identity_conflict_requires_independent_review"),
        "puppet_qualification_future_without_known_hold_unverified": holds.count(None),
    }
