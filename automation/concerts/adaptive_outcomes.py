"""Offline diagnostic: reconcile private rechecks with observed catalogue deltas.

Not a publisher, a source reward, or proof of causal attribution. The caller
must supply chronologically captured, trusted snapshots; no network or writes.
Only aggregate counters leave this function/CLI.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

FIELDS = ("id", "date", "officialUrl", "title", "venueId", "artistIds",
          "genres", "status", "sourceType")
MARKER = "Ajout après revue des preuves officielles"


def _day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _seen(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(ZoneInfo("Europe/Paris")).date() if stamp.tzinfo else None
    except (ValueError, AttributeError, TypeError):
        return None


def _rows(document, key):
    rows = document.get(key) if isinstance(document, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("Invalid input rows: " + key)
    return rows


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _pair(event):
    return event.get("officialUrl"), event.get("date")


def _event_valid(event):
    if not isinstance(event, dict):
        return False
    return (all(_text(event.get(k)) for k in FIELDS if k not in ("artistIds", "genres"))
            and _day(event["date"]) is not None
            and event["officialUrl"].startswith("https://")
            and all(isinstance(event.get(k), list) and (k == "genres" or event[k])
                    and all(_text(v) for v in event[k])
                    and len(event[k]) == len(set(event[k]))
                    for k in ("artistIds", "genres")))


def _same(left, right):
    return (_event_valid(left) and _event_valid(right)
            and all(left[k] == right[k] for k in FIELDS))


def _catalogue(document):
    if not isinstance(document, dict) or type(document.get("schemaVersion")) is not int or document["schemaVersion"] != 1:
        raise ValueError("Invalid public catalogue schema")
    day = _day(document.get("updatedAt"))
    if day is None:
        raise ValueError("Missing catalogue date")
    by_id, by_pair = defaultdict(list), defaultdict(list)
    for event in _rows(document, "events"):
        if not _text(event.get("id")):
            raise ValueError("Missing public event ID")
        by_id[event["id"]].append(event)
        pair = _pair(event)
        if all(_text(v) for v in pair):
            by_pair[pair].append(event)
    return day, by_id, by_pair


def _same_slot(left, right):
    # Conservative duplicate signal, not authoritative identity or a merge.
    ids = left.get("artistIds")
    return (left.get("date") == right["date"] and left.get("venueId") == right["venueId"]
            and isinstance(ids, list) and any(isinstance(v, str) and v in right["artistIds"] for v in ids))


def reconcile(registry, review, approvals, baseline, current, deployed=None, *, _observed=None):
    if not isinstance(registry, dict) or registry.get("schema") != "grossesondes.concert.intake.v1" or not isinstance(registry.get("items"), dict):
        raise ValueError("Invalid private intake schema")
    if not isinstance(approvals, dict) or approvals.get("schema") != "grossesondes.concert.approvals.v1":
        raise ValueError("Invalid approval schema")
    before_day, before_id, before_pair = _catalogue(baseline)
    after_day, after_id, after_pair = _catalogue(current)
    if before_day > after_day:
        raise ValueError("Reversed catalogue dates")
    deployment = _catalogue(deployed) if deployed is not None else None
    if deployment is not None and deployment[0] > after_day:
        raise ValueError("Deployment newer than comparison catalogue")
    proposed = review.get("newApprovals") if isinstance(review, dict) else None
    if not isinstance(proposed, list) or not all(_text(v) for v in proposed):
        raise ValueError("Invalid review proposals")
    proposal_counts = Counter(proposed)
    bindings = defaultdict(list)
    candidate_counts = Counter()
    held = 0
    for row in _rows(review, "results"):
        if row.get("status") == "held":
            held += 1
        elif row.get("status") == "approved":
            if not _text(row.get("id")) or not _text(row.get("candidateId")):
                raise ValueError("Invalid approved review binding")
            bindings[row["id"]].append(row["candidateId"])
            candidate_counts[row["candidateId"]] += 1
        else:
            raise ValueError("Unknown review outcome")
    ledger = defaultdict(list)
    for row in _rows(approvals, "approvals"):
        e = row.get("event")
        if isinstance(e, dict) and _text(e.get("id")):
            ledger[e["id"]].append(row)

    outcomes = Counter()
    for eid in set(proposal_counts) | set(bindings):
        cids = bindings[eid]
        if proposal_counts[eid] != 1 or len(cids) != 1 or candidate_counts[cids[0]] != 1:
            outcomes["ambiguous_review"] += 1
            continue
        record = registry["items"].get(cids[0])
        candidate = record.get("candidate") if isinstance(record, dict) else None
        first = _seen(record.get("firstSeenAt")) if isinstance(record, dict) else None
        if (not isinstance(candidate, dict) or record.get("candidateId") != cids[0]
                or candidate.get("candidateId") != cids[0]
                or record.get("status") not in ("pending_review", "approved")
                or candidate.get("publicationAllowed") is not False
                or candidate.get("reviewRequired") is not True or first is None):
            outcomes["unresolved_candidate"] += 1
            continue
        if not ledger[eid]:
            outcomes["proposal_not_in_ledger"] += 1
            continue
        if len(ledger[eid]) != 1:
            outcomes["ambiguous_ledger"] += 1
            continue
        approval = ledger[eid][0]
        event = approval.get("event")
        reviewed = _day(approval.get("reviewedAt"))
        evidence = approval.get("officialEvidence")
        if (approval.get("reviewDecision") != "approved" or not _text(approval.get("reviewedBy"))
                or not _event_valid(event) or event["status"] != "confirmed"
                or reviewed is None or not first <= reviewed <= after_day
                or (candidate.get("sourceUrl"), candidate.get("date")) != _pair(event)
                or not isinstance(evidence, list)
                or not any(isinstance(e, dict) and e.get("url") == event["officialUrl"]
                           for e in evidence)):
            outcomes["unresolved_approval"] += 1
            continue
        if (before_id[eid] or before_pair[_pair(event)] or
                any(_same_slot(e, event) for rows in before_id.values() for e in rows)):
            outcomes["present_or_colliding_before"] += 1
            continue
        if not after_id[eid]:
            outcomes["approved_not_observed"] += 1
            continue
        if (len(after_id[eid]) != 1 or len(after_pair[_pair(event)]) != 1
                or any(other.get("id") != eid and _same_slot(other, event)
                       for rows in after_id.values() for other in rows)):
            outcomes["ambiguous_public_match"] += 1
            continue
        observed = after_id[eid][0]
        history = observed.get("history")
        entry = history[0] if isinstance(history, list) and history else None
        added = _day(entry.get("date")) if isinstance(entry, dict) else None
        if (not _same(event, observed) or not isinstance(entry, dict)
                or entry.get("change") != MARKER or added is None
                or not max(first, reviewed, before_day) <= added <= after_day):
            outcomes["unresolved_public_match"] += 1
            continue
        outcomes["observed_catalogue_delta"] += 1
        deployed_match = False
        if deployment is not None:
            deployed_day, deployed_id, deployed_pair = deployment
            rows = deployed_id[eid]
            if (deployed_day >= added and len(rows) == 1
                    and len(deployed_pair[_pair(event)]) == 1
                    and _same(observed, rows[0]) and rows[0].get("history") == history):
                outcomes["also_observed_in_supplied_deployment"] += 1
                deployed_match = True
        if _observed is not None:
            # Internal, offline-only evidence hook; the CLI remains aggregate.
            _observed(eid, cids[0], approval, deployed_match)

    return {"schema": "grossesondes.concert.adaptive-outcomes.v1",
            "publicationAllowed": False, "sourceAttributionAvailable": False,
            "sourceRewards": None, "deploymentCompared": deployment is not None,
            "heldReviewRows": held, "distinctProposedOrBoundEvents": len(set(proposal_counts) | set(bindings)),
            "outcomes": dict(sorted(outcomes.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("registry", "review", "approvals", "baseline", "current"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--deployed", type=Path)
    args = parser.parse_args()
    def load(path):
        return json.loads(path.read_text(encoding="utf-8")) if path else None
    print(json.dumps(reconcile(*(load(getattr(args, name)) for name in
          ("registry", "review", "approvals", "baseline", "current", "deployed"))),
          ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
