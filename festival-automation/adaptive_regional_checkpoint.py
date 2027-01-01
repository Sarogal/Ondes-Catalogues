"""Private regional Festivals transport history using the common shadow ledger.

Capture only current, registered root/page attempts corroborated by the
existing private diagnostic. Never fetch, qualify or authorize a festival.
Pagination costs remain separate from root ranking; raw leads are not utility.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from automation.common import adaptive_source_shadow as shadow
from automation.common.source_transport_observation import regional_transport_fields, totals
from regional_festival_discovery import load_indexes, SHARED_INDEX_URLS, permitted_url, MAX_INDEXES
from regional_agenda_pagination import canonical_page_url
from regional_source_diagnostics import KEY
import adaptive_regional_comparison as comparison
import adaptive_regional_discovery_links as discovery_links

SCHEMA = "grossesondes.festival.adaptive-regional.v1"
FILE = "adaptive-regional-shadow.json"
REPORT_KEY = "regional_festival_indexes_review_only"
ROOT = "regional_index_root"
PAGE = "regional_index_pagination"
METHOD = re.compile(r"(regional_index_root):(urllib|dns_pinned)|"
                    r"(regional_index_pagination):(urllib|dns_pinned):([a-f0-9]{64})")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pool_for(seeds):
    pool, urls = {}, {}
    for seed in seeds:
        sid = "festival:" + seed["id"]
        require(sid not in pool and seed["url"] not in urls, "Ambiguous regional registry")
        pool[sid] = {"method": ROOT, "group": seed["region"], "mandatory": False}
        urls[seed["url"]] = sid
    return pool, urls


def extract(report, state, seeds, now, shared_urls):
    pool, urls = pool_for(seeds)
    require(report.get("schema") == "grossesondes.source-watch-report.v1"
            and type(report.get("regional_festival_publications")) is int
            and report["regional_festival_publications"] == 0
            and report.get("regional_festival_configured_sources_review_only") == len(seeds)
            and isinstance(report.get(REPORT_KEY), list) and len(report[REPORT_KEY]) <= MAX_INDEXES
            and state.get("schema") == "grossesondes.source-watch.v1"
            and isinstance(state.get(KEY), dict), "Invalid current regional snapshot")
    observations, seen, unknown = [], set(), Counter()
    for raw in report[REPORT_KEY]:
        require(isinstance(raw, dict), "Invalid regional outcome")
        url, origin = raw.get("checked_url"), raw.get("index_url")
        require(isinstance(url, str) and url not in seen, "Duplicate or invalid current page")
        seen.add(url)
        sid = urls.get(origin)
        kind = "ROOT" if url == origin else "PAGINATION"
        if (sid is None or raw.get("region") != pool[sid]["group"]
                or raw.get("page_kind") != kind or raw.get("publication_authorized") is not False
                or raw.get("status") not in ("SCANNED", "INACCESSIBLE")
                or (kind == "PAGINATION" and canonical_page_url(url, origin, permitted_url) != url)):
            unknown["unregistered_or_unverified"] += 1
            continue
        saved = state[KEY].get(url)
        if (not isinstance(saved, dict) or saved.get("source_index") != origin
                or saved.get("checked_url") != url or saved.get("region") != raw["region"]
                or saved.get("page_kind") != kind or saved.get("status") != raw["status"]
                or saved.get("publication_authorized") is not False):
            unknown["no_matching_private_diagnostic"] += 1
            continue
        day = saved.get("lastAttempted")
        envelope = regional_transport_fields(raw, day, kind) if day == report.get("date") else {}
        if not envelope or envelope != regional_transport_fields(saved, day, kind):
            unknown["missing_or_mismatched_transport"] += 1
            continue
        expected_method = "dns_pinned" if origin in shared_urls else "urllib"
        if envelope["transportMethod"] != expected_method:
            unknown["unexpected_transport_method"] += 1
            continue
        observed = datetime.fromisoformat(envelope["transportObservedAt"])
        if not timedelta(0) <= now - observed <= timedelta(days=1):
            unknown["stale_or_future_transport"] += 1
            continue
        measured = totals(envelope["transportObservation"])
        method = (ROOT + ":" + expected_method if kind == "ROOT" else PAGE + ":" + expected_method
                  + ":" + hashlib.sha256(url.encode()).hexdigest())
        if measured["logicalCalls"] != 1 or (raw["status"] == "SCANNED" and not measured["dispatches"]):
            unknown["no_measured_reader_call"] += 1
            continue
        status = ("read" if raw["status"] == "SCANNED" else
                  "error" if measured["dispatches"] else "held")
        links = raw.get("thematic_links")
        # No missing counter is silently zero-filled; report and persisted
        # diagnostic must agree before using even a raw discovery count.
        raw_leads = links if (status == "read" and type(links) is int and 0 <= links <= 10000
                              and links == saved.get("thematic_links")) else None
        observations.append(shadow.observation(sid, method, envelope["transportObservedAt"], status,
                                              pages_read=1 if status == "read" else None,
                                              raw_leads=raw_leads, requests=measured["dispatches"],
                                              elapsed_ms=measured["elapsedMs"]))
    return pool, observations, dict(sorted(unknown.items()))


def validated_rows(ledger):
    seen = set()
    for row in ledger["rows"]:
        method = METHOD.fullmatch(row["method"])
        require(method is not None and re.fullmatch(r"festival:[a-z0-9-]{5,67}", row["source"])
                and all(row[k] is None for k in ("verified_new", "verified_corrections", "duplicates",
                                                "rejections", "stale", "confirmed_publications")),
                "Unexpected regional ledger evidence")
        # A transport-reader change may not duplicate an exact page attempt.
        key = (row["source"], method.group(5) or ROOT, row["when"])
        require(key not in seen, "Conflicting exact regional attempt")
        seen.add(key)


def build(previous, report, state, seeds, now, shared_urls):
    pool, incoming, unknown = extract(report, state, seeds, now, shared_urls)
    if not incoming:
        return None
    require(previous is None or previous.get("schema") == SCHEMA, "Unknown regional checkpoint")
    ledger = shadow.merge(previous["ledger"] if previous else None, incoming, now.date())
    validated_rows(ledger)
    roots = [{**r, "method": ROOT} for r in ledger["rows"] if r["method"].startswith(ROOT + ":")]
    root_ids = sorted({r["source"] for r in incoming if r["method"].startswith(ROOT + ":")})
    ranking = shadow.ranking({"rows": roots}, pool, len(root_ids), now.date())
    by_method = defaultdict(Counter)
    for row in ledger["rows"]:
        key = ":".join(row["method"].split(":")[:2])
        counts = by_method[key]
        for field in ("requests", "elapsed_ms"):
            if row[field] is not None:
                counts[field] += row[field]
                counts[field + "_samples"] += 1
        counts["attempts"] += 1
        counts["read"] += int(row["status"] == "read")
        counts["errors"] += int(row["status"] == "error")
        counts["held"] += int(row["status"] == "held")
    return {"schema": SCHEMA, "ledger": ledger,
            "comparisonRegistryDigest": comparison.digest(pool),
            "comparisonHistory": comparison.compare(previous, incoming, unknown, pool, now),
            "discoveryLinks": discovery_links.build(previous.get("discoveryLinks") if previous else None,
                                                    report, state, incoming, ledger, seeds, now),
            "latest": {**ranking, "selectionApplied": False, "sourceRewards": None,
                       "publicationAllowed": False, "currentMeasuredRoots": root_ids,
                       "currentMeasuredPaginationAttempts": sum(r["method"].startswith(PAGE + ":")
                                                                for r in incoming),
                       "currentUnmeasuredOrHeld": unknown,
                       "retainedTransportByMethod": {k: dict(v) for k, v in sorted(by_method.items())},
                       "comparison": "root coverage only; no verified yield or deployment assertion"}}


def safe_path(root, filename):
    root = root.resolve(strict=True)
    target = root / filename
    require(root.is_dir() and not target.is_symlink() and target.resolve().parent == root,
            "Invalid private checkpoint path")
    return target


def run(intake, report, seeds, now, shared_urls):
    path = safe_path(intake, FILE)
    lock = safe_path(intake, FILE + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        previous = read(path) if path.exists() else None
        result = build(previous, report, read(safe_path(intake, "source-watch-state.json")),
                       seeds, now, shared_urls)
        if result is None:
            return False
        shadow.atomic_json(path, result)
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intake", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        seeds = load_indexes(read(Path(__file__).with_name("regional_festival_indexes.json")), include_shared=True)
        changed = run(args.intake, read(args.report), seeds, datetime.now(timezone.utc), SHARED_INDEX_URLS)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        print("Regional adaptive checkpoint held; existing intake unchanged.")
        return 1
    print("Private regional adaptive checkpoint recorded." if changed else "No measured regional attempt.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
