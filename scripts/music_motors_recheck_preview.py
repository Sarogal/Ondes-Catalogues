"""Offline-only P0 rehearsal of a shared authority consumer's recheck queue.

Not a feed reader, identity resolver, admission authority or Publisher.
Callers must eventually supply independently authenticated, current authority
decisions for every observed performer. No I/O, network, ledger or workflow.
"""
from datetime import date
import hashlib
import json

TERMINAL = frozenset({"approved", "rejected", "superseded"})
REVIEWABLE = frozenset({"genre_unknown", "genre_tag_review"})
IDENTITY_STATES = frozenset({"reviewed", "unresolved", "ambiguous"})
ADMISSION_STATES = frozenset({"included", "revoked", "unknown"})


def _token(row, decisions):
    # A revision change by itself does not wake every event; changed evidence
    # or a changed observation does. A revocation changes this token too.
    payload = [row["observationDigest"], decisions]
    return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def preview(rows, *, today, authority_current, limit, previous_tokens=None):
    """Plan bounded review, never approve. Tokens are hypothetical receipts.

    Each row contains an event key, candidate observation digest, date, bucket,
    status, named bill decisions, and existing independent blocker codes.
    Decisions are an internal test seam, not the proposed wire schema.
    """
    if type(today) is not date or type(limit) is not int or limit < 0:
        raise ValueError("invalid rehearsal parameters")
    result = {"tasks": [], "held": {}, "eventPublicationAllowed": False,
              "persistencePerformed": False}
    if authority_current is not True:
        result["held"]["authority_stale"] = len(rows)
        return result
    previous_tokens = previous_tokens or {}
    seen = set()
    eligible = []
    for row in rows:
        key = row["eventKey"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError("invalid or duplicate candidate key")
        seen.add(key)
        day = date.fromisoformat(row["date"])
        if day.isoformat() != row["date"]:
            raise ValueError("noncanonical date")
        if (day < today or row["status"] in TERMINAL
                or row["bucket"] not in REVIEWABLE):
            continue
        if row["status"] != "pending_review":
            raise ValueError("unknown candidate state")
        blockers = row["otherBlockers"]
        if not isinstance(blockers, list) or not all(isinstance(b, str) for b in blockers):
            raise ValueError("invalid blocker list")
        if {"cancelled", "possible_duplicate", "festival_overlap"}.intersection(blockers):
            continue
        decisions = row["bill"]
        if (not isinstance(decisions, list) or not decisions
                or not isinstance(row["observationDigest"], str)
                or not row["observationDigest"]):
            raise ValueError("missing observation or bill")
        for d in decisions:
            if (not isinstance(d, dict)
                    or set(d) != {"name", "reference", "identity", "admission", "evidenceDigest"}
                    or not isinstance(d["name"], str) or not d["name"]
                    or d["identity"] not in IDENTITY_STATES
                    or d["admission"] not in ADMISSION_STATES
                    or (d["identity"] == "reviewed" and
                        (not isinstance(d["reference"], str) or not d["reference"]
                         or not isinstance(d["evidenceDigest"], str) or not d["evidenceDigest"]))):
                raise ValueError("invalid authority decision")
        if not any(d["identity"] == "reviewed" and d["admission"] == "included"
                   for d in decisions):
            continue
        fingerprint = _token(row, decisions)
        if previous_tokens.get(key) == fingerprint:
            continue
        eligible.append((day, key, fingerprint, blockers, decisions))
    for day, key, fingerprint, blockers, decisions in sorted(eligible)[:limit]:
        result["tasks"].append({"eventKey": key, "date": day.isoformat(),
                                "reviewToken": fingerprint,
                                "otherBlockers": list(blockers),
                                "bill": [dict(d) for d in decisions],
                                "eventPublicationAllowed": False})
    return result
