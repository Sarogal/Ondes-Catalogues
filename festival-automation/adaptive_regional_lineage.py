"""Private exact regional institutional proof lineage; never a source reward.

Observe the existing preflight's digest, a validated private proposal, and a
later versioned public snapshot. The snapshot is NOT independently authenticated
by this observer, and it cannot prove which discovery caused publication.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from grossesondes_institutional_edition import (
    PROOF_MODE, PUBLISHED_CONFIDENCE, PUBLISHED_STATUS, validate_private_proposal,
)
from national_detail_qualification import _eligible_sources
from adaptive_regional_checkpoint import pool_for, safe_path, read, require, shadow, FILE as TRANSPORT_FILE
import adaptive_regional_proof_attempts as proof_attempts
from regional_festival_discovery import load_indexes

SCHEMA = "grossesondes.festival.adaptive-regional-lineage.v1"
FILE = "adaptive-regional-lineage.json"
STATE_KEY = "national_institutional_dates_private"
FIELDS = ("slug", "name", "source", "officialSite", "startDate", "endDate")
HEX = re.compile(r"[0-9a-f]{64}")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*-20[2-4][0-9]")
ROW_FIELDS = {"source", "pageDigest", "editionDigest", "slug", "firstProofDay",
              "latestProofDay", "baselineSnapshotDay", "baseline", "firstLaterMatch"}
MAX_ROWS = 10000


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()


def edition_digest(row):
    return digest({k: row.get(k) for k in FIELDS})


def day(value):
    result = date.fromisoformat(value)
    require(result.isoformat() == value, "Invalid day")
    return result


def proof_digest(source, proposal):
    # Identical contract to the existing institutional preflight.
    return digest({"index": source["index_url"], "page": source["index_page"],
                   "detail": source["url"], "name": source["title"], "year": source["year"],
                   "dates": (proposal["startDate"], proposal["endDate"])})


def proofs(state, queue, patch, seeds, today, witnesses=None):
    require(state.get("schema") == "grossesondes.source-watch.v1"
            and patch.get("schema") == "grossesondes.patch.v1"
            and patch.get("generated_at") == today
            and patch.get("safe_to_publish") is False
            and isinstance(patch.get("additions"), list)
            and len(patch["additions"]) <= 100, "Invalid regional lineage inputs")
    _, urls = pool_for(seeds)
    sources = _eligible_sources(state, queue, today, due_only=False)
    # The existing live scanner deduplicates URLs for network budgets. Here
    # that must not hide an ambiguous attribution between dossiers.
    claims = Counter()
    for dossier in queue["dossiers"]:
        if isinstance(dossier, dict) and isinstance(dossier.get("sources"), list):
            for witness in dossier["sources"]:
                if (isinstance(witness, dict) and witness.get("kind") == "REGIONAL_INDEX_UNVERIFIED"
                        and isinstance(witness.get("url"), str)):
                    claims[witness["url"]] += 1
    by_exact = defaultdict(list)
    for source in sources:
        by_exact[(source["index_url"], source["index_page"], source["url"], source["title"])].append(source)
    records = state.get(STATE_KEY, {})
    require(isinstance(records, dict), "Invalid institutional observations")
    slugs = Counter(p.get("slug") for p in patch["additions"] if isinstance(p, dict))
    output = []
    for proposal in patch["additions"]:
        if not isinstance(proposal, dict) or proposal.get("proofMode") != PROOF_MODE:
            continue
        spec = validate_private_proposal(proposal, today)
        if (spec is None or proposal["verified_at"] != today or slugs[proposal["slug"]] != 1
                or spec["index_url"] not in urls):
            continue
        key = (spec["index_url"], spec["index_page"], spec["url"], spec["title"])
        matched = by_exact.get(key, [])
        if len(matched) != 1 or claims[spec["url"]] != 1:
            continue
        record = records.get(spec["url"])
        if (not isinstance(record, dict) or record.get("lastSeen") != today
                or record.get("lastChecked") != today
                or record.get("digest") != proof_digest(matched[0], proposal)):
            continue
        try:
            if day(record["firstSeen"]) > day(today):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        proof = {"source": urls[spec["index_url"]],
                 "pageDigest": digest(spec["index_page"]),
                 "editionDigest": edition_digest(proposal), "slug": proposal["slug"]}
        output.append(proof)
        if witnesses is not None:
            lead = state["regional_festival_candidates_review_only"][spec["url"]]
            witnesses[row_key(proof)] = {"detailDigest": digest(spec["url"]),
                                         "titleDigest": digest(spec["title"]),
                                         "firstSeen": lead["firstSeen"], "proofDigest": record["digest"]}
    return output


def snapshot(catalog, today):
    require(catalog.get("schema") == 1 and isinstance(catalog.get("festivals"), list)
            and len(catalog["festivals"]) <= 10000, "Invalid public snapshot")
    published_day = day(catalog["generatedAt"])
    require(published_day <= day(today), "Future snapshot")
    by_slug = defaultdict(list)
    for row in catalog["festivals"]:
        require(isinstance(row, dict) and isinstance(row.get("slug"), str), "Invalid public edition")
        by_slug[row["slug"]].append(row)
    return published_day, by_slug


def snapshot_status(row, by_slug, published_day):
    candidates = by_slug.get(row["slug"], [])
    if not candidates:
        return "absent"
    if len(candidates) != 1:
        return "conflicting"
    candidate = candidates[0]
    if (edition_digest(candidate) != row["editionDigest"]
            or candidate.get("sourceConfidence") != PUBLISHED_CONFIDENCE
            or candidate.get("verificationStatus") != PUBLISHED_STATUS):
        return "conflicting"
    try:
        if not day(row["firstProofDay"]) <= day(candidate["lastVerified"]) <= published_day:
            return "conflicting"
    except (ValueError, KeyError, TypeError):
        return "conflicting"
    return "exact_match"


def row_key(row):
    return digest([row["source"], row["pageDigest"], row["editionDigest"]])


def valid_row(row, today):
    require(isinstance(row, dict) and set(row) == ROW_FIELDS
            and re.fullmatch(r"festival:[a-z0-9-]{5,67}", row["source"])
            and HEX.fullmatch(row["pageDigest"]) and HEX.fullmatch(row["editionDigest"])
            and SLUG.fullmatch(row["slug"]) and row["baseline"] in ("absent", "exact_match", "conflicting")
            and day(row["baselineSnapshotDay"]) <= day(row["firstProofDay"])
            <= day(row["latestProofDay"]) <= day(today), "Invalid retained lineage")
    later = row["firstLaterMatch"]
    require(later is None or (row["baseline"] == "absent"
            and day(row["baselineSnapshotDay"]) < day(later)
            and day(row["firstProofDay"]) <= day(later) <= day(today)),
            "Invalid retained snapshot transition")


def build(previous, state, queue, patch, catalog, seeds, today, *, checkpoint=None):
    now = day(today)
    published_day, by_slug = snapshot(catalog, today)
    witnesses = {}
    incoming = proofs(state, queue, patch, seeds, today, witnesses)
    if previous is None and not incoming:
        return None
    rows = {}
    if previous is not None:
        require(previous.get("schema") == SCHEMA and day(previous["asOf"]) <= now
                and day(previous["snapshotDay"]) <= published_day
                and isinstance(previous.get("rows"), list)
                and len(previous["rows"]) <= MAX_ROWS, "Invalid checkpoint or reversed snapshot")
        for row in previous["rows"]:
            valid_row(row, today)
            key = row_key(row)
            require(key not in rows, "Duplicate retained lineage")
            if now - day(row["latestProofDay"]) < timedelta(days=90):
                rows[key] = dict(row)
    new_keys = set()
    for proof in incoming:
        key = row_key(proof)
        if key in rows:
            rows[key]["latestProofDay"] = today
        else:
            new_keys.add(key)
            row = {**proof, "firstProofDay": today, "latestProofDay": today,
                   "baselineSnapshotDay": published_day.isoformat(), "firstLaterMatch": None}
            row["baseline"] = snapshot_status(row, by_slug, published_day)
            rows[key] = row
    require(len(rows) <= MAX_ROWS, "Lineage capacity exceeded")
    # Multiple independent roots/pages for the same edition are informative,
    # but never an exclusive transition attributable to one source.
    multiplicity = Counter(r["editionDigest"] for r in rows.values())
    per_source = defaultdict(Counter)
    pool, _ = pool_for(seeds)
    for row in rows.values():
        valid_row(row, today)
        if row["source"] not in pool:
            continue
        counts = per_source[row["source"]]
        counts["retainedPrivateProofs"] += 1
        status = snapshot_status(row, by_slug, published_day)
        counts[status] += 1
        if multiplicity[row["editionDigest"]] != 1:
            counts["ambiguousLineages"] += 1
            continue
        if (status == "exact_match" and row["baseline"] == "absent"
                and published_day > day(row["baselineSnapshotDay"])
                and published_day >= day(row["firstProofDay"])
                and day(by_slug[row["slug"]][0]["lastVerified"]) <= published_day):
            row["firstLaterMatch"] = row["firstLaterMatch"] or published_day.isoformat()
        counts["laterSnapshotMatches"] += int(row["firstLaterMatch"] is not None
                                               and status == "exact_match")
    return {"schema": SCHEMA, "asOf": today, "snapshotDay": published_day.isoformat(),
            "rows": [rows[k] for k in sorted(rows)],
            "attemptLinks": proof_attempts.bind(previous.get("attemptLinks") if previous else None,
                                                rows, witnesses, new_keys, checkpoint, pool, today),
            "latest": {"mode": "shadow", "sourceRewards": None, "publicationsAttributed": None,
                       "snapshotSignatureChecked": False, "selectionApplied": False,
                       "publicationAllowed": False, "currentPrivateProofs": len(incoming),
                       "sources": {k: dict(v) for k, v in sorted(per_source.items())}}}


def run(intake, catalog, seeds, today):
    path = safe_path(intake, FILE)
    lock = safe_path(intake, FILE + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        transport = safe_path(intake, TRANSPORT_FILE)
        result = build(read(path) if path.exists() else None,
                       read(safe_path(intake, "source-watch-state.json")),
                       read(safe_path(intake, "national-festival-discovery-review.json")),
                       read(safe_path(intake, "patch-" + today + ".json")),
                       catalog, seeds, today, checkpoint=read(transport) if transport.exists() else None)
        if result is None:
            return False
        shadow.atomic_json(path, result)
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intake", required=True, type=Path)
    parser.add_argument("--catalog", required=True, type=Path)
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    try:
        seeds = load_indexes(read(Path(__file__).with_name("regional_festival_indexes.json")), include_shared=True)
        changed = run(args.intake, read(args.catalog), seeds, today)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        print("Regional lineage held; previous checkpoint unchanged.")
        return 1
    print("Private regional lineage recorded." if changed else "No eligible regional private proof.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
