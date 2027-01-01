"""Private offline source-result evidence; no scoring, scheduler or writes.

Caller must provide trusted, chronologically captured registry, ledger and
catalogue snapshots. A matching deployment snapshot is not a network receipt.
Never log evidence rows or add overlapping result reports together.
"""
from collections import Counter, defaultdict
from datetime import date

if __package__:
    from .adaptive_candidate_origins import digest, valid_id, stamp, SCHEMA as ORIGIN_SCHEMA
    from .adaptive_review_receipt import proposal_receipt, committed_match
    from .adaptive_outcomes import reconcile
else:
    from adaptive_candidate_origins import digest, valid_id, stamp, SCHEMA as ORIGIN_SCHEMA
    from adaptive_review_receipt import proposal_receipt, committed_match
    from adaptive_outcomes import reconcile

SCHEMA = "grossesondes.concert.source-results.v1"


def _registry_items(registry):
    if (not isinstance(registry, dict) or registry.get("schema") != "grossesondes.concert.intake.v1"
            or not isinstance(registry.get("items"), dict)):
        raise ValueError("Invalid private intake snapshot")
    return registry["items"]


def _unique_sources(sources):
    if (not isinstance(sources, dict) or sources.get("schema") != "grossesondes.concert.sourcelist.v1"
            or not isinstance(sources.get("venues"), list)):
        raise ValueError("Invalid source registry")
    counts = Counter(r["id"] for r in sources["venues"]
                     if isinstance(r, dict) and valid_id(r.get("id")))
    return {sid for sid, count in counts.items() if count == 1}


def build(review_registry, current_registry, review, approvals, baseline, current,
          sources, deployed=None):
    """Emit one private evidence row per proven catalogue delta with source join.

    review_registry is the snapshot used by official_recheck. current_registry
    must be sufficiently recent to reveal changed/rejected candidates.
    No source credit is emitted for a mere approval, an ambiguous receipt,
    a pre-existing event or an absent catalogue change.
    """
    historical = _registry_items(review_registry)
    latest = _registry_items(current_registry)
    known = _unique_sources(sources)
    receipts = defaultdict(list)
    if not isinstance(review, dict) or not isinstance(review.get("results"), list):
        raise ValueError("Invalid review report")
    for row in review["results"]:
        if isinstance(row, dict) and row.get("status") == "approved" and valid_id(row.get("id"), 240):
            receipts[(row["id"], row.get("candidateId") if valid_id(row.get("candidateId"), 240) else None)].append(
                row.get("sourceProposalReceipt"))

    rows = []
    skipped = Counter()

    def observed(eid, cid, approval, deployment_match):
        candidates = receipts[(eid, cid)]
        if len(candidates) != 1 or not isinstance(candidates[0], dict):
            skipped["no_unique_proposal_receipt"] += 1
            return
        provided = candidates[0]
        record = historical.get(cid)
        candidate = record.get("candidate") if isinstance(record, dict) else None
        current_record = latest.get(cid)
        current_candidate = current_record.get("candidate") if isinstance(current_record, dict) else None
        try:
            reviewed = date.fromisoformat(approval["reviewedAt"])
            expected = proposal_receipt(record, candidate, approval, reviewed)
        except (KeyError, TypeError, ValueError, OverflowError):
            expected = None
        if expected is None or provided != expected:
            skipped["receipt_not_reproducible"] += 1
            return
        if (not isinstance(current_record, dict)
                or current_record.get("status") not in ("pending_review", "approved")
                or digest(current_candidate) != provided["candidateIdentityDigest"]):
            skipped["candidate_changed_or_revoked"] += 1
            return
        latest_origin = current_record.get("latestDiscoveryOrigin")
        latest_observed = stamp(latest_origin.get("observedAt")) if isinstance(latest_origin, dict) else None
        reviewed_observed = stamp(provided["lastObservedAt"])
        if (current_record.get("firstDiscoveryOrigin") != record.get("firstDiscoveryOrigin")
                or not isinstance(latest_origin, dict) or latest_origin.get("schema") != ORIGIN_SCHEMA
                or latest_origin.get("sourceId") != provided["sourceId"]
                or latest_origin.get("identityDigest") != provided["candidateIdentityDigest"]
                or latest_observed is None or reviewed_observed is None or latest_observed < reviewed_observed):
            skipped["current_origin_no_longer_consistent"] += 1
            return
        if provided["sourceId"] not in known:
            skipped["source_not_unique_in_registry"] += 1
            return
        if not committed_match(provided, approvals):
            skipped["no_exact_committed_approval"] += 1
            return
        rows.append({"eventId": eid, "candidateId": cid, "sourceId": provided["sourceId"],
                     "candidateIdentityDigest": provided["candidateIdentityDigest"],
                     "approvalDigest": provided["approvalDigest"],
                     "firstObservedAt": provided["firstObservedAt"],
                     "firstScanSlot": provided["firstScanSlot"],
                     "reviewedAt": provided["reviewedAt"],
                     "catalogueObserved": True,
                     "alsoObservedInSuppliedDeployment": deployment_match})

    aggregate = reconcile(current_registry, review, approvals, baseline, current,
                          deployed, _observed=observed)
    source_counts = defaultdict(Counter)
    for row in rows:
        counts = source_counts[row["sourceId"]]
        counts["catalogueDeltaObserved"] += 1
        counts["alsoObservedInSuppliedDeployment"] += int(row["alsoObservedInSuppliedDeployment"])
    return {"schema": SCHEMA, "publicationAllowed": False, "sourceRewards": None,
            "deploymentCompared": deployed is not None,
            "sourceAttributedDeltas": len(rows),
            "unattributedDeltas": sum(skipped.values()),
            "unattributedReasons": dict(sorted(skipped.items())),
            "sources": {sid: dict(counts) for sid, counts in sorted(source_counts.items())},
            "evidence": sorted(rows, key=lambda row: row["eventId"]),
            "outcomes": aggregate["outcomes"]}
