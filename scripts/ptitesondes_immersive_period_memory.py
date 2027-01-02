"""Durable private memory for immersive date-range research, never admission.

Source claims coexist by exact URL, normalised title and explicit range.
Repeated observations are idempotent; changed dates never erase prior claims.
No network reads, venue guesses, session expansion, or publisher interface.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import ipaddress
import json
import re
from urllib.parse import urlsplit

from proof import norm
from ptitesondes_immersive_period_research import MAX_PERIOD_DAYS

SCHEMA = "ptitesondes.private_immersive_period_memory.v1"
MAX_MEMORY_BYTES = 5_000_000
MAX_PERIODS = 4000
MAX_OBSERVATIONS = 512
MAX_REPORTS = 16
REF = re.compile(r"[a-f0-9]{64}\Z")
FLAGS = {"schedule_verified": False, "location_verified": False,
         "organizer_verified": False, "rights_reviewed": False,
         "publication_ready": False, "public_writes": 0}
HINT_FIELDS = {"title_hint", "category_hint_only", "date_start_claim",
               "date_end_claim", *FLAGS}
OBS_FIELDS = {"day", "report_ref", "origin", "municipal_url"}


def _day(value):
    try:
        if type(value) is str and date.fromisoformat(value).isoformat() == value:
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise ValueError("invalid_period_memory_day")


def _source_shape(value):
    """Storage syntax only, never URL authority or permission to fetch.

    Retain historical evidence even if live robots exclusions later change.
    Future readers must always reapply their own current network policy.
    """
    if (type(value) is not str or not 1 <= len(value) <= 1000
            or re.search(r"[\x00-\x20\x7f\\]", value)):
        return False
    try:
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname
                or "." not in url.hostname or url.username or url.password
                or url.port not in (None, 443) or url.fragment
                or "%" in url.netloc or "@" in url.netloc
                or url.hostname.endswith((".local", ".localhost", ".internal",
                                          ".test", ".invalid"))):
            return False
        try:
            ipaddress.ip_address(url.hostname)
            return False
        except ValueError:
            return True
    except ValueError:
        return False


def _validate_hint(hint):
    if (type(hint) is not dict or set(hint) != HINT_FIELDS
            or hint["category_hint_only"] != "parcours-immersif"
            or type(hint["title_hint"]) is not str
            or not 1 <= len(hint["title_hint"]) <= 300
            or not norm(hint["title_hint"])
            or re.search(r"[\x00-\x1f\x7f]", hint["title_hint"])
            or any(type(hint[k]) is not type(expected) or hint[k] != expected
                   for k, expected in FLAGS.items())):
        raise ValueError("invalid_unverified_period_hint")
    start = _day(hint["date_start_claim"])
    end = _day(hint["date_end_claim"])
    if not start < end or (end - start).days > MAX_PERIOD_DAYS:
        raise ValueError("invalid_unverified_period_range")
    return end


def _identity(source_url, hint):
    raw = json.dumps([source_url, norm(hint["title_hint"]),
                      hint["date_start_claim"], hint["date_end_claim"]],
                     ensure_ascii=False, separators=(",", ":"))
    return sha256(raw.encode("utf-8")).hexdigest()


def _observation_key(obs):
    return (obs["day"], obs["report_ref"], obs["origin"],
            obs["municipal_url"] or "")


def _validate_observation(obs, end, today):
    if (type(obs) is not dict or set(obs) != OBS_FIELDS
            or type(obs["report_ref"]) is not str
            or not REF.fullmatch(obs["report_ref"])
            or obs["origin"] not in ("oa_link", "municipal_link")
            or (obs["origin"] == "oa_link" and obs["municipal_url"] is not None)
            or (obs["origin"] == "municipal_link"
                and not _source_shape(obs["municipal_url"]))):
        raise ValueError("invalid_period_observation")
    seen_day = _day(obs["day"])
    if seen_day > min(end, today):
        raise ValueError("invalid_period_observation_day")


def _read_previous(previous, today):
    if previous is None:
        return {}
    if (type(previous) is not dict or set(previous) != {"schema", "periods"}
            or previous["schema"] != SCHEMA or type(previous["periods"]) is not list
            or len(previous["periods"]) > MAX_PERIODS):
        raise ValueError("invalid_period_memory")
    indexed = {}
    for row in previous["periods"]:
        if (type(row) is not dict or set(row) != {
                "id", "source_url", "hint", "observations"}
                or not _source_shape(row["source_url"])
                or type(row["observations"]) is not list
                or not 1 <= len(row["observations"]) <= MAX_OBSERVATIONS):
            raise ValueError("invalid_period_memory_row")
        end = _validate_hint(row["hint"])
        ident = _identity(row["source_url"], row["hint"])
        if row["id"] != ident or ident in indexed:
            raise ValueError("invalid_period_memory_identity")
        keys = set()
        for obs in row["observations"]:
            _validate_observation(obs, end, today)
            key = _observation_key(obs)
            if key in keys:
                raise ValueError("duplicate_period_observation")
            keys.add(key)
        indexed[ident] = deepcopy(row)
    return indexed


def reconcile_period_memory(previous, reports, today):
    """Return bounded memory and aggregate-only counters, no mutation.

    Replaying a report cannot inflate the observations. Alternative periods
    remain separate claims, not silently updated or regarded as confirmed.
    Capacity exhaustion deliberately stops before overwriting private state.
    """
    if (type(today) is not date or type(reports) is not list
            or len(reports) > MAX_REPORTS):
        raise ValueError("invalid_period_memory_batch")
    indexed = _read_previous(previous, today)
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
            raise ValueError("invalid_period_research_report")
        for field, url_key, origin in (
                ("private_oa_url_reviews", "url", "oa_link"),
                ("private_research_reviews", "source_url", "municipal_link")):
            rows = report["review"].get(field, [])
            if type(rows) is not list or len(rows) > 5:
                raise ValueError("invalid_period_research_rows")
            for row in rows:
                if type(row) is not dict:
                    raise ValueError("invalid_period_research_row")
                hint = row.get("private_immersive_period_hint")
                if hint is None:
                    continue
                end = _validate_hint(hint)
                source = row.get(url_key)
                if not _source_shape(source):
                    raise ValueError("invalid_period_source_url")
                obs = {"day": report["day"], "report_ref": report["ref"],
                       "origin": origin, "municipal_url":
                           row.get("municipal_url") if origin == "municipal_link" else None}
                _validate_observation(obs, end, today)
                ident = _identity(source, hint)
                if ident not in indexed:
                    if len(indexed) >= MAX_PERIODS:
                        raise ValueError("period_memory_capacity_requires_partition")
                    indexed[ident] = {"id": ident, "source_url": source,
                                      "hint": deepcopy(hint), "observations": []}
                item = indexed[ident]
                if _observation_key(obs) not in {
                        _observation_key(x) for x in item["observations"]}:
                    if len(item["observations"]) >= MAX_OBSERVATIONS:
                        raise ValueError("period_observation_capacity_requires_partition")
                    item["observations"].append(obs)
                    new_observations += 1
    periods = [indexed[key] for key in sorted(indexed)]
    for row in periods:
        row["observations"].sort(key=_observation_key)
    memory = {"schema": SCHEMA, "periods": periods}
    # Match the actual atomic JSON writer, including indentation/newline.
    size = len((json.dumps(memory, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    if size > MAX_MEMORY_BYTES:
        raise ValueError("period_memory_bytes_require_partition")
    summary = {"immersive_period_claims_saved": len(periods),
               "immersive_period_claims_new": len(periods) - before,
               "immersive_period_observations_new": new_observations,
               "immersive_period_claims_not_expired": sum(
                   _day(row["hint"]["date_end_claim"]) >= today for row in periods)}
    return memory, summary
