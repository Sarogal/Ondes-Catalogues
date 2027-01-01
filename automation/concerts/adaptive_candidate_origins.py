"""Private observation receipts for registered Concerts venue sources.

A receipt binds a discovery batch, source and exact candidate identity.
It is not editorial proof, a publication receipt or a source reward.
"""
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import re

SCHEMA = "grossesondes.concert.candidate-origins.v1"
# Stable raw identity only; triage annotates without changing these fields.
FIELDS = ("candidateId", "source", "sourceUrl", "date", "name", "leadArtist",
          "venue", "city", "department", "venueCatalogueId", "classification",
          "ticketUrl", "artistNamesToVerify", "venueCityHintOnly",
          "cancellationNotice")


def digest(candidate):
    if not isinstance(candidate, dict) or not valid_id(candidate.get("candidateId"), 240):
        return None
    try:
        payload = json.dumps({k: candidate.get(k) for k in FIELDS},
                             ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    except (ValueError, TypeError, UnicodeError):
        return None


def valid_id(value, limit=160):
    return isinstance(value, str) and 0 < len(value) <= limit and not any(c.isspace() for c in value)


def stamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


class Tracker:
    def __init__(self):
        self._seen = defaultdict(set)

    def capture(self, source, candidate):
        if not isinstance(candidate, dict) or not valid_id(candidate.get("candidateId"), 240):
            return
        identity = digest(candidate)
        sid = source.get("id")
        # An unknown source competes with valid sources; never erase ambiguity.
        self._seen[candidate["candidateId"]].add(
            (sid if valid_id(sid) else None, identity))

    def export(self, candidates, nonvenue, checks):
        """One binding only if all observations agree and no other channel collides."""
        other = {r.get("candidateId") for r in nonvenue}
        counts = Counter(r.get("candidateId") for r in candidates)
        eligible = eligible_sources(checks)
        rows = []
        for candidate in candidates:
            cid = candidate.get("candidateId")
            seen = self._seen.get(cid, set())
            if cid in other or counts[cid] != 1 or len(seen) != 1:
                continue
            sid, identity = next(iter(seen))
            if sid in eligible and identity is not None and digest(candidate) == identity:
                rows.append(dict(candidateId=cid, sourceId=sid, identityDigest=identity))
        return {"schema": SCHEMA, "bindings": sorted(rows, key=lambda row: row["candidateId"])}


def eligible_sources(checks):
    if not isinstance(checks, list):
        return set()
    rows = [r for r in checks if isinstance(r, dict) and valid_id(r.get("sourceId"))]
    counts = Counter(r["sourceId"] for r in rows)
    eligible = set()
    for row in rows:
        sid = row["sourceId"]
        cost = row.get("transportObservation")
        if counts[sid] != 1 or row.get("error") or not isinstance(cost, dict) or cost.get("schema") != "grossesondes.source-transport.v1":
            continue
        kinds = cost.get("kinds")
        root = kinds.get("root") if isinstance(kinds, dict) else None
        if not isinstance(root, dict):
            continue
        if (all(type(root.get(k)) is int and 0 <= root[k] <= 100_000_000
                for k in ("logicalCalls", "dispatches", "failedCalls", "elapsedMs"))
                and root["logicalCalls"] > root["failedCalls"]
                and root["dispatches"] > 0):
            eligible.add(sid)
    return eligible


def receipts(discovery, candidates, now):
    """Check optional metadata again at archive boundary; malformed is unknown."""
    block = discovery.get("venueCandidateOrigins")
    observed = stamp(discovery.get("generatedAt"))
    archived = stamp(now)
    slot = discovery.get("scanSlot")
    if (not isinstance(block, dict) or block.get("schema") != SCHEMA
            or not isinstance(block.get("bindings"), list)
            or observed is None or archived is None or observed > archived
            or type(slot) is not int or slot not in (0, 1, 2)):
        return {}
    eligible = eligible_sources(discovery.get("venueChecks"))
    bindings = defaultdict(list)
    for row in block["bindings"]:
        if isinstance(row, dict) and valid_id(row.get("candidateId"), 240):
            bindings[row["candidateId"]].append(row)
    result = {}
    counts = Counter(c.get("candidateId") for c in candidates)
    for candidate in candidates:
        cid = candidate.get("candidateId")
        rows = bindings.get(cid, [])
        if counts[cid] != 1 or len(rows) != 1:
            continue
        row = rows[0]
        sid, identity = row.get("sourceId"), row.get("identityDigest")
        if (valid_id(sid) and sid in eligible and isinstance(identity, str)
                and re.fullmatch(r"[0-9a-f]{64}", identity)
                and digest(candidate) == identity):
            result[cid] = {"schema": SCHEMA, "sourceId": sid, "identityDigest": identity,
                           "observedAt": observed.isoformat(), "scanSlot": slot}
    return result
