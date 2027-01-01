"""Private current receipt-to-measured-attempt matches, not a causal score."""
from collections import Counter, defaultdict
from datetime import timedelta

import adaptive_regional_proof_attempts as proof_attempts
import adaptive_regional_discovery_links as discovery

SCHEMA = "grossesondes.festival.adaptive-regional-publication-attempts.v1"


def empty(status):
    return {"schema": SCHEMA, "status": status, "mode": "shadow", "sourceRewards": None,
            "selectionApplied": False, "publicationAllowed": False, "causalityProven": False,
            "matchedReceipts": [], "matchedAttempts": [], "observedTransportBySourceMethod": [],
            "unmatchedAttemptOutcome": None, "verifiedYieldPerRequest": None}


def build(private, checkpoint, current_matches, pool, today):
    """Reuse the already verified current receipt set and recheck private origin.

    Only measured discovery transport is captured, not downstream qualification
    or publishing costs. Missing matches must not be interpreted as zero yield.
    """
    if checkpoint is None or private.get("attemptLinks") is None:
        return empty("missing_private_linkage")
    now = proof_attempts.day(today)
    active = {discovery.digest([r["source"], r["pageDigest"], r["editionDigest"]]): r
              for r in private["rows"] if now - proof_attempts.day(r["latestProofDay"]) < timedelta(days=90)}
    verified = proof_attempts.bind(private["attemptLinks"], active, {}, set(), checkpoint, pool, today)
    if not verified["checkedAgainstDiscoveryLedger"]:
        return empty("missing_discovery_ledger")
    eligible = set(verified["eligibleLineageKeys"])
    origins = {r["lineageKey"]: r for r in verified["rows"] if r["lineageKey"] in eligible}
    attempts = {discovery.attempt_key(r): r for r in checkpoint["ledger"]["rows"]
                if r["source"] in pool and now - proof_attempts.day(r["when"][:10]) < timedelta(days=90)}
    matched, grouped = [], defaultdict(list)
    unmatched = Counter()
    seen_receipts = set()
    for receipt, proof, public_row in current_matches:
        rid = receipt["receiptId"]
        if rid in seen_receipts:
            raise ValueError("Duplicate current publication receipt")
        seen_receipts.add(rid)
        key = discovery.digest([proof["source"], proof["pageDigest"], proof["editionDigest"]])
        origin = origins.get(key)
        if origin is None:
            unmatched["no_exclusive_current_attempt"] += 1
            continue
        if (origin["detailDigest"] != discovery.digest(public_row["source"])
                or public_row["source"] != public_row["officialSite"]
                or origin["pageDigest"] != receipt["pageDigest"]
                or origin["editionDigest"] != receipt["editionDigest"]
                or not proof_attempts.day(origin["firstSeen"]) < proof_attempts.day(origin["firstProofDay"])
                <= proof_attempts.day(receipt["publishedAt"])):
            unmatched["receipt_origin_mismatch"] += 1
            continue
        attempt_id = discovery.attempt_key(origin)
        attempt = attempts.get(attempt_id)
        if attempt is None:
            unmatched["transport_outside_current_window"] += 1
            continue
        record = {"receiptId": rid, "slug": receipt["slug"], "source": origin["source"],
                  "method": origin["method"], "when": origin["when"], "lineageKey": key,
                  "publishedAt": receipt["publishedAt"], "firstProofDay": origin["firstProofDay"]}
        matched.append(record)
        grouped[attempt_id].append(rid)

    matched_attempts = []
    by_method = defaultdict(list)
    for attempt_id, attempt in attempts.items():
        source, method, when = attempt_id
        by_method[(source, ":".join(method.split(":")[:2]))].append((attempt_id, attempt))
        if attempt_id in grouped:
            matched_attempts.append({"source": source, "method": method, "when": when,
                                     "discoveryRequests": attempt["requests"],
                                     "discoveryElapsedMs": attempt["elapsed_ms"],
                                     "receiptIds": sorted(grouped[attempt_id])})
    observations = []
    for (source, method), rows in sorted(by_method.items()):
        costs = [r for _,r in rows]
        linked = [k for k,_ in rows if k in grouped]
        observations.append({"source": source, "method": method, "observedAttempts": len(rows),
                             "measuredRequestSamples": sum(r["requests"] is not None for r in costs),
                             "observedDiscoveryRequests": sum(r["requests"] for r in costs)
                             if all(r["requests"] is not None for r in costs) else None,
                             "attemptsWithCurrentReceiptMatch": len(linked),
                             "currentReceiptMatches": sum(len(grouped[k]) for k in linked),
                             "remainingAttemptOutcomes": None, "verifiedYieldPerRequest": None})
    return {**empty("observed"), "matchedReceipts": sorted(matched,key=lambda r:r["receiptId"]),
            "matchedAttempts": sorted(matched_attempts,key=lambda r:(r["source"],r["method"],r["when"])),
            "observedTransportBySourceMethod": observations,
            "unmatchedCurrentReceipts": dict(sorted(unmatched.items())),
            "costScope": "recorded discovery transport only; downstream cost and causal gain unknown"}
