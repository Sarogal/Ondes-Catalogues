"""Private atomic farm rotation checkpoint; no schedule or publication.

The caller supplies validated DATAtourisme memory and public catalogue inputs.
Dry run is the default. Live mode returns aggregate counts only. All evidence,
including the last positive observation after a failed retry, stays private.
"""
from datetime import date
import json
import os
from pathlib import Path
import re
import tempfile

from ptitesondes_datatourisme_family_place_discovery import FLAGS
from ptitesondes_datatourisme_place_research_handoff import preview_handoff, _identity
from ptitesondes_private_teaching_farm_rotation import (
    SCHEMA as ROTATION_SCHEMA, MAX_RECORDS, MAX_BATCH, run_live_private_batch,
)

SCHEMA = "ptitesondes.private_teaching_farm_checkpoint.v1"
MAX_BYTES = 32_000_000
ROOT = Path(__file__).resolve().parents[1]
FILENAME = "teaching-farm-rotation.json"
STATUSES = {
    "map_unavailable", "map_identity_missing_or_ambiguous",
    "map_requires_other_proof", "map_postcode_missing", "postal_evidence_conflict",
    "map_website_missing_or_conflicting", "official_page_missing",
    "provider_unavailable", "claims_unconfirmed", "private_evidence_found",
}


def _flags(obj):
    return isinstance(obj, dict) and all(
        type(obj.get(k)) is type(v) and obj[k] == v for k, v in FLAGS.items())


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("invalid_farm_checkpoint_day")
    return value


def _fingerprint(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _result(row, fingerprint):
    if (not _flags(row) or row.get("status") not in STATUSES
            or any(not isinstance(row.get(k), str) or not 2 <= len(row[k]) <= 180
                   for k in ("city", "venue"))
            or not _flags(row.get("source_provenance"))
            or row["source_provenance"].get("source_fingerprint") != fingerprint):
        raise ValueError("invalid_private_farm_result")
    _day(row.get("observed_at"))
    proof = row.get("evidence")
    if row["status"] == "private_evidence_found":
        if (not _flags(proof) or proof.get("status") != "private_teaching_farm_evidence_found"
                or proof.get("category_hint_only") != "ferme-pedagogique"
                or proof.get("city") != row["city"] or proof.get("venue") != row["venue"]
                or proof.get("reviewed_at") != row["observed_at"]
                or proof.get("insee") != row["source_provenance"].get("insee_hint")):
            raise ValueError("invalid_private_farm_proof")
    elif proof is not None:
        raise ValueError("unexpected_private_farm_proof")


def _validate(snapshot):
    if (not _flags(snapshot) or snapshot.get("schema") != SCHEMA
            or type(snapshot.get("serial")) is not int or snapshot["serial"] < 1
            or not isinstance(snapshot.get("cursor"), dict)
            or not isinstance(snapshot.get("records"), dict)):
        raise ValueError("invalid_private_farm_checkpoint")
    day = _day(snapshot.get("last_day"))
    cursor, records = snapshot["cursor"], snapshot["records"]
    if (set(cursor) != {"schema", "sequence", "attempts"}
            or cursor["schema"] != ROTATION_SCHEMA
            or type(cursor["sequence"]) is not int or cursor["sequence"] < 0
            or not isinstance(cursor["attempts"], dict)
            or set(cursor["attempts"]) != set(records) or len(records) > MAX_RECORDS):
        raise ValueError("invalid_private_farm_checkpoint_cursor")
    for fp, attempt in cursor["attempts"].items():
        if (not _fingerprint(fp) or type(attempt) is not int
                or not 1 <= attempt <= cursor["sequence"]):
            raise ValueError("invalid_private_farm_checkpoint_attempt")
        entry = records[fp]
        if not isinstance(entry, dict) or set(entry) != {"latest", "last_positive"}:
            raise ValueError("invalid_private_farm_checkpoint_record")
        latest, positive = entry["latest"], entry["last_positive"]
        _result(latest, fp)
        if latest["observed_at"] > day:
            raise ValueError("future_farm_checkpoint_result")
        if positive is not None:
            _result(positive, fp)
            if (positive["status"] != "private_evidence_found"
                    or positive["observed_at"] > latest["observed_at"]):
                raise ValueError("invalid_previous_farm_proof")
        if latest["status"] == "private_evidence_found" and positive != latest:
            raise ValueError("missing_latest_farm_proof")


def _directory(path):
    if (path.is_symlink() or not path.is_dir()
            or path.resolve().is_relative_to(ROOT)
            or path.stat().st_mode & 0o077):
        raise ValueError("private_farm_directory_required")


def _read(path):
    if path.is_symlink():
        raise ValueError("private_farm_checkpoint_symlink")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("private_farm_checkpoint_permissions")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("private_farm_checkpoint_size")
    snapshot = json.loads(raw)
    _validate(snapshot)
    return snapshot


def _write(path, snapshot):
    _validate(snapshot)
    if path.is_symlink():
        raise ValueError("private_farm_checkpoint_symlink")
    payload = (json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(payload) > MAX_BYTES:
        raise ValueError("private_farm_checkpoint_capacity")
    fd, temporary = tempfile.mkstemp(prefix=".farm-rotation-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def run_private_cycle(memory, public_places, private_dir, today, *,
                      execute_live=False, rotator=run_live_private_batch, limit=3):
    """Atomic cursor+evidence commit. Failed batches leave the previous file intact."""
    if (type(today) is not date or type(execute_live) is not bool
            or type(limit) is not int or not 1 <= limit <= MAX_BATCH
            or not callable(rotator)):
        raise ValueError("invalid_private_farm_runner_input")
    directory = Path(private_dir)
    _directory(directory)
    # Validate upstream and restrict records to current, non-public identities.
    handoff = preview_handoff(memory, public_places)
    sources, identities = {}, {}
    for row in handoff["research_input_preview"]["records"]:
        source = handoff["source_provenance"][_identity(row["city"], row["venue"])]
        fp = source["source_fingerprint"]
        if fp in sources:
            raise ValueError("duplicate_private_farm_source_version")
        sources[fp] = source
        identities[fp] = (row["city"], row["venue"])
    if not execute_live:
        return {"status": "dry_run_no_network_or_writes",
                "eligible_candidates": len(sources), **FLAGS}
    path, lock = directory / FILENAME, directory / (FILENAME + ".lock")
    # Exclusive creation; interrupted processes leave a lock requiring review.
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        current = _read(path)
        day = today.isoformat()
        if current is not None and current["last_day"] > day:
            raise ValueError("private_farm_checkpoint_clock_regressed")
        previous = current["cursor"] if current else None
        cursor, report = rotator(memory, public_places, previous, today, limit=limit)
        if (not _flags(report) or report.get("schema") != ROTATION_SCHEMA
                or not _flags(report.get("summary")) or not isinstance(report.get("results"), list)
                or len(report["results"]) > limit or not isinstance(cursor, dict)
                or not isinstance(cursor.get("attempts"), dict)
                or not set(cursor["attempts"]) <= sources.keys()):
            raise ValueError("untrusted_private_farm_rotation")
        records = {fp: entry for fp, entry in (current["records"] if current else {}).items()
                   if fp in sources}
        seen = set()
        for row in report["results"]:
            if not isinstance(row, dict) or not isinstance(row.get("source_provenance"), dict):
                raise ValueError("invalid_private_farm_rotation_result")
            source = row["source_provenance"]
            fp = source.get("source_fingerprint")
            if (not _fingerprint(fp) or fp in seen or sources.get(fp) != source
                    or (row.get("city"), row.get("venue")) != identities.get(fp)
                    or row.get("observed_at") != day):
                raise ValueError("private_farm_rotation_source_mismatch")
            _result(row, fp)
            seen.add(fp)
            last = row if row["status"] == "private_evidence_found" else records.get(fp, {}).get("last_positive")
            records[fp] = {"latest": row, "last_positive": last}
        # A cursor advance without a corresponding new result is not durable.
        prior_attempts = previous["attempts"] if previous else {}
        if (set(cursor["attempts"]) != set(records)
                or {fp for fp, n in cursor["attempts"].items()
                    if prior_attempts.get(fp) != n} != seen
                or cursor.get("sequence") != (previous["sequence"] if previous else 0) + len(seen)):
            raise ValueError("private_farm_rotation_cursor_result_mismatch")
        snapshot = {"schema": SCHEMA, "serial": current["serial"] + 1 if current else 1,
                    "last_day": day, "cursor": cursor, "records": records, **FLAGS}
        _write(path, snapshot)
        return {"status": "private_checkpoint_committed", "serial": snapshot["serial"],
                "eligible_candidates": len(sources), "attempted": len(seen),
                "remembered_candidates": len(records),
                "latest_positive": sum(e["latest"]["status"] == "private_evidence_found"
                                       for e in records.values()),
                "historical_positive_only": sum(e["latest"]["status"] != "private_evidence_found"
                                                and e["last_positive"] is not None
                                                for e in records.values()), **FLAGS}
    finally:
        lock.unlink()
