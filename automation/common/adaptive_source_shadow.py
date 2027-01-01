"""Private, offline observation only. No fetching, scheduling or publisher APIs."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
import fcntl
import json
import os
from pathlib import Path
import tempfile

if __package__:
    from .source_transport_observation import totals as transport_totals, regional_transport_fields
else:
    from source_transport_observation import totals as transport_totals, regional_transport_fields

SCHEMA = "grossesondes.adaptive-source-shadow.v1"
WINDOW = 90
MAX_ROWS = 100_000
FIELDS = ("pages_read", "raw_leads", "verified_new", "verified_corrections",
          "duplicates", "rejections", "stale", "confirmed_publications",
          "requests", "elapsed_ms")
STATUSES = {"read", "error", "held"}
# Unknown means unmeasured, not zero. Only independently attributed verified
# deltas (never raw candidates or approval totals) may supply utility.


def require(condition, message):
    if not condition:
        raise ValueError(message)


def timestamp(value):
    dt = datetime.fromisoformat(value)
    require(dt.tzinfo is not None, "timezone required")
    return dt.astimezone(timezone.utc).isoformat()


def count(value):
    require(value is None or type(value) is int and 0 <= value <= 100_000_000,
            "invalid counter")
    return value


def observation(source, method, when, status, **metrics):
    require(status in STATUSES and isinstance(source, str) and source
            and isinstance(method, str) and method, "invalid observation")
    require(set(metrics) <= set(FIELDS), "unknown metric")
    return {"source": source, "method": method, "when": timestamp(when),
            "status": status, **{k: count(metrics.get(k)) for k in FIELDS}}


def key(row):
    return (row["source"], row["method"], row["when"])


def merge(previous, rows, as_of):
    """Bounded, deterministic replay; reject conflicts rather than double count.
    A late retry outside the retained window cannot reintroduce old evidence.
    """
    if previous is None:
        previous = {"schema": SCHEMA, "asOf": as_of.isoformat(), "rows": []}
    require(previous.get("schema") == SCHEMA, "unknown ledger schema")
    require(date.fromisoformat(previous["asOf"]) <= as_of, "clock moved backwards")
    cutoff = as_of - timedelta(days=WINDOW - 1)
    result = {}
    require(isinstance(previous["rows"], list), "invalid ledger")
    for raw in previous["rows"] + list(rows):
        row = observation(raw["source"], raw["method"], raw["when"], raw["status"],
                          **{k: raw[k] for k in FIELDS})
        day = date.fromisoformat(row["when"][:10])
        require(day <= as_of, "future observation")
        if day < cutoff:
            continue
        identity = key(row)
        require(identity not in result or result[identity] == row,
                "conflicting observation; retained ledger unchanged")
        result[identity] = row
    require(len(result) <= MAX_ROWS, "ledger capacity exceeded")
    return {"schema": SCHEMA, "asOf": as_of.isoformat(),
            "rows": [result[k] for k in sorted(result)]}


def concert_inputs(metrics, registry):
    require(metrics["schema"] == "grossesondes.concert.intake.metrics.v1",
            "unknown concert report")
    require(registry["schema"] == "grossesondes.concert.sourcelist.v1" and
            isinstance(registry.get("venues"), list), "invalid source registry")
    names = defaultdict(list)
    pool = {}
    for item in registry["venues"]:
        source = "concert:" + item["id"]
        require(source not in pool, "duplicate source ID")
        names[item["name"]].append(source)
        pool[source] = {"method": "venue_scan_mixed", "group": item.get("department") or "unknown",
                        "mandatory": item["priority"] == "P1"}
    rows, unmatched = [], 0
    for item in metrics["venueSources"]:
        matches = names[item["name"]]
        if "sourceId" in item:
            # Stable IDs are authoritative only when the current local registry
            # confirms the same name; ambiguous names then need not be dropped.
            source = "concert:" + str(item["sourceId"])
            if source not in matches:
                unmatched += 1
                continue
        else:
            if len(matches) != 1:
                unmatched += 1
                continue
            source = matches[0]
        status = {"fetched": "read", "source_error": "error",
                  "robots_denied_or_unavailable": "held"}[item["status"]]
        cost = transport_totals(item.get("transportObservation")) if "sourceId" in item else None
        # A rebuilt metrics report must not create another transport sample.
        when = metrics.get("venueObservationAt")
        if cost is not None:
            try:
                when = timestamp(when)
            except (TypeError, ValueError):
                cost = None
        # Without a source-attributed, validated transport counter the true
        # request cost remains unknown; pagesChecked is not a request count.
        rows.append(observation(source, "venue_scan_mixed",
                                when if cost is not None else metrics["generatedAt"],
                                status, pages_read=item.get("pagesChecked") if status == "read" else None,
                                raw_leads=item.get("candidatesDetected") if status == "read" else None,
                                requests=cost["dispatches"] if cost is not None else None,
                                elapsed_ms=cost["elapsedMs"] if cost is not None else None))
    return pool, rows, unmatched


def festival_inputs(state, registry):
    require(state["schema"] == "grossesondes.source-watch.v1", "unknown festival state")
    require(registry["schema"] == "grossesondes.regional-festival-indexes.v1",
            "unknown regional index registry")
    pool, urls = {}, {}
    for item in registry["indexes"]:
        source = "festival:" + item["id"]
        require(source not in pool and item["url"] not in urls, "duplicate regional source")
        pool[source] = {"method": "regional_index_root", "group": item["region"], "mandatory": False}
        urls[item["url"]] = source
    rows, unmatched = [], 0
    for url, item in state.get("regional_festival_source_diagnostics_review_only", {}).items():
        # This is a last-day snapshot, not an attempt log. Only exact approved
        # root, never its discovered pagination or links. At most one sample/day.
        if (url not in urls or item.get("source_index") != url or item.get("checked_url") != url
                or item.get("page_kind") != "ROOT" or item.get("publication_authorized") is not False
                or item.get("region") != pool[urls[url]]["group"]):
            unmatched += 1
            continue
        status = {"SCANNED": "read", "INACCESSIBLE": "error"}[item["status"]]
        day = date.fromisoformat(item["lastAttempted"])
        envelope = regional_transport_fields(item, day.isoformat(), "ROOT")
        cost = transport_totals(envelope.get("transportObservation"))
        # Keep the existing per-source/Paris-date snapshot identity (one root
        # per day). The exact attempt timestamp remains in private diagnostics;
        # pagination is not an independent root and is not scored here.
        rows.append(observation(urls[url], "regional_index_root",
                                day.isoformat() + "T00:00:00+00:00", status,
                                pages_read=1 if status == "read" else None,
                                raw_leads=item.get("thematic_links") if status == "read" else None,
                                requests=cost["dispatches"] if cost is not None else None,
                                elapsed_ms=cost["elapsedMs"] if cost is not None else None))
    return pool, rows, unmatched


def ranking(ledger, pool, limit, as_of, *, evidence_bonus=None):
    """Recommend only registered eligible rows. No scheduler consumes output.

    Reserve half the optional slots (at least one) for least recently sampled
    sources across coverage groups; exploit only measured editorial utility.
    Recent transient errors cannot permanently exclude a source.
    """
    require(type(limit) is int and limit >= 0, "invalid limit")
    bonus = {} if evidence_bonus is None else evidence_bonus
    require(isinstance(bonus, dict) and set(bonus) <= set(pool)
            and all(type(value) is Fraction and 0 <= value <= Fraction(1, 10)
                    for value in bonus.values()), "invalid shadow evidence bonus")
    stats = {}
    by_source = defaultdict(list)
    for row in ledger["rows"]:
        source = row["source"]
        if source in pool and row["method"] == pool[source]["method"]:
            by_source[source].append(row)
    for source, meta in sorted(pool.items()):
        rows = by_source[source]
        recent = [r for r in rows if date.fromisoformat(r["when"][:10]) >= as_of - timedelta(days=29)]
        measured = [r for r in recent if r["status"] == "read" and r["requests"] is not None
                    and r["requests"] > 0 and r["verified_new"] is not None
                    and r["verified_corrections"] is not None]
        useful = sum(r["verified_new"] + r["verified_corrections"] for r in measured)
        requests = sum(r["requests"] for r in measured)
        # 1/10 prior: smoothing, recent window; no raw-lead reward.
        score = Fraction(1 + useful, 10 + requests) + bonus.get(source, 0)
        # Totals are null where not measured; counts of measured samples
        # prevent consumers from reading partial totals as complete.
        totals = {k: {"total": sum(r[k] for r in recent if r[k] is not None)
                                  if any(r[k] is not None for r in recent) else None,
                      "samples": sum(r[k] is not None for r in recent)}
                  for k in FIELDS}
        stats[source] = {"totalsRecent": totals, "samples": len(rows), "last": max((r["when"] for r in rows), default=""),
                         "read": sum(r["status"] == "read" for r in recent),
                         "error": sum(r["status"] == "error" for r in recent),
                         "held": sum(r["status"] == "held" for r in recent),
                         "measured": len(measured), "score": score}
    optional = [s for s in pool if not pool[s]["mandatory"]]
    limit = min(limit, len(optional))
    selected, groups = [], Counter()
    explore = (limit + 1) // 2
    for index in range(limit):
        remaining = [s for s in optional if s not in selected]
        if index < explore:
            # Oldest first, geographic diversity on tied dates.
            chosen = min(remaining, key=lambda s: (stats[s]["last"],
                         groups[pool[s]["group"]], stats[s]["samples"], s))
        else:
            chosen = min(remaining, key=lambda s: (-stats[s]["score"],
                         groups[pool[s]["group"]], stats[s]["last"], s))
        selected.append(chosen)
        groups[pool[chosen]["group"]] += 1
    return {"mode": "shadow", "publicationAllowed": False,
            "mandatoryUnchanged": sorted(s for s in pool if pool[s]["mandatory"]),
            "optionalProposed": selected, "eligibleOptional": len(optional),
            "explorationSlots": explore, "coverageGroups": dict(sorted(groups.items())),
            "measuredSources": sum(v["measured"] > 0 for v in stats.values()),
            "sources": {s: {**v, "score": str(v["score"])} for s, v in stats.items()}}


def atomic_json(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".shadow-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def run(report, registry, state_file, engine, as_of, limit):
    pool, rows, unmatched = (concert_inputs if engine == "concerts" else festival_inputs)(report, registry)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    # Lock a persistent sibling (never the inode replaced by atomic write).
    # In production the existing private Git fast-forward/rebase protection
    # will also be needed; this lock governs only the local checkout.
    fd = os.open(str(state_file) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(state_file.read_text()) if state_file.exists() else None
        current = merge(previous, rows, as_of)
        proposal = ranking(current, pool, limit, as_of)
        proposal["unmatchedOrNonRootRows"] = unmatched
        proposal["samplesInWindow"] = len(current["rows"])
        proposal["inputSamples"] = len(rows)
        proposal["actualObservedOptional"] = sorted({r["source"] for r in rows
                                                   if not pool[r["source"]]["mandatory"]})
        proposal["comparison"] = "historical coverage only; no causal gain or publication attribution"
        atomic_json(state_file, current)
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("concerts", "festivals"), required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args()
    require(args.state.resolve() not in (args.report.resolve(), args.registry.resolve()), "input overwrite forbidden")
    result = run(json.loads(args.report.read_text()), json.loads(args.registry.read_text()),
                 args.state, args.engine, args.as_of, args.limit)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
