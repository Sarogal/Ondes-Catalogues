"""Private offline journal of attributable deltas and their measured attempts.

Inputs must be trusted snapshots. Not a publisher or a scheduler. Persistent
event IDs prevent re-credit after the 90-day attempt window expires. A delta
without a matching attempt remains an observation, never a zero-cost result.
"""
from collections import Counter, defaultdict
from datetime import date, timedelta, timezone
import fcntl
import json
import os
import re
from zoneinfo import ZoneInfo
from .adaptive_candidate_origins import stamp, valid_id
from .adaptive_source_results import SCHEMA as RESULT_SCHEMA
from ..common.source_transport_observation import validate_cost, totals
from ..common.adaptive_source_shadow import atomic_json

SCHEMA = "grossesondes.concert.adaptive-result-journal.v1"
WINDOW = 90
MAX_EVENTS = 200_000
MAX_ATTEMPTS = 100_000
STATUSES = {"fetched", "source_error", "robots_denied_or_unavailable"}
EVENT_FIELDS = {"eventId", "candidateId", "sourceId", "candidateIdentityDigest",
                "approvalDigest", "firstObservedAt", "firstScanSlot", "reviewedAt",
                "catalogueObserved", "alsoObservedInSuppliedDeployment"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _utc(value):
    instant = stamp(value)
    require(instant is not None, "Invalid observation timestamp")
    return instant.astimezone(timezone.utc).isoformat()


def _paris_day(value):
    return stamp(value).astimezone(ZoneInfo("Europe/Paris")).date()


def _slot(value):
    return type(value) is int and value in (0, 1, 2)


def _sources(registry):
    require(isinstance(registry, dict) and registry.get("schema") == "grossesondes.concert.sourcelist.v1"
            and isinstance(registry.get("venues"), list), "Invalid source registry")
    names = {}
    for row in registry["venues"]:
        require(isinstance(row, dict) and valid_id(row.get("id")) and isinstance(row.get("name"), str),
                "Invalid source registry row")
        require(row["id"] not in names, "Ambiguous source registry ID")
        names[row["id"]] = row["name"]
    return names


def _attempt(raw):
    require(isinstance(raw, dict) and set(raw) == {"sourceId", "observedAt", "scanSlot", "status", "transportObservation"}
            and valid_id(raw.get("sourceId")) and _slot(raw.get("scanSlot"))
            and raw.get("status") in STATUSES, "Invalid attempt row")
    cost = validate_cost(raw["transportObservation"])
    require(cost is not None, "Invalid attempt cost")
    return {**raw, "observedAt": _utc(raw["observedAt"]), "transportObservation": cost}


def _key(row):
    # A timestamp cannot be reused for a different slot for the same source.
    return row["sourceId"], row["observedAt"]


def _metric_rows(report, names):
    require(isinstance(report, dict) and report.get("schema") == "grossesondes.concert.intake.metrics.v1"
            and isinstance(report.get("venueSources"), list), "Invalid metrics report")
    slot = report.get("venueScanSlot")
    # Legacy reports have no exact attempt slot; do not infer it from time.
    if not _slot(slot) or stamp(report.get("venueObservationAt")) is None:
        return []
    counts = Counter(r["sourceId"] for r in report["venueSources"]
                     if isinstance(r, dict) and valid_id(r.get("sourceId")))
    rows = []
    for r in report["venueSources"]:
        if not isinstance(r, dict) or not valid_id(r.get("sourceId")):
            continue
        sid = r["sourceId"]
        if (counts[sid] != 1 or sid not in names or r.get("name") != names[sid]
                or r.get("status") not in STATUSES or validate_cost(r.get("transportObservation")) is None):
            continue
        rows.append(_attempt({"sourceId": sid, "observedAt": report["venueObservationAt"],
                              "scanSlot": slot, "status": r["status"],
                              "transportObservation": r["transportObservation"]}))
    return rows


def _event(raw, as_of):
    require(isinstance(raw, dict) and set(raw) == EVENT_FIELDS, "Invalid source-result evidence row")
    require(all(valid_id(raw.get(k), 240 if k != "sourceId" else 160)
                for k in ("eventId", "candidateId", "sourceId")), "Invalid evidence identifiers")
    require(all(isinstance(raw.get(k), str) and re.fullmatch(r"[a-f0-9]{64}", raw[k])
                for k in ("candidateIdentityDigest", "approvalDigest")), "Invalid evidence fingerprints")
    require(_slot(raw.get("firstScanSlot")) and raw.get("catalogueObserved") is True
            and type(raw.get("alsoObservedInSuppliedDeployment")) is bool,
            "Invalid evidence state")
    when = _utc(raw["firstObservedAt"])
    reviewed = date.fromisoformat(raw["reviewedAt"])
    require(_paris_day(when) <= reviewed <= as_of, "Invalid evidence chronology")
    return {**raw, "firstObservedAt": when}


def _report_rows(report, as_of, names):
    require(isinstance(report, dict) and report.get("schema") == RESULT_SCHEMA
            and report.get("publicationAllowed") is False and "sourceRewards" in report
            and report["sourceRewards"] is None and type(report.get("deploymentCompared")) is bool
            and isinstance(report.get("evidence"), list)
            and type(report.get("sourceAttributedDeltas")) is int
            and report["sourceAttributedDeltas"] == len(report["evidence"]), "Invalid source-result report")
    rows = [_event(r, as_of) for r in report["evidence"]]
    require(len({r["eventId"] for r in rows}) == len(rows), "Duplicate event in result report")
    require(all(r["sourceId"] in names for r in rows), "Unregistered result source")
    require(report["deploymentCompared"] or not any(r["alsoObservedInSuppliedDeployment"] for r in rows),
            "Deployment not compared")
    return rows


def merge(previous, metrics_reports, result_reports, registry, as_of):
    """Pure monotonic merge. A conflict rejects the batch, preserving old state.

    Attempts expire; event identity tombstones do not. Missing costs/results
    are unknown. Deployment observation can only be promoted, not counted twice.
    """
    require(type(as_of) is date, "Invalid journal date")
    names = _sources(registry)
    if previous is None:
        previous = {"schema": SCHEMA, "asOf": as_of.isoformat(), "attempts": [], "events": []}
    require(isinstance(previous, dict) and previous.get("schema") == SCHEMA
            and date.fromisoformat(previous["asOf"]) <= as_of
            and isinstance(previous.get("attempts"), list) and isinstance(previous.get("events"), list),
            "Invalid journal or clock rollback")
    cutoff = as_of - timedelta(days=WINDOW - 1)
    attempts, events, by_candidate, by_approval = {}, {}, {}, {}
    for raw in previous["attempts"] + [r for report in metrics_reports for r in _metric_rows(report, names)]:
        row = _attempt(raw)
        day = _paris_day(row["observedAt"])
        require(day <= as_of, "Future attempt")
        if day < cutoff:
            continue
        key = _key(row)
        require(key not in attempts or attempts[key] == row, "Conflicting attempt")
        attempts[key] = row
    incoming = [r for report in result_reports for r in _report_rows(report, as_of, names)]
    for raw in previous["events"] + incoming:
        row = _event(raw, as_of)
        eid = row["eventId"]
        require(by_candidate.get(row["candidateId"], eid) == eid
                and by_approval.get(row["approvalDigest"], eid) == eid, "Conflicting event identity")
        by_candidate[row["candidateId"]] = eid
        by_approval[row["approvalDigest"]] = eid
        if eid in events:
            old = events[eid]
            flag = "alsoObservedInSuppliedDeployment"
            require(all(old[k] == row[k] for k in EVENT_FIELDS - {flag}), "Conflicting event attribution")
            row[flag] = old[flag] or row[flag]
        events[eid] = row
    require(len(attempts) <= MAX_ATTEMPTS and len(events) <= MAX_EVENTS, "Journal capacity exceeded")
    return {"schema": SCHEMA, "asOf": as_of.isoformat(),
            "attempts": [attempts[k] for k in sorted(attempts)],
            "events": [events[k] for k in sorted(events)]}


def _matched(event, attempts):
    attempt = attempts.get((event["sourceId"], event["firstObservedAt"]))
    if attempt is None or attempt["scanSlot"] != event["firstScanSlot"] or attempt["status"] != "fetched":
        return None
    root = attempt["transportObservation"]["kinds"]["root"]
    return attempt if root["dispatches"] > 0 and root["logicalCalls"] > root["failedCalls"] else None


def summarize(journal):
    """Private aggregate, not a measured productivity score.

    All retained measured costs count once, including errors and held attempts.
    Outcomes of attempts without evidence remain unknown, not zero utility.
    """
    attempts = {_key(row): row for row in journal["attempts"]}
    sources = defaultdict(Counter)
    matched_keys = defaultdict(set)
    for row in attempts.values():
        counts = sources[row["sourceId"]]
        cost = totals(row["transportObservation"])
        counts["measuredAttempts"] += 1
        counts["dispatches"] += cost["dispatches"]
        counts["elapsedMs"] += cost["elapsedMs"]
        counts["failedCalls"] += cost["failedCalls"]
    for row in journal["events"]:
        counts = sources[row["sourceId"]]
        counts["historicalUniqueCatalogueDeltas"] += 1
        counts["historicalUniqueDeploymentObservations"] += int(row["alsoObservedInSuppliedDeployment"])
        attempt = _matched(row, attempts)
        if attempt is None:
            counts["deltasWithoutRetainedMatchingAttempt"] += 1
        else:
            counts["deltasWithMatchingAttempt"] += 1
            counts["deploymentObservationsWithMatchingAttempt"] += int(row["alsoObservedInSuppliedDeployment"])
            matched_keys[row["sourceId"]].add(_key(attempt))
    for sid, counts in sources.items():
        counts["attemptsWithAttributedDelta"] = len(matched_keys[sid])
    return {"mode": "shadow_evidence_only", "publicationAllowed": False, "sourceRewards": None,
            "uniqueEventsEverObserved": len(journal["events"]), "retainedMeasuredAttempts": len(attempts),
            "sources": {sid: dict(counts) for sid, counts in sorted(sources.items())}}


def update_private(path, metrics_reports, result_reports, registry, as_of):
    """Atomic local private checkpoint; caller owns Git concurrency and trust."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        current = merge(previous, metrics_reports, result_reports, registry, as_of)
        report = summarize(current)
        atomic_json(path, current)
        return report
