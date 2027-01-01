"""Offline-only readiness diagnostics and bounded replay for a future P2 pilot.

This module never supplies a live selection, changes a scheduler or approves
activation. Natural baseline coverage must be demonstrated first. A replay
cannot establish causal yield or actual freshness/cooldown of unmeasured sources.
"""
from datetime import timedelta
from fractions import Fraction

from . import adaptive_efficiency_history as history, adaptive_result_journal as journal
from .adaptive_candidate_origins import stamp

MIN_DAYS = 14
MIN_CYCLES = 30
MAX_P2 = 7  # existing discover.scan_venues default; replay fails closed on disagreement
MIN_SLOT_CYCLES = 5
RECENT_DAYS = 30
RECENT_DISPLACED = timedelta(hours=48)
MIN_INCOMING_GAP = timedelta(hours=24)
MAX_INCOMING_GAP = timedelta(days=7)


def rotation(sources, day, slot):
    """Expected existing cohort for comparison, never consumed by discovery."""
    journal.require(journal._slot(slot), "Invalid rotation slot")
    optional = ["concert:" + row["id"] for row in sources["venues"] if row["priority"] == "P2"]
    if not optional:
        return []
    start = ((day.toordinal() + slot) * MAX_P2) % len(optional)
    return [optional[(start + i) % len(optional)] for i in range(min(MAX_P2, len(optional)))]


def bounded_replay(baseline, proposed, sources, stats, previous_seen, observed, *, all_seen=None):
    """At most one same-department swap, keeping initial exploration positions.

    The outgoing source must have another measured natural observation within
    48 hours. The incoming source must also have recent evidence and no
    measured natural observation in the previous 24 hours. Neither condition
    is a network permission or proof of a complete scan history.
    """
    source_map = {"concert:" + r["id"]: r for r in sources["venues"]}
    all_seen = previous_seen if all_seen is None else all_seen
    journal.require(len(baseline) == len(set(baseline)) == len(proposed) == len(set(proposed))
                    and all(s in source_map and source_map[s]["priority"] == "P2"
                            for s in baseline + proposed), "Invalid replay IDs")
    protected = (len(baseline) + 1) // 2
    for incoming in proposed:
        if incoming in baseline:
            continue
        row = stats.get(incoming, {})
        score = Fraction(row.get("positiveShadowBonus", "0"))
        if (row.get("utilityState") != "positive_evidence" or not 0 < score <= Fraction(1, 10)
                or row.get("matureSuccessfulAttempts", 0) < 3 or row.get("matureAttributedAttempts", 0) < 2):
            continue
        seen = previous_seen.get(incoming)
        last_measured = all_seen.get(incoming)
        if (seen is None or last_measured is None or not MIN_INCOMING_GAP <= observed - seen <= MAX_INCOMING_GAP
                or observed - last_measured < MIN_INCOMING_GAP):
            continue
        group = source_map[incoming].get("department")
        if not isinstance(group, str) or not group or group == "unknown":
            continue
        for index in range(len(baseline) - 1, protected - 1, -1):
            outgoing = baseline[index]
            # Do not displace a source already favoured by the shadow proposal,
            # or one without a recent alternative natural observation.
            last = previous_seen.get(outgoing)
            if (outgoing in proposed or source_map[outgoing].get("department") != group
                    or last is None or not timedelta(0) < observed - last <= RECENT_DISPLACED):
                continue
            replay = list(baseline)
            replay[index] = incoming
            return {"outgoing": outgoing, "incoming": incoming, "department": group,
                    "hypotheticalOptionalOrder": replay, "protectedPrefix": protected}
    return None


def assess(state, report, sources, observed_at, as_of):
    """Require natural, exact, deduplicated full cohorts in one registry version."""
    clean = history.merge(state, [], as_of)
    journal._sources(sources)
    registry = history.digest(sources)
    mandatory = sorted("concert:" + r["id"] for r in sources["venues"] if r["priority"] == "P1")
    optional = { "concert:" + r["id"] for r in sources["venues"] if r["priority"] == "P2"}
    observed_key = journal._utc(observed_at)
    observed = stamp(observed_key)
    current = next((r for r in clean["cycles"] if r["observedAt"] == observed_key), None)
    cutoff = as_of - timedelta(days=RECENT_DAYS - 1)
    comparable, all_natural = {}, []
    for row in clean["cycles"]:
        day = journal._paris_day(row["observedAt"])
        if (row["registryDigest"] != registry or row["trigger"] != "schedule"
                or day < cutoff or row["observedAt"] > observed_key):
            continue
        all_natural.append(row)
        expected = rotation(sources, day, row["scanSlot"])
        if (expected and row["actual"] == sorted(expected)
                and row["mandatoryMeasured"] == mandatory and row["optionalCost"] is not None
                and row["optionalCost"]["dispatches"] > 0):
            # A rerun of one scheduled day/slot cannot increase readiness.
            comparable.setdefault((day, row["scanSlot"]), row)
    n = len(comparable)
    days = len({key[0] for key in comparable})
    slots = {str(slot): sum(key[1] == slot for key in comparable) for slot in (0, 1, 2)}
    measured = {s for row in comparable.values() for s in row["actual"]}
    blockers = []
    if n < MIN_CYCLES:
        blockers.append("insufficient_comparable_scheduled_cycles")
    if days < MIN_DAYS:
        blockers.append("insufficient_distinct_scheduled_days")
    if any(count < MIN_SLOT_CYCLES for count in slots.values()):
        blockers.append("insufficient_scan_slot_coverage")
    if optional - measured:
        blockers.append("optional_sources_without_comparable_measurement")
    baseline = []
    if current is None or current["trigger"] != "schedule" or current["registryDigest"] != registry:
        blockers.append("current_cycle_not_verified_scheduled")
    else:
        key = (journal._paris_day(current["observedAt"]), current["scanSlot"])
        if comparable.get(key) != current:
            blockers.append("current_baseline_incomplete_or_replayed")
        else:
            baseline = rotation(sources, key[0], key[1])
    proposed = report.get("proposedOptional")
    if (current is None or current["proposed"] != proposed or current["actual"] != report.get("actualObservedOptional")
            or report.get("selectionApplied") is not False or report.get("publicationAllowed") is not False):
        blockers.append("latest_comparison_mismatch")
    replay = None
    if not blockers:
        previous_seen = {}
        # Observe all prior scheduled measured attempts for this registry.
        # Missing telemetry is unknown; all real rate limits remain mandatory.
        for row in all_natural:
            if row["observedAt"] < observed_key:
                for sid in row["actual"]:
                    previous_seen[sid] = stamp(row["observedAt"])
        all_seen = {}
        for row in clean["cycles"]:
            if row["registryDigest"] == registry and row["observedAt"] < observed_key:
                for sid in row["actual"]:
                    all_seen[sid] = stamp(row["observedAt"])
        replay = bounded_replay(baseline, proposed, sources, report["sources"], previous_seen, observed,
                                all_seen=all_seen)
        if replay is None:
            blockers.append("no_safe_same_department_replay")
    return {
        "mode": "offline_readiness", "activationAllowed": False, "selectionApplied": False,
        "publicationAllowed": False, "causalGain": None,
        "registryDigest": registry, "minimumComparableScheduledCycles": MIN_CYCLES,
        "minimumDistinctScheduledDays": MIN_DAYS, "minimumPerSlot": MIN_SLOT_CYCLES,
        "comparableScheduledCycles": n, "distinctScheduledDays": days, "cyclesBySlot": slots,
        "optionalWithoutComparableMeasurement": sorted(optional - measured),
        "observationThresholdsMet": n >= MIN_CYCLES and days >= MIN_DAYS
                                    and all(v >= MIN_SLOT_CYCLES for v in slots.values()) and not optional - measured,
        "blockers": blockers, "boundedReplay": replay,
        "stillRequired": ["independent_live_catalogue_validation", "explicit_pilot_approval",
                          "runtime_budget_and_cadence_checks", "separate_reversible_activation"],
    }
