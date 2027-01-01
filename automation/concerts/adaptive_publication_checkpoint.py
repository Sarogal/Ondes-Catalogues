"""Private, bounded delayed reconciliation of official review proposals.

Only trusted checked-out main snapshots and the exact review input are used.
A catalogue delta is not a Pages deployment receipt, reward or permission.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from . import adaptive_outcomes as outcomes, adaptive_result_journal as journal
from .adaptive_cost_checkpoint import CHECKPOINT, INTAKE, private_path, read
from .adaptive_candidate_origins import FIELDS, stamp
from .adaptive_review_receipt import proposal_receipt, committed_match
from .adaptive_source_results import build
from ..common.adaptive_source_shadow import atomic_json

QUEUE = INTAKE / "adaptive-pending-publications.json"
SCHEMA = "grossesondes.concert.adaptive-pending-publications.v1"
LIMIT = 5000
LEDGER = Path("automation/concerts/approved.json")
REGISTRY = INTAKE / "registry.json"


def fingerprint(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def absent(catalogue, event):
    day, ids, pairs = outcomes._catalogue(catalogue)
    return (not ids[event["id"]] and not pairs[outcomes._pair(event)]
            and not any(outcomes._same_slot(other, event)
                        for rows in ids.values() for other in rows))


def proposal_rows(registry, review, preview, committed, review_baseline, public, revision, now):
    """Retain only a reproducible proposal absent from BOTH baseline catalogues."""
    before_day = outcomes._catalogue(public)[0]
    review_day = outcomes._catalogue(review_baseline)[0]
    journal.require(isinstance(registry.get("items"), dict)
                    and registry.get("schema") == "grossesondes.concert.intake.v1"
                    and preview.get("schema") == committed.get("schema") == "grossesondes.concert.approvals.v1",
                    "Invalid private proposal inputs")
    previous = outcomes._rows(committed, "approvals")
    approvals = outcomes._rows(preview, "approvals")
    proposed = Counter(review["newApprovals"])
    results = outcomes._rows(review, "results")
    eids = Counter(r.get("id") for r in results if r.get("status") == "approved")
    cids = Counter(r.get("candidateId") for r in results if r.get("status") == "approved")
    today = now.astimezone(ZoneInfo("Europe/Paris")).date()
    journal.require(before_day <= today and review_day <= today, "Future baseline")
    result = []
    for row in results:
        eid, cid = row.get("id"), row.get("candidateId")
        receipt = row.get("sourceProposalReceipt")
        if (row.get("status") != "approved" or not isinstance(receipt, dict)
                or eids[eid] != 1 or cids[cid] != 1 or proposed[eid] != 1):
            continue
        def matches(a):
            return isinstance(a.get("event"), dict) and a["event"].get("id") == eid
        found = [a for a in approvals if matches(a)]
        if len(found) != 1 or any(matches(a) for a in previous):
            continue
        record = registry["items"].get(cid)
        candidate = record.get("candidate") if isinstance(record, dict) else None
        approval = found[0]
        if (proposal_receipt(record, candidate, approval, today) != receipt
                or not outcomes._event_valid(approval.get("event"))
                or not absent(public, approval["event"])
                or not absent(review_baseline, approval["event"])):
            continue
        # The complete catalogues are checked above. Keep only the negative
        # witness, their fingerprints and the exact relevant review record.
        minimal = {k: record[k] for k in ("candidateId", "status", "firstSeenAt", "lastSeenAt",
                                          "firstDiscoveryOrigin", "latestDiscoveryOrigin")}
        minimal["candidate"] = {k: candidate.get(k) for k in (*FIELDS, "publicationAllowed", "reviewRequired")}
        result.append({"receipt": receipt, "record": minimal, "capturedAt": now.isoformat(),
                       "publicRevision": revision, "publicDigest": fingerprint(public),
                       "reviewBaselineDigest": fingerprint(review_baseline),
                       "baseline": {"schemaVersion": 1, "updatedAt": max(before_day, review_day).isoformat(),
                                    "events": []}})
    return result


def reconcile_pending(previous, registry, committed, public, sources, revision, now):
    """Return remaining queue and exact result reports; no credit for preview."""
    today = now.astimezone(ZoneInfo("Europe/Paris")).date()
    journal.require(isinstance(previous, dict) and previous.get("schema") == SCHEMA
                    and isinstance(previous.get("pending"), list)
                    and len(previous["pending"]) <= LIMIT, "Invalid pending queue")
    retained, reports, seen = {}, [], set()
    for item in previous["pending"]:
        receipt = item["receipt"]
        key = receipt["approvalDigest"]
        recorded = stamp(item["capturedAt"])
        journal.require(isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key)
                        and key not in seen and recorded is not None and recorded <= now
                        and isinstance(item["publicRevision"], str)
                        and re.fullmatch(r"[a-f0-9]{40}", item["publicRevision"])
                        and all(re.fullmatch(r"[a-f0-9]{64}", item[k])
                                for k in ("publicDigest", "reviewBaselineDigest"))
                        and item["baseline"]["events"] == [], "Invalid pending evidence")
        seen.add(key)
        if recorded.astimezone(ZoneInfo("Europe/Paris")).date() < today - timedelta(days=89):
            continue
        if (item["publicRevision"] != revision
                and outcomes._catalogue(public)[0] >= outcomes._catalogue(item["baseline"])[0]
                and committed_match(receipt, committed)):
            cid, eid = receipt["candidateId"], receipt["eventId"]
            review = {"newApprovals": [eid], "results": [{"id": eid, "candidateId": cid,
                       "status": "approved", "sourceProposalReceipt": receipt}]}
            report = build({"schema": "grossesondes.concert.intake.v1", "items": {cid: item["record"]}},
                           registry, review, committed, item["baseline"], public, sources)
            if report["evidence"]:
                reports.append(report)
                continue
        retained[key] = item
    return retained, reports


def capture(root, review, preview, review_baseline, public, sources, revision, now):
    journal.require(re.fullmatch(r"[a-f0-9]{40}", revision) is not None, "Invalid revision")
    queue = private_path(root, QUEUE)
    target = private_path(root, CHECKPOINT)
    private_path(root, Path(str(CHECKPOINT) + ".lock"))
    registry = read(private_path(root, REGISTRY))
    committed = read(private_path(root, LEDGER))
    previous = read(queue) if queue.exists() else {"schema": SCHEMA, "pending": []}
    remaining, reports = reconcile_pending(previous, registry, committed, public, sources, revision, now)
    for item in proposal_rows(registry, review, preview, committed, review_baseline, public, revision, now):
        # A replay of this proposal cannot replace its original baseline.
        remaining.setdefault(item["receipt"]["approvalDigest"], item)
    journal.require(len(remaining) <= LIMIT, "Pending queue capacity exceeded")
    if reports:
        # Journal must succeed before removing any pending receipt. On retry
        # the journal's idempotent merge prevents duplicate credit.
        journal.update_private(target, [], reports, sources, now.astimezone(ZoneInfo("Europe/Paris")).date())
    if remaining or queue.exists():
        atomic_json(queue, {"schema": SCHEMA, "pending": [remaining[k] for k in sorted(remaining)]})
    return len(reports)


def main():
    parser = argparse.ArgumentParser()
    for flag in ("private-checkout", "review", "preview", "review-baseline", "public", "sources"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument("--public-revision", required=True)
    args = parser.parse_args()
    try:
        capture(args.private_checkout, read(args.review), read(args.preview), read(args.review_baseline),
                read(args.public), read(args.sources), args.public_revision, datetime.now(timezone.utc))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        print("Adaptive publication checkpoint held; no editorial change.")
        return 1
    print("Adaptive publication checkpoint processed; no editorial change.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
