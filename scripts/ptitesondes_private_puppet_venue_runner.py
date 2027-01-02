"""Atomic private venue research history and cooldown, never event admission.

Only the live provider adapter can produce a new location observation. Stored
evidence is an audit record, never reconstructed into a sealed location proof.
No scheduled workflow is changed and the default CLI is a no-I/O dry run.
"""
import argparse
from copy import deepcopy
from datetime import date
import json
import math
import os
from pathlib import Path
import tempfile

from proof import norm, meters
from ptitesondes_immersive_period_memory import _day, REF, _source_shape
from ptitesondes_private_puppet_memory import MAX_CLAIMS, MAX_MEMORY_BYTES as START_BYTES
from ptitesondes_private_puppet_qualification_memory import MAX_MEMORY_BYTES as QUAL_BYTES
from ptitesondes_private_puppet_venue_research import (
    SCHEMA as RESEARCH_SCHEMA, FLAGS, MAX_BATCH, _group_key,
    build_venue_plan, run_live_private_batch,
)
from ptitesondes_shared_venue_location_evidence import MAX_AGE_DAYS
from ptitesondes_generic_venue_ign_corroboration import MAX_DISTANCE_M

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "ptitesondes.private_puppet_venue_checkpoint.v1"
FILENAME = "puppet-venue-research-checkpoint.json"
MAX_BYTES = 16_000_000
MAX_OBSERVATIONS = 128
SUCCESS_REFRESH_DAYS = MAX_AGE_DAYS
RETRY_DAYS = 1
POSITIVE = "independent_named_venue_address_located"
STATUSES = frozenset((POSITIVE, "municipal_authority_missing_or_ambiguous",
                      "map_unavailable_or_incomplete", "map_identity_missing_or_ambiguous",
                      "municipal_venue_page_not_uniquely_linked",
                      "municipal_address_or_ban_unconfirmed", "provider_unavailable_or_invalid"))
EVIDENCE_FIELDS = {"city", "aliases", "lat", "lng", "official", "geo_source"}


def _flags(obj):
    return type(obj) is dict and all(type(obj.get(k)) is type(v) and obj[k] == v
                                     for k, v in FLAGS.items())


def _name(value):
    return (type(value) is str and 2 <= len(value) <= 180 and bool(norm(value))
            and not any(ord(c) < 32 or ord(c) == 127 for c in value))


def _coordinate(value, maximum):
    return type(value) in (float, int) and math.isfinite(value) and -maximum <= value <= maximum


def _validate_observation(obs, city, venue, today):
    if (type(obs) is not dict or set(obs) != {"sequence", "day", "status", "evidence"}
            or type(obs["sequence"]) is not int or obs["sequence"] < 1
            or _day(obs["day"]) > today or type(obs["status"]) is not str
            or obs["status"] not in STATUSES):
        raise ValueError("invalid_private_puppet_venue_observation")
    evidence = obs["evidence"]
    if obs["status"] != POSITIVE:
        if evidence is not None:
            raise ValueError("unexpected_private_puppet_venue_evidence")
        return
    if (type(evidence) is not dict or set(evidence) != EVIDENCE_FIELDS
            or evidence["city"] != city or evidence["aliases"] != [venue]
            or not _coordinate(evidence["lat"], 90) or not _coordinate(evidence["lng"], 180)
            or not _source_shape(evidence["official"])
            or evidence["geo_source"] != "IGN/BAN verified exact housenumber"):
        raise ValueError("invalid_private_puppet_venue_evidence")


def _validate(snapshot, today):
    if (not _flags(snapshot) or set(snapshot) != {"schema", "sequence", "last_day", "records", *FLAGS}
            or snapshot["schema"] != SCHEMA or type(snapshot["sequence"]) is not int
            or snapshot["sequence"] < 0 or _day(snapshot["last_day"]) > today
            or type(snapshot["records"]) is not dict or len(snapshot["records"]) > MAX_CLAIMS):
        raise ValueError("invalid_private_puppet_venue_checkpoint")
    sequences = set()
    for key, row in snapshot["records"].items():
        if (type(key) is not str or not REF.fullmatch(key) or type(row) is not dict
                or set(row) != {"city", "venue", "observations"}
                or not _name(row["city"]) or not _name(row["venue"])
                or norm(row["city"]) == norm(row["venue"])
                or _group_key(row["city"], row["venue"]) != key
                or type(row["observations"]) is not list
                or not 1 <= len(row["observations"]) <= MAX_OBSERVATIONS):
            raise ValueError("invalid_private_puppet_venue_checkpoint_record")
        last_seq, last_day = 0, None
        for obs in row["observations"]:
            _validate_observation(obs, row["city"], row["venue"], today)
            n, day = obs["sequence"], obs["day"]
            if (n <= last_seq or n > snapshot["sequence"] or n in sequences
                    or day > snapshot["last_day"] or (last_day is not None and day <= last_day)):
                raise ValueError("invalid_private_puppet_venue_observation_order")
            sequences.add(n)
            last_seq, last_day = n, day
    if len(sequences) != snapshot["sequence"]:
        raise ValueError("private_puppet_venue_checkpoint_history_gap")


def _conflicting_location(row):
    # Compare ALL distinct historical positive coordinates; never clear a
    # disagreement merely because a later observation returns a former point.
    points = {(obs["evidence"]["lat"], obs["evidence"]["lng"])
              for obs in row["observations"] if obs["status"] == POSITIVE}
    return any(meters(a, b) > MAX_DISTANCE_M for a in points for b in points)


def _deferrals(records, groups, today):
    deferred, reused, conflicts = set(), 0, 0
    for group in groups:
        key = group["id"]
        row = records.get(key)
        if row is None:
            continue
        latest = row["observations"][-1]
        age = (today - _day(latest["day"])).days
        conflict = _conflicting_location(row)
        conflicts += int(conflict)
        if latest["status"] == POSITIVE and age < SUCCESS_REFRESH_DAYS:
            deferred.add(key)
            reused += int(not conflict)
        elif age < RETRY_DAYS:
            deferred.add(key)
    return deferred, reused, conflicts


def _read(path, maximum, *, missing=False):
    if path.is_symlink():
        raise ValueError("private_puppet_venue_input_symlink")
    if not path.exists() and missing:
        return None, None
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("private_puppet_venue_input_permissions")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if not 0 < len(raw) <= maximum:
        raise ValueError("private_puppet_venue_input_capacity")
    return json.loads(raw), raw


def _write(path, snapshot, today):
    _validate(snapshot, today)
    payload = (json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(payload) > MAX_BYTES or path.is_symlink():
        raise ValueError("private_puppet_venue_checkpoint_capacity_or_symlink")
    fd, temporary = tempfile.mkstemp(prefix=".puppet-venue-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def run_private_cycle(private_dir, today, *, execute_live=False,
                      rotator=run_live_private_batch, limit=2):
    """Atomically persist cursor and all observed geo outcomes, outside checkout.

    Rerun only due groups; historical diagnostics do not mint trusted proofs.
    No action is taken in dry mode, including file reads.
    """
    if (type(today) is not date or type(execute_live) is not bool
            or type(limit) is not int or not 1 <= limit <= MAX_BATCH or not callable(rotator)):
        raise ValueError("invalid_private_puppet_venue_runner")
    if not execute_live:
        return {"status": "dry_run_no_network_or_writes", **FLAGS}
    root = Path(private_dir)
    if (root.is_symlink() or not root.is_dir() or root.resolve().is_relative_to(ROOT)
            or root.stat().st_mode & 0o077):
        raise ValueError("private_puppet_venue_directory_required")
    path = root / FILENAME
    lock = root / (FILENAME + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        st_path, q_path = root / "puppet-start-memory.json", root / "puppet-qualification-memory.json"
        starts, st_raw = _read(st_path, START_BYTES, missing=True)
        qualification, q_raw = _read(q_path, QUAL_BYTES, missing=True)
        current, _ = _read(path, MAX_BYTES, missing=True)
        if current is None:
            current = {"schema": SCHEMA, "sequence": 0, "last_day": today.isoformat(),
                       "records": {}, **FLAGS}
        _validate(current, today)
        records = deepcopy(current["records"])
        groups, counts = build_venue_plan(starts, qualification, today)
        indexed = {g["id"]: g for g in groups}
        deferred, reused, conflicts = _deferrals(records, groups, today)
        summary = {**counts, "puppet_venue_groups_deferred": len(deferred),
                   "puppet_venue_recent_private_evidence_reused": reused,
                   "puppet_venue_active_coordinate_conflicts": conflicts,
                   "puppet_venue_groups_attempted": 0, **FLAGS}
        if len(deferred) == len(indexed):
            return {"status": "no_due_private_venue_research", **summary}
        previous = {"schema": RESEARCH_SCHEMA, "sequence": current["sequence"],
                    "attempts": {k: row["observations"][-1]["sequence"]
                                 for k, row in records.items()}}
        cursor, report = rotator(starts, qualification, previous, today, limit=limit,
                                 deferred_group_ids=deferred)
        if (not _flags(report) or report.get("schema") != RESEARCH_SCHEMA
                or not _flags(report.get("summary")) or type(report.get("private_results")) is not list
                or len(report["private_results"]) > limit or type(cursor) is not dict
                or set(cursor) != {"schema", "sequence", "attempts"}
                or cursor["schema"] != RESEARCH_SCHEMA or type(cursor["attempts"]) is not dict
                or type(cursor["sequence"]) is not int or not set(cursor["attempts"]) <= set(indexed)
                or any(type(n) is not int for n in cursor["attempts"].values())):
            raise ValueError("untrusted_private_puppet_venue_rotation")
        seen = set()
        seq = current["sequence"]
        for result in report["private_results"]:
            if (not _flags(result) or set(result) != {
                    "group_id", "city", "venue", "claim_ids", "day", "status",
                    "private_named_venue_evidence", *FLAGS}):
                raise ValueError("invalid_private_puppet_venue_result")
            key = result["group_id"]
            if (type(key) is not str or key not in indexed or key in seen or key in deferred):
                raise ValueError("private_puppet_venue_unplanned_result")
            group = indexed[key]
            if ((result["city"], result["venue"]) != (group["city"], group["venue"])
                    or result["claim_ids"] != group["claim_ids"] or result["day"] != today.isoformat()):
                raise ValueError("private_puppet_venue_group_mismatch")
            seq += 1
            if key not in records:
                if len(records) >= MAX_CLAIMS:
                    raise ValueError("private_puppet_venue_capacity_requires_partition")
                records[key] = {"city": result["city"], "venue": result["venue"], "observations": []}
            row = records[key]
            # Exact normalized identity remains the key; preserve the new
            # spelling only when identical to the already stored identity.
            evidence = deepcopy(result["private_named_venue_evidence"])
            if evidence is not None and type(evidence) is dict:
                if evidence.get("city") != result["city"] or evidence.get("aliases") != [result["venue"]]:
                    raise ValueError("private_puppet_venue_result_evidence_mismatch")
                evidence["city"], evidence["aliases"] = row["city"], [row["venue"]]
            observation = {"sequence": seq, "day": result["day"], "status": result["status"],
                           "evidence": evidence}
            _validate_observation(observation, row["city"], row["venue"], today)
            if len(row["observations"]) >= MAX_OBSERVATIONS:
                raise ValueError("private_puppet_venue_history_requires_partition")
            row["observations"].append(observation)
            seen.add(key)
        expected = {key: records[key]["observations"][-1]["sequence"]
                    for key in indexed if key in records}
        if cursor["sequence"] != seq or cursor["attempts"] != expected:
            raise ValueError("private_puppet_venue_cursor_result_mismatch")
        if not seen:
            return {"status": "no_private_venue_result", **summary}
        # A concurrent discovery update may add a hold or remove a lead.
        # Discard this batch rather than commit against a changed input.
        if (_read(st_path, START_BYTES, missing=True)[1] != st_raw
                or _read(q_path, QUAL_BYTES, missing=True)[1] != q_raw):
            raise ValueError("private_puppet_venue_memories_changed_during_research")
        snapshot = {"schema": SCHEMA, "sequence": seq, "last_day": today.isoformat(),
                    "records": records, **FLAGS}
        _write(path, snapshot, today)
        _, _, conflicts_after = _deferrals(records, groups, today)
        return {"status": "private_venue_checkpoint_committed", **summary,
                "puppet_venue_groups_attempted": len(seen),
                "puppet_venue_active_coordinate_conflicts": conflicts_after,
                "puppet_venue_remembered_groups": len(records)}
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-research-root", required=True, type=Path)
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--execute-live", action="store_true")
    args = parser.parse_args()
    summary = run_private_cycle(args.private_research_root, args.day,
                                execute_live=args.execute_live, limit=args.limit)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
