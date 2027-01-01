"""Private first-discovery links bound to measured regional page attempts.

A new review-only link is not a verified artist, event, or editorial reward.
Only exact same-pass report/state agreement earns a provenance link. Older
leads without measured origin stay unknown; rescans cannot fabricate one.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from automation.common import adaptive_source_shadow as shadow
from source_qualification import clean_url

SCHEMA = "grossesondes.festival.adaptive-regional-discovery-links.v1"
REPORT = "regional_festival_discoveries_review_only"
PENDING = "regional_festival_candidates_review_only"
OUTCOMES = "regional_festival_indexes_review_only"
MAX_ROWS = 10000
HEX = re.compile(r"[a-f0-9]{64}")
FIELDS = {"source", "method", "when", "pageDigest", "detailDigest", "titleDigest", "firstSeen"}
PARIS = ZoneInfo("Europe/Paris")


def digest(value):
    # Same canonical string digest as the later institutional lineage.
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def key(row):
    return (row["source"], row["method"], row["when"], row["detailDigest"])


def attempt_key(row):
    return (row["source"], row["method"], row["when"])


def valid(row, attempts):
    shadow.require(isinstance(row, dict) and set(row) == FIELDS
                   and all(isinstance(row[k], str) and HEX.fullmatch(row[k])
                           for k in ("pageDigest", "detailDigest", "titleDigest"))
                   and isinstance(row["source"], str) and isinstance(row["method"], str)
                   and shadow.timestamp(row["when"]) == row["when"]
                   and datetime.fromisoformat(row["when"]).astimezone(PARIS).date().isoformat()
                   == row["firstSeen"], "Invalid discovery provenance record")
    attempt = attempts.get(attempt_key(row))
    shadow.require(attempt is not None and attempt["status"] == "read"
                   and attempt["requests"] is not None and attempt["requests"] > 0
                   and attempt["raw_leads"] is not None and attempt["raw_leads"] > 0,
                   "Discovery link lacks measured successful attempt")


def build(previous, report, state, incoming, ledger, seeds, now):
    old = previous or {"schema": SCHEMA, "rows": []}
    shadow.require(old.get("schema") == SCHEMA and isinstance(old.get("rows"), list)
                   and len(old["rows"]) <= MAX_ROWS, "Invalid discovery provenance ledger")
    attempts = {attempt_key(r): r for r in ledger["rows"]}
    current = {attempt_key(r): r for r in incoming}
    saved = {}
    seen = set()
    for r in old["rows"]:
        identity = key(r)
        shadow.require(identity not in seen, "Duplicate retained discovery link")
        seen.add(identity)
        age = now.date() - datetime.fromisoformat(r["when"]).date()
        shadow.require(age >= timedelta(0), "Future discovery link")
        if age >= timedelta(days=shadow.WINDOW):
            continue
        valid(r, attempts)
        saved[identity] = dict(r)

    origins = {s["url"]: ("festival:" + s["id"], s["region"]) for s in seeds}
    pages = {}
    for raw in report[OUTCOMES]:
        origin = raw.get("index_url")
        page = raw.get("checked_url")
        if origin not in origins or not isinstance(page, str):
            continue
        sid, region = origins[origin]
        transport = raw.get("transportMethod")
        if transport not in ("urllib", "dns_pinned"):
            continue
        method = ("regional_index_root:" + transport if page == origin else
                  "regional_index_pagination:" + transport + ":" + hashlib.sha256(page.encode()).hexdigest())
        try:
            when = shadow.timestamp(raw.get("transportObservedAt"))
        except (ValueError, TypeError):
            continue
        attempt = current.get((sid, method, when))
        if (attempt is not None and attempt["status"] == "read"
                and attempt["requests"] and attempt["raw_leads"]):
            pages[(origin, page)] = attempt

    discoveries = report.get(REPORT, [])
    pending = state.get(PENDING, {})
    shadow.require(isinstance(discoveries, list) and len(discoveries) <= 100
                   and isinstance(pending, dict), "Invalid private new-link snapshot")
    counts = Counter(r.get("candidate_url") for r in discoveries
                     if isinstance(r, dict) and isinstance(r.get("candidate_url"), str))
    eligible = defaultdict(list)
    for r in discoveries:
        if not isinstance(r, dict):
            continue
        detail, origin, page = r.get("candidate_url"), r.get("source_index"), r.get("source_page")
        if not all(isinstance(x, str) for x in (detail, origin, page)) or origin not in origins:
            continue
        if (counts[detail] != 1 or r.get("new_this_pass") is not True
                or r.get("firstSeen") != report["date"] or r.get("lastSeen") != report["date"]
                or r.get("region") != origins[origin][1]
                or r.get("status") != "UNVERIFIED_THEME_LINK"
                or r.get("date_verified") is not False or r.get("publication_authorized") is not False
                or not isinstance(r.get("title"), str) or not r["title"].strip()
                or clean_url(detail) != detail or urlsplit(detail).hostname != urlsplit(origin).hostname
                or pending.get(detail) != {k: v for k, v in r.items() if k != "new_this_pass"}):
            continue
        attempt = pages.get((origin, page))
        if attempt is None:
            continue
        record = {"source": attempt["source"], "method": attempt["method"], "when": attempt["when"],
                  "pageDigest": digest(page), "detailDigest": digest(detail), "titleDigest": digest(r["title"]),
                  "firstSeen": r["firstSeen"]}
        valid(record, attempts)
        eligible[attempt_key(record)].append(record)
    # A report cannot introduce more distinct new links than the independently
    # corroborated measured raw-link count of that exact page attempt.
    for attempt_id, records in eligible.items():
        if len(records) > attempts[attempt_id]["raw_leads"]:
            continue
        for record in records:
            identity = key(record)
            shadow.require(identity not in saved or saved[identity] == record,
                           "Conflicting first-discovery provenance")
            saved[identity] = record
    shadow.require(len(saved) <= MAX_ROWS, "Discovery provenance capacity exceeded")
    multiplicity = Counter(r["detailDigest"] for r in saved.values())
    return {"schema": SCHEMA, "rows": [saved[k] for k in sorted(saved)],
            "ambiguousDetailDigests": sum(n > 1 for n in multiplicity.values()),
            "mode": "shadow", "sourceRewards": None, "publicationAllowed": False,
            "selectionApplied": False}
