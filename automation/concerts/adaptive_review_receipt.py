"""Private proposal-origin binding. Hashes are joins, not signatures or grants."""
from datetime import date
import hashlib
import json
from zoneinfo import ZoneInfo
if __package__:
    from .adaptive_candidate_origins import SCHEMA as ORIGIN_SCHEMA, digest, stamp, valid_id
else:
    from adaptive_candidate_origins import SCHEMA as ORIGIN_SCHEMA, digest, stamp, valid_id

SCHEMA = "grossesondes.concert.review-origin.v1"


def approval_digest(approval):
    if not isinstance(approval, dict):
        return None
    try:
        value = json.dumps(approval, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(value.encode("utf-8")).hexdigest()
    except (ValueError, TypeError, UnicodeError):
        return None


def _origin(value, identity):
    if not isinstance(value, dict) or value.get("schema") != ORIGIN_SCHEMA:
        return None
    sid, slot, instant = value.get("sourceId"), value.get("scanSlot"), stamp(value.get("observedAt"))
    if (not valid_id(sid) or value.get("identityDigest") != identity
            or type(slot) is not int or slot not in (0, 1, 2) or instant is None):
        return None
    return sid, instant, slot


def proposal_receipt(record, candidate, approval, today):
    """Emit only for a consistent first/current registered-source observation.

    Unknown/malformed metadata never blocks the existing editorial operation.
    The review date is the same civil day used by the existing verifier.
    """
    if not isinstance(record, dict) or not isinstance(candidate, dict) or not isinstance(approval, dict):
        return None
    if type(today) is not date:
        return None
    identity = digest(candidate)
    cid = candidate.get("candidateId")
    if (identity is None or record.get("candidateId") != cid
            or digest(record.get("candidate")) != identity
            or record.get("status") != "pending_review"
            or candidate.get("publicationAllowed") is not False
            or candidate.get("reviewRequired") is not True):
        return None
    first = _origin(record.get("firstDiscoveryOrigin"), identity)
    latest = _origin(record.get("latestDiscoveryOrigin"), identity)
    first_seen, last_seen = stamp(record.get("firstSeenAt")), stamp(record.get("lastSeenAt"))
    if first is None or latest is None or first_seen is None or last_seen is None:
        return None
    if (first[0] != latest[0] or not first[1] <= first_seen <= last_seen
            or not first[1] <= latest[1] <= last_seen
            or last_seen.astimezone(ZoneInfo("Europe/Paris")).date() > today):
        return None
    event = approval.get("event")
    if (approval.get("reviewDecision") != "approved"
            or approval.get("reviewedAt") != today.isoformat()
            or not isinstance(event, dict) or not valid_id(event.get("id"), 240)
            or event.get("officialUrl") != candidate.get("sourceUrl")
            or event.get("date") != candidate.get("date")
            or event.get("status") != "confirmed"):
        return None
    identity_approval = approval_digest(approval)
    if identity_approval is None:
        return None
    return {"schema": SCHEMA, "sourceId": first[0], "candidateId": cid,
            "eventId": event["id"], "candidateIdentityDigest": identity,
            "approvalDigest": identity_approval,
            "firstObservedAt": first[1].isoformat(), "firstScanSlot": first[2],
            "lastObservedAt": latest[1].isoformat(), "lastScanSlot": latest[2],
            "reviewedAt": today.isoformat()}


def committed_match(receipt, committed_approvals):
    """Strict join to an externally supplied persisted approval list.

    Does not authenticate the input, attest deployment, or grant a source reward.
    """
    if (not isinstance(receipt, dict) or receipt.get("schema") != SCHEMA
            or not valid_id(receipt.get("eventId"), 240)
            or not isinstance(committed_approvals, dict)
            or committed_approvals.get("schema") != "grossesondes.concert.approvals.v1"):
        return False
    rows = committed_approvals.get("approvals")
    if not isinstance(rows, list):
        return False
    matches = [r for r in rows if isinstance(r, dict) and isinstance(r.get("event"), dict)
               and r["event"].get("id") == receipt["eventId"]]
    return (len(matches) == 1 and matches[0].get("reviewDecision") == "approved"
            and matches[0].get("reviewedAt") == receipt.get("reviewedAt")
            and isinstance(receipt.get("approvalDigest"), str)
            and approval_digest(matches[0]) == receipt["approvalDigest"])
