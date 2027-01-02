"""Private, bounded, idempotent memory of explicit puppet performance starts.

A remembered claim is historical evidence, not a confirmed current booking.
Neither missing starts nor alternative starts prove cancellation or admission.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import re
import unicodedata

from proof import norm
from ptitesondes_immersive_period_memory import (
    FLAGS, REF, MAX_REPORTS, MAX_OBSERVATIONS, _day, _source_shape,
    _observation_key, _validate_observation,
)
from ptitesondes_private_puppet_sessions import MAX_SLOTS, MAX_INDEPENDENT_HORIZON_DAYS

SCHEMA = "ptitesondes.private_puppet_start_memory.v1"
MAX_MEMORY_BYTES = 5_000_000
MAX_CLAIMS = 4000
PRIVATE_FLAGS = {**FLAGS, "publisher_connected": False,
                 "source_author_independently_verified": False}
BASE_FIELDS = {"title_hint", "category_hint_only", *PRIVATE_FLAGS}
START = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z")


def _validate_base(hint):
    title = hint["title_hint"]
    if (type(title) is not str or not 1 <= len(title) <= 300
            or not norm(title)
            or any(unicodedata.category(c).startswith("C") for c in title)
            or hint["category_hint_only"] != "spectacle-jeunesse"
            or any(type(hint[k]) is not type(v) or hint[k] != v
                   for k, v in PRIVATE_FLAGS.items())):
        raise ValueError("invalid_private_puppet_hint")


def _validate_start(slot):
    if (type(slot) is not dict or set(slot) != {"date", "start_local"}
            or type(slot["start_local"]) is not str
            or not START.fullmatch(slot["start_local"])):
        raise ValueError("invalid_private_puppet_start")
    return _day(slot["date"])


def _identity(url, hint, slot):
    raw = json.dumps([url, norm(hint["title_hint"]), slot["date"],
                      slot["start_local"]], ensure_ascii=False, separators=(",", ":"))
    return sha256(raw.encode("utf-8")).hexdigest()


def _validate_seen(obs, day, today):
    _validate_observation(obs, day, today)
    if (day - _day(obs["day"])).days > MAX_INDEPENDENT_HORIZON_DAYS:
        raise ValueError("private_puppet_start_outside_observation_horizon")


def _previous_index(previous, today):
    if previous is None:
        return {}
    if (type(previous) is not dict or set(previous) != {"schema", "claims"}
            or previous["schema"] != SCHEMA or type(previous["claims"]) is not list
            or len(previous["claims"]) > MAX_CLAIMS):
        raise ValueError("invalid_private_puppet_memory")
    indexed = {}
    for row in previous["claims"]:
        if (type(row) is not dict
                or set(row) != {"id", "source_url", "hint", "start", "observations"}
                or not _source_shape(row["source_url"])
                or type(row["hint"]) is not dict or set(row["hint"]) != BASE_FIELDS
                or type(row["observations"]) is not list
                or not 1 <= len(row["observations"]) <= MAX_OBSERVATIONS):
            raise ValueError("invalid_private_puppet_claim")
        _validate_base(row["hint"])
        day = _validate_start(row["start"])
        ident = _identity(row["source_url"], row["hint"], row["start"])
        if ident != row["id"] or ident in indexed:
            raise ValueError("invalid_private_puppet_identity")
        keys = set()
        for obs in row["observations"]:
            _validate_seen(obs, day, today)
            key = _observation_key(obs)
            if key in keys:
                raise ValueError("duplicate_private_puppet_observation")
            keys.add(key)
        indexed[ident] = deepcopy(row)
    return indexed


def reconcile_puppet_memory(previous, reports, today):
    """Preserve exact per-start claims and provenance before cursor advancement."""
    if type(today) is not date or type(reports) is not list or len(reports) > MAX_REPORTS:
        raise ValueError("invalid_private_puppet_memory_batch")
    indexed = _previous_index(previous, today)
    before = len(indexed)
    new_observations = 0
    for report in reports:
        if (type(report) is not dict or type(report.get("ref")) is not str
                or not REF.fullmatch(report["ref"])
                or type(report.get("review")) is not dict
                or report["review"].get("publication_ready") is not False
                or type(report["review"].get("public_writes")) is not int
                or report["review"]["public_writes"] != 0
                or _day(report.get("day")) > today):
            raise ValueError("invalid_private_puppet_report")
        for field, url_key, origin in (
                ("private_oa_url_reviews", "url", "oa_link"),
                ("private_research_reviews", "source_url", "municipal_link")):
            rows = report["review"].get(field, [])
            if type(rows) is not list or len(rows) > 5:
                raise ValueError("invalid_private_puppet_rows")
            for row in rows:
                if type(row) is not dict:
                    raise ValueError("invalid_private_puppet_row")
                hint = row.get("private_puppet_programme_hint")
                if hint is None:
                    continue
                if (type(hint) is not dict or set(hint) != BASE_FIELDS | {"exact_start_claims"}
                        or type(hint["exact_start_claims"]) is not list
                        or not 1 <= len(hint["exact_start_claims"]) <= MAX_SLOTS):
                    raise ValueError("invalid_private_puppet_programme")
                _validate_base(hint)
                source = row.get(url_key)
                if not _source_shape(source):
                    raise ValueError("invalid_private_puppet_source_url")
                obs = {"day": report["day"], "report_ref": report["ref"],
                       "origin": origin, "municipal_url":
                           row.get("municipal_url") if origin == "municipal_link" else None}
                base = {k: hint[k] for k in sorted(BASE_FIELDS)}
                seen = set()
                for slot in hint["exact_start_claims"]:
                    day = _validate_start(slot)
                    _validate_seen(obs, day, today)
                    ident = _identity(source, base, slot)
                    if ident in seen:
                        raise ValueError("duplicate_private_puppet_start")
                    seen.add(ident)
                    if ident not in indexed:
                        if len(indexed) >= MAX_CLAIMS:
                            raise ValueError("puppet_memory_capacity_requires_partition")
                        indexed[ident] = {"id": ident, "source_url": source,
                                          "hint": deepcopy(base), "start": deepcopy(slot),
                                          "observations": []}
                    item = indexed[ident]
                    if _observation_key(obs) not in {
                            _observation_key(x) for x in item["observations"]}:
                        if len(item["observations"]) >= MAX_OBSERVATIONS:
                            raise ValueError("puppet_observation_capacity_requires_partition")
                        item["observations"].append(obs.copy())
                        new_observations += 1
    claims = [indexed[key] for key in sorted(indexed)]
    for row in claims:
        row["observations"].sort(key=_observation_key)
    memory = {"schema": SCHEMA, "claims": claims}
    if len((json.dumps(memory, ensure_ascii=False, indent=2) + "\n").encode("utf-8")) > MAX_MEMORY_BYTES:
        raise ValueError("puppet_memory_bytes_require_partition")
    return memory, {
        "puppet_start_claims_saved": len(claims),
        "puppet_start_claims_new": len(claims) - before,
        "puppet_start_observations_new": new_observations,
        "puppet_start_claims_date_not_expired": sum(
            _day(row["start"]["date"]) >= today for row in claims),
    }
