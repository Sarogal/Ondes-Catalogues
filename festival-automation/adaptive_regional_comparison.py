"""Offline, pre-observation comparison of measured regional root selection.

The observed sample size is matched retrospectively; it is not the scheduler's
budget. No unvisited source has a counterfactual outcome. Publication and useful
yield are deliberately unknown until attempt-level attribution is available.
"""
from collections import Counter
from datetime import date, timedelta
import hashlib
import json

from automation.common import adaptive_source_shadow as shadow

SCHEMA = "grossesondes.festival.adaptive-regional-comparison.v1"
ROOT = "regional_index_root"
MAX_CYCLES = 512


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def identity(row):
    return (row["source"], row["method"], row["when"])


def costs(rows):
    return {
        "attempts": len(rows),
        "read": sum(r["status"] == "read" for r in rows),
        "errors": sum(r["status"] == "error" for r in rows),
        "held": sum(r["status"] == "held" for r in rows),
        **{k: sum(r[k] for r in rows) if rows and all(r[k] is not None for r in rows) else None
           for k in ("requests", "elapsed_ms")},
    }


def compare(previous, incoming, unknown, pool, now):
    """Retain bounded, idempotent audit records; select nothing in production."""
    as_of = now.date()
    previous = previous or {}
    old = previous.get("comparisonHistory", {"schema": SCHEMA, "cycles": []})
    shadow.require(old.get("schema") == SCHEMA and isinstance(old.get("cycles"), list)
                   and len(old["cycles"]) <= MAX_CYCLES, "Invalid comparison history")
    cycles = {}
    for row in old["cycles"]:
        cycle_id = row["cycleId"]
        observed_day = date.fromisoformat(row["day"])
        shadow.require(isinstance(cycle_id, str) and len(cycle_id) == 64
                       and cycle_id not in cycles and observed_day <= as_of,
                       "Invalid retained comparison")
        if as_of - observed_day < timedelta(days=90):
            cycles[cycle_id] = row
    roots = [r for r in incoming if r["method"].startswith(ROOT + ":")]
    if not roots:
        return {"schema": SCHEMA, "cycles": list(cycles.values())}
    registry = digest(pool)
    cycle_id = digest(sorted(identity(r) for r in incoming))
    if cycle_id in cycles:
        # Keep the original pre-observation reference on retries, even when
        # later input state or the registry has changed.
        return {"schema": SCHEMA, "cycles": list(cycles.values())}
    prior_rows = previous.get("ledger", {}).get("rows", [])
    old_ids = {identity(r) for r in prior_rows}
    observed = sorted({r["source"] for r in roots})
    overlap = any(identity(r) in old_ids for r in incoming)
    earliest = min(r["when"] for r in incoming)
    pool_unchanged = previous.get("comparisonRegistryDigest") == registry
    reason = (
        "partial_or_unmeasured" if unknown else
        "duplicate_root" if len(observed) != len(roots) else
        "replayed_or_overlapping_attempts" if overlap else
        "no_prior_registry_baseline" if not pool_unchanged else
        "no_prior_observation" if not prior_rows else
        "nonchronological" if any(r["when"] >= earliest for r in prior_rows) else
        None
    )
    proposed = None
    measured_overlap = None
    groups = lambda ids: dict(sorted(Counter(pool[s]["group"] for s in ids).items()))
    if reason is None:
        # Only the preceding ledger, never current results, may influence this.
        before = [{**r, "method": ROOT} for r in prior_rows if r["method"].startswith(ROOT + ":")]
        recommendation = shadow.ranking({"rows": before}, pool, len(observed), as_of)
        proposed = recommendation["optionalProposed"]
        measured_overlap = costs([r for r in roots if r["source"] in proposed])
    record = {
        "cycleId": cycle_id, "day": as_of.isoformat(), "registryDigest": registry,
        "mode": "shadow", "selectionApplied": False, "sourceRewards": None,
        "reference": "prior_ledger_matched_measured_root_count",
        "heldReason": reason, "observedMeasuredRoots": observed,
        "observedCoverage": groups(observed), "observedRootTransport": costs(roots),
        "proposedRoots": proposed, "proposedCoverage": groups(proposed) if proposed is not None else None,
        "overlapRootTransport": measured_overlap,
        "unvisitedProposalOutcome": None, "verifiedYieldPerRequest": None,
        "confirmedPublicationsAttributed": None, "causalGain": None,
    }
    cycles[cycle_id] = record
    ordered = sorted(cycles.values(), key=lambda r: (r["day"], r["cycleId"]))
    return {"schema": SCHEMA, "cycles": ordered[-MAX_CYCLES:]}
