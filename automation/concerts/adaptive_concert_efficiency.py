"""Private shadow comparison of observed Git catalogue yield and collection cost.

No network, no selection changes, no editorial authority and no Pages assertion.
Unobserved results are unknown, not failures. Only positive bounded evidence
can change the diagnostic order; the control ranking remains unchanged.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

from . import adaptive_result_journal as journal
from . import adaptive_efficiency_history as history
from . import adaptive_pilot_readiness as pilot
from .adaptive_cost_checkpoint import CHECKPOINT, INTAKE, METRICS, private_path, read
from ..common import adaptive_source_shadow as shadow
from ..common.source_transport_observation import totals

REPORT = INTAKE / "adaptive-efficiency-shadow.json"
SCHEMA = "grossesondes.concert.adaptive-efficiency-shadow.v1"
AGE = 7
RECENT = 30
MIN_SUCCESS = 3
MIN_MATCHED = 2
BONUS_CEILING = Fraction(1, 10)
STATUS = {"fetched": "read", "source_error": "error", "robots_denied_or_unavailable": "held"}


def successful(row):
    root = row["transportObservation"]["kinds"]["root"]
    return (row["status"] == "fetched" and root["dispatches"] > 0
            and root["logicalCalls"] > root["failedCalls"])


def build(state, sources, metrics, as_of):
    """Use one validated journal snapshot and a matching current cost report."""
    clean = journal.merge(state, [], [], sources, as_of)
    attempts = {journal._key(row): row for row in clean["attempts"]}
    names = journal._sources(sources)
    pool, _, unmatched = shadow.concert_inputs(metrics, sources)
    latest = journal._metric_rows(metrics, names)
    journal.require(all(attempts.get(journal._key(r)) == r for r in latest),
                    "Current measured attempts not persisted")
    actual = sorted("concert:" + r["sourceId"] for r in latest
                    if not pool["concert:" + r["sourceId"]]["mandatory"])

    recent_start = as_of - timedelta(days=RECENT - 1)
    mature_end = as_of - timedelta(days=AGE)
    cohort = defaultdict(list)
    by_source = defaultdict(list)
    rows = []
    for key, row in attempts.items():
        sid = "concert:" + row["sourceId"]
        if sid not in pool:
            continue
        cost = totals(row["transportObservation"])
        rows.append(shadow.observation(sid, "venue_scan_mixed", row["observedAt"],
                                       STATUS[row["status"]], requests=cost["dispatches"],
                                       elapsed_ms=cost["elapsedMs"]))
        day = journal._paris_day(row["observedAt"])
        if day >= recent_start:
            by_source[sid].append(row)
        if recent_start <= day <= mature_end:
            cohort[sid].append(row)

    matches = defaultdict(list)
    for event in clean["events"]:
        row = journal._matched(event, attempts)
        if row is not None and recent_start <= journal._paris_day(row["observedAt"]) <= mature_end:
            matches["concert:" + row["sourceId"]].append(event)

    stats, bonus = {}, {}
    for sid in sorted(pool):
        mature = cohort[sid]
        costs = [totals(r["transportObservation"]) for r in mature]
        dispatches = sum(c["dispatches"] for c in costs)
        elapsed = sum(c["elapsedMs"] for c in costs)
        events = matches[sid]
        matched = len({(e["sourceId"], e["firstObservedAt"]) for e in events})
        read_ok = sum(successful(r) for r in mature)
        # A lower bound of observed yield, NOT a finalized conversion rate.
        # All measured mature transport costs count, even failed dispatches,
        # but unknown outcomes never generate a negative ranking adjustment.
        floor = Fraction(len(events), dispatches) if events and dispatches else None
        eligible = read_ok >= MIN_SUCCESS and matched >= MIN_MATCHED and dispatches > 0
        uplift = min(BONUS_CEILING, Fraction(len(events), 10 + dispatches)) if eligible else Fraction(0)
        if uplift:
            bonus[sid] = uplift
        stats[sid] = {
            "measuredRecentAttempts": len(by_source[sid]),
            "matureMeasuredAttempts": len(mature),
            "matureSuccessfulAttempts": read_ok,
            "matureDispatches": dispatches if mature else None,
            "matureElapsedMs": elapsed if mature else None,
            "matureAttributedGitDeltas": len(events),
            "matureAttributedAttempts": matched,
            "matureAttemptsWithoutAttributedDelta": len(mature) - matched,
            "matureDeploymentObservations": sum(e["alsoObservedInSuppliedDeployment"] for e in events),
            "observedGitYieldFloorPerDispatch": str(floor) if floor is not None else None,
            "positiveShadowBonus": str(uplift),
            "utilityState": "positive_evidence" if eligible else "insufficient_or_unknown",
        }

    # Reuse the common bounded selection and oldest-first exploration.
    # This is the number of measured optional attempts in this run, not a
    # claim about the full scheduler budget or all actual collection paths.
    limit = len(actual)
    ledger = {"rows": rows}
    control = shadow.ranking(ledger, pool, limit, as_of)
    proposed = shadow.ranking(ledger, pool, limit, as_of, evidence_bonus=bonus)
    return {
        "schema": SCHEMA, "asOf": as_of.isoformat(), "mode": "shadow",
        "publicationAllowed": False, "selectionApplied": False, "sourceRewards": None,
        "comparisonScope": "measured_registered_venue_attempts_only",
        "cohortStart": recent_start.isoformat(), "cohortEnd": mature_end.isoformat(),
        "minimumSuccessfulAttempts": MIN_SUCCESS, "minimumAttributedAttempts": MIN_MATCHED,
        "actualObservedOptional": actual, "optionalComparisonLimit": limit,
        "controlOptional": control["optionalProposed"],
        "proposedOptional": proposed["optionalProposed"],
        "mandatoryUnchanged": proposed["mandatoryUnchanged"],
        "explorationSlots": proposed["explorationSlots"],
        "actualCoverageGroups": dict(sorted(Counter(pool[s]["group"] for s in actual).items())),
        "actualVsProposedOverlap": len(set(actual) & set(proposed["optionalProposed"])),
        "controlVsProposedOverlap": len(set(control["optionalProposed"]) & set(proposed["optionalProposed"])),
        "controlCoverageGroups": control["coverageGroups"],
        "proposedCoverageGroups": proposed["coverageGroups"],
        "positiveEvidenceSources": len(bonus), "unmatchedCurrentRows": unmatched,
        "sources": stats,
        "comparison": "offline priority comparison; no causal gain or deployment assertion",
    }


def run(root, sources, now, trigger="unknown"):
    state_path = private_path(root, CHECKPOINT)
    if not state_path.exists():
        return False
    metrics = read(private_path(root, METRICS))
    as_of = now.astimezone(ZoneInfo("Europe/Paris")).date()
    result = build(read(state_path), sources, metrics, as_of)
    result["historySummary"] = history.record(root, result, metrics, sources, as_of, trigger)
    result["pilotReadiness"] = pilot.assess(read(private_path(root, history.HISTORY)),
                                               result, sources, metrics["venueObservationAt"], as_of)
    shadow.atomic_json(private_path(root, REPORT), result)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-checkout", type=Path, required=True)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--trigger", choices=sorted(history.TRIGGERS), default="unknown")
    args = parser.parse_args()
    try:
        changed = run(args.private_checkout, read(args.sources), datetime.now(timezone.utc), args.trigger)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        print("Adaptive efficiency comparison held; previous report preserved.")
        return 1
    print("Private adaptive efficiency comparison recorded." if changed else "No cost journal yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
