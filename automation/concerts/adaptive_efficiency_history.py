"""Private, read-only-policy history of shadow comparisons, never a scheduler.

Each entry freezes the comparison of one exact natural discovery timestamp.
Only measured optional attempts are comparable. Hypothetical proposals have
no observed costs or outcomes, so overlap is descriptive, not a causal gain.
"""
from collections import Counter, defaultdict
from datetime import date, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re

from . import adaptive_result_journal as journal
from .adaptive_candidate_origins import stamp
from .adaptive_cost_checkpoint import INTAKE, private_path, read
from ..common.adaptive_source_shadow import atomic_json
from ..common.source_transport_observation import totals

HISTORY = INTAKE / "adaptive-efficiency-history.json"
SCHEMA = "grossesondes.concert.adaptive-efficiency-history.v1"
REPORT_SCHEMA = "grossesondes.concert.adaptive-efficiency-shadow.v1"
POLICY = "concert-shadow-positive-v1"
WINDOW = 90
MAX_CYCLES = 1000
FIELDS = {"observedAt", "scanSlot", "asOf", "registryDigest", "policy",
          "actual", "control", "proposed", "mandatoryMeasured", "explorationSlots",
          "coverage", "optionalCost", "mandatoryCost", "positiveEvidenceSources",
          "eligibleOptional", "cohort"}
COST_FIELDS = {"dispatches", "elapsedMs", "failedCalls"}
TRIGGERS = {"schedule", "push", "workflow_dispatch", "unknown"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def cost(rows):
    if not rows:
        return None
    measured = [totals(r["transportObservation"]) for r in rows]
    return {key: sum(row[key] for row in measured) for key in sorted(COST_FIELDS)}


def entry(report, metrics, sources, as_of, trigger="unknown"):
    require(report.get("schema") == REPORT_SCHEMA and report.get("mode") == "shadow"
            and report.get("selectionApplied") is False and report.get("publicationAllowed") is False
            and report.get("sourceRewards") is None and report.get("asOf") == as_of.isoformat()
            and report.get("comparisonScope") == "measured_registered_venue_attempts_only",
            "Invalid shadow comparison")
    observed = stamp(metrics.get("venueObservationAt"))
    generated = stamp(metrics.get("generatedAt"))
    slot = metrics.get("venueScanSlot")
    require(observed is not None and generated is not None and observed <= generated
            and journal._slot(slot) and journal._paris_day(metrics["generatedAt"]) <= as_of,
            "Incomplete cycle identity")
    names = journal._sources(sources)
    pool = {"concert:" + row["id"]: row for row in sources["venues"]}
    require(all(row.get("priority") in ("P1", "P2") for row in pool.values()), "Invalid priority")
    optional = {sid for sid, row in pool.items() if row["priority"] == "P2"}
    mandatory = set(pool) - optional
    measured = journal._metric_rows(metrics, names)
    actual = sorted("concert:" + row["sourceId"] for row in measured
                    if "concert:" + row["sourceId"] in optional)
    mandatory_actual = sorted("concert:" + row["sourceId"] for row in measured
                              if "concert:" + row["sourceId"] in mandatory)
    control, proposed = report["controlOptional"], report["proposedOptional"]
    require(report["actualObservedOptional"] == actual
            and report["mandatoryUnchanged"] == sorted(mandatory)
            and report["optionalComparisonLimit"] == len(actual)
            and isinstance(control, list) and isinstance(proposed, list)
            and set(control) <= optional and set(proposed) <= optional,
            "Comparison inconsistent with measured scope")
    coverage = {label: dict(sorted(Counter(pool[s].get("department") or "unknown"
                                           for s in ids).items()))
                for label, ids in (("actual", actual), ("control", control), ("proposed", proposed))}
    require(coverage["actual"] == report["actualCoverageGroups"]
            and coverage["control"] == report["controlCoverageGroups"]
            and coverage["proposed"] == report["proposedCoverageGroups"], "Inconsistent coverage")
    stats = report["sources"]
    require(isinstance(stats, dict) and set(stats) == set(pool), "Invalid cohort sources")
    mature_attempts = sum(v["matureMeasuredAttempts"] for v in stats.values())
    dispatches = sum(v["matureDispatches"] or 0 for v in stats.values()) if mature_attempts else None
    cohort = {"start": report["cohortStart"], "end": report["cohortEnd"],
              "measuredAttempts": mature_attempts, "dispatches": dispatches,
              "attributedAttempts": sum(v["matureAttributedAttempts"] for v in stats.values()),
              "observedGitDeltas": sum(v["matureAttributedGitDeltas"] for v in stats.values())}
    return validate_entry({
        "observedAt": journal._utc(metrics["venueObservationAt"]), "scanSlot": slot,
        "asOf": as_of.isoformat(), "registryDigest": digest(sources), "policy": POLICY,
        "trigger": trigger,
        "actual": actual, "control": control, "proposed": proposed,
        "eligibleOptional": sorted(optional), "cohort": cohort,
        "mandatoryMeasured": mandatory_actual, "explorationSlots": report["explorationSlots"],
        "coverage": coverage, "positiveEvidenceSources": report["positiveEvidenceSources"],
        "optionalCost": cost([r for r in measured if "concert:" + r["sourceId"] in optional]),
        "mandatoryCost": cost([r for r in measured if "concert:" + r["sourceId"] in mandatory]),
    }, as_of)


def validate_entry(row, as_of):
    # Old shadow entries have no authenticated trigger; never infer schedule.
    require(isinstance(row, dict) and set(row) in (FIELDS, FIELDS | {"trigger"})
            and row.get("trigger", "unknown") in TRIGGERS and row["policy"] == POLICY
            and isinstance(row["registryDigest"], str)
            and re.fullmatch(r"[a-f0-9]{64}", row["registryDigest"]) is not None
            and journal._slot(row["scanSlot"]), "Invalid history entry")
    day = date.fromisoformat(row["asOf"])
    observed = journal._utc(row["observedAt"])
    require(journal._paris_day(observed) <= day <= as_of, "Future history entry")
    for field in ("actual", "control", "proposed", "mandatoryMeasured", "eligibleOptional"):
        ids = row[field]
        require(isinstance(ids, list) and len(ids) <= 1000
                and all(isinstance(s, str) and s.startswith("concert:")
                        and journal.valid_id(s[8:]) for s in ids)
                and len(set(ids)) == len(ids), "Invalid comparison source IDs")
    n = len(row["actual"])
    explore = row["explorationSlots"]
    require(row["actual"] == sorted(row["actual"])
            and row["mandatoryMeasured"] == sorted(row["mandatoryMeasured"])
            and row["eligibleOptional"] == sorted(row["eligibleOptional"])
            and set(row["actual"] + row["control"] + row["proposed"]) <= set(row["eligibleOptional"])
            and len(row["control"]) == len(row["proposed"]) == n
            and type(explore) is int and explore == (n + 1) // 2
            and row["control"][:explore] == row["proposed"][:explore]
            and not set(row["mandatoryMeasured"]).intersection(row["actual"] + row["control"] + row["proposed"])
            and type(row["positiveEvidenceSources"]) is int
            and 0 <= row["positiveEvidenceSources"] <= 1000, "Invalid comparison scope")
    require(isinstance(row["coverage"], dict) and set(row["coverage"]) == {"actual", "control", "proposed"},
            "Invalid coverage fields")
    for counts in row["coverage"].values():
        require(isinstance(counts, dict) and all(isinstance(k, str) and k
                and type(v) is int and 0 < v <= n for k, v in counts.items())
                and sum(counts.values()) == n, "Invalid coverage counts")
    for field, measured in (("optionalCost", n), ("mandatoryCost", len(row["mandatoryMeasured"]))):
        value = row[field]
        require((value is None and measured == 0) or (measured > 0 and isinstance(value, dict)
                 and set(value) == COST_FIELDS and all(type(v) is int and 0 <= v <= 100_000_000 * measured
                                                      for v in value.values())), "Invalid history cost")
    cohort = row["cohort"]
    require(isinstance(cohort, dict) and set(cohort) == {"start", "end", "measuredAttempts",
            "dispatches", "attributedAttempts", "observedGitDeltas"}
            and date.fromisoformat(cohort["start"]) == day - timedelta(days=29)
            and date.fromisoformat(cohort["end"]) == day - timedelta(days=7)
            and all(type(cohort[k]) is int and 0 <= cohort[k] <= 200_000
                    for k in ("measuredAttempts", "attributedAttempts", "observedGitDeltas"))
            and cohort["attributedAttempts"] <= min(cohort["measuredAttempts"], cohort["observedGitDeltas"])
            and ((cohort["measuredAttempts"] == 0 and cohort["dispatches"] is None)
                 or (cohort["measuredAttempts"] > 0 and type(cohort["dispatches"]) is int
                     and 0 <= cohort["dispatches"] <= 100_000_000 * cohort["measuredAttempts"])),
            "Invalid mature cohort snapshot")
    return {**row, "observedAt": observed, "trigger": row.get("trigger", "unknown")}


def merge(previous, rows, as_of):
    require(type(as_of) is date, "Invalid history date")
    previous = {"schema": SCHEMA, "asOf": as_of.isoformat(), "cycles": []} if previous is None else previous
    require(isinstance(previous, dict) and previous.get("schema") == SCHEMA
            and date.fromisoformat(previous["asOf"]) <= as_of
            and isinstance(previous.get("cycles"), list), "Invalid history or clock rollback")
    cutoff = as_of - timedelta(days=WINDOW - 1)
    result = {}
    for raw in previous["cycles"] + list(rows):
        row = validate_entry(raw, as_of)
        if journal._paris_day(row["observedAt"]) < cutoff:
            continue
        key = row["observedAt"]
        require(key not in result or result[key] == row, "Cycle evidence conflict")
        result[key] = row
    require(len(result) <= MAX_CYCLES, "History capacity exceeded")
    return {"schema": SCHEMA, "asOf": as_of.isoformat(), "cycles": [result[k] for k in sorted(result)]}


def summarize(history):
    """Partition by registry fingerprint; do not combine unlike control pools."""
    partitions = defaultdict(list)
    for row in history["cycles"]:
        partitions[(row["policy"], row["registryDigest"])].append(row)
    summaries = []
    for (policy, registry), rows in sorted(partitions.items()):
        counters = {field: Counter(s for row in rows for s in row[field])
                    for field in ("actual", "control", "proposed")}
        measured = [r["optionalCost"] for r in rows if r["optionalCost"] is not None]
        mandatory_cost = [r["mandatoryCost"] for r in rows if r["mandatoryCost"] is not None]
        eligible = set(rows[-1]["eligibleOptional"])
        require(all(set(r["eligibleOptional"]) == eligible for r in rows), "Registry partition conflict")
        summaries.append({
            "policy": policy, "registryDigest": registry, "cycles": len(rows),
            "cyclesByTrigger": dict(sorted(Counter(r.get("trigger", "unknown") for r in rows).items())),
            "cyclesWithoutMeasuredOptional": sum(not r["actual"] for r in rows),
            "cyclesWithPositiveEvidence": sum(r["positiveEvidenceSources"] > 0 for r in rows),
            "cyclesWithDifferentProposal": sum(r["control"] != r["proposed"] for r in rows),
            "measuredOptionalSlots": sum(len(r["actual"]) for r in rows),
            "eligibleOptional": len(eligible),
            "optionalWithoutMeasuredAttemptInHistory": sorted(eligible - set(counters["actual"])),
            "measuredMandatorySlots": sum(len(r["mandatoryMeasured"]) for r in rows),
            "measuredMandatoryCost": {k: sum(c[k] for c in mandatory_cost) for k in sorted(COST_FIELDS)}
                                     if mandatory_cost else None,
            # Cohorts overlap; never add historical cumulative outcome counts.
            "latestMatureCohort": rows[-1]["cohort"],
            "reservedExplorationSlots": sum(r["explorationSlots"] for r in rows),
            "actualVsProposedOverlap": sum(len(set(r["actual"]) & set(r["proposed"])) for r in rows),
            "controlVsProposedOverlap": sum(len(set(r["control"]) & set(r["proposed"])) for r in rows),
            "measuredOptionalCost": {k: sum(c[k] for c in measured) for k in sorted(COST_FIELDS)}
                                    if measured else None,
            "coverageGroups": {field: sorted({g for r in rows for g in r["coverage"][field]})
                               for field in counters},
            "sourceFrequency": {field: dict(sorted(counts.items())) for field, counts in counters.items()},
        })
    return {"mode": "shadow", "selectionApplied": False, "publicationAllowed": False,
            "causalGain": None, "retainedCycles": len(history["cycles"]), "partitions": summaries}


def record(root, report, metrics, sources, as_of, trigger="unknown"):
    row = entry(report, metrics, sources, as_of, trigger)
    path = private_path(root, HISTORY)
    lock = private_path(root, Path(str(HISTORY) + ".lock"))
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        previous = read(path) if path.exists() else None
        current = merge(previous, [row], as_of)
        result = summarize(current)
        atomic_json(path, current)
        return result
