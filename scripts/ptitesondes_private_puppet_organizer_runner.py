"""Private atomic history for municipal organizer corroboration, not admission.

Explicit live opt-in; no I/O by default. A positive diagnostic never overrides
an adverse observation, contradiction, or subsequent missing corroboration.
"""
import argparse
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import tempfile

from proof import norm
from ptitesondes_immersive_period_memory import _day, REF
from ptitesondes_private_puppet_memory import (
    MAX_CLAIMS, MAX_MEMORY_BYTES as START_BYTES, _identity, _validate_start,
)
from ptitesondes_private_puppet_qualification_memory import (
    MAX_MEMORY_BYTES as QUAL_BYTES, IDENTITY_FIELDS, _text_claim,
)
from ptitesondes_private_puppet_organizer_research import (
    SCHEMA as RESEARCH_SCHEMA, FLAGS, MAX_BATCH, _separate_hosts, _safe_url,
    build_organizer_plan, run_live_private_batch,
)
from ptitesondes_private_puppet_venue_runner import _read

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "ptitesondes.private_puppet_organizer_checkpoint.v1"
FILENAME = "puppet-organizer-research-checkpoint.json"
MAX_BYTES = 16_000_000
MAX_OBSERVATIONS = 128
REFRESH_DAYS = 7
POSITIVE = "municipal_organizer_claim_corroborated_private"
BLOCKING = frozenset(("municipal_adverse_status_requires_review",
                      "municipal_exact_session_identity_conflict",
                      "municipal_explicit_identity_conflict"))
STATUSES = BLOCKING | {POSITIVE, "municipal_authority_missing_or_ambiguous",
    "same_municipal_source", "municipal_redirect_untrusted_or_not_separate",
    "original_source_link_missing", "municipal_exact_session_missing_or_ambiguous",
    "municipal_explicit_role_or_identity_not_matched", "provider_unavailable_or_invalid"}
CANDIDATE_FIELDS = {"id", "source_url", "municipal_url", "title_hint", "start", *IDENTITY_FIELDS}
EVIDENCE_FIELDS = CANDIDATE_FIELDS - {"id"}


def _flags(obj):
    return type(obj) is dict and all(type(obj.get(k)) is type(v) and obj[k] == v
                                     for k, v in FLAGS.items())


def _validate_candidate(candidate, key):
    if (type(candidate) is not dict or set(candidate) != CANDIDATE_FIELDS
            or candidate["id"] != key or not _safe_url(candidate["source_url"])
            or not _safe_url(candidate["municipal_url"])
            or not _separate_hosts(candidate["source_url"], candidate["municipal_url"])
            or not all(_text_claim(candidate[k]) for k in ("title_hint", *IDENTITY_FIELDS))):
        raise ValueError("invalid_private_puppet_organizer_candidate")
    start = _validate_start(candidate["start"])
    if _identity(candidate["source_url"], candidate, candidate["start"]) != key:
        raise ValueError("private_puppet_organizer_identity_mismatch")
    return start


def _validate_observation(obs, key, today):
    if (type(obs) is not dict or set(obs) != {"sequence", "day", "status", "candidate", "evidence"}
            or type(obs["sequence"]) is not int or obs["sequence"] < 1
            or _day(obs["day"]) > today or type(obs["status"]) is not str
            or obs["status"] not in STATUSES):
        raise ValueError("invalid_private_puppet_organizer_observation")
    c = obs["candidate"]
    if _validate_candidate(c, key) < _day(obs["day"]):
        raise ValueError("expired_private_puppet_organizer_observation")
    e = obs["evidence"]
    if obs["status"] != POSITIVE:
        if e is not None:
            raise ValueError("unexpected_private_puppet_organizer_evidence")
        return
    if (type(e) is not dict or set(e) != EVIDENCE_FIELDS
            or e["source_url"] != c["source_url"] or e["title_hint"] != c["title_hint"]
            or e["start"] != c["start"] or not _safe_url(e["municipal_url"])
            or not _separate_hosts(e["source_url"], e["municipal_url"])
            or not all(_text_claim(e[k]) and norm(e[k]) == norm(c[k]) for k in IDENTITY_FIELDS)):
        raise ValueError("private_puppet_organizer_evidence_mismatch")


def _validate(snapshot, today):
    if (not _flags(snapshot) or set(snapshot) != {"schema", "sequence", "last_day", "records", *FLAGS}
            or snapshot["schema"] != SCHEMA or type(snapshot["sequence"]) is not int
            or snapshot["sequence"] < 0 or _day(snapshot["last_day"]) > today
            or type(snapshot["records"]) is not dict or len(snapshot["records"]) > MAX_CLAIMS):
        raise ValueError("invalid_private_puppet_organizer_checkpoint")
    sequences = set()
    for key, observations in snapshot["records"].items():
        if (type(key) is not str or not REF.fullmatch(key) or type(observations) is not list
                or not 1 <= len(observations) <= MAX_OBSERVATIONS):
            raise ValueError("invalid_private_puppet_organizer_history")
        last_seq, last_day = 0, ""
        for obs in observations:
            _validate_observation(obs, key, today)
            n, day = obs["sequence"], obs["day"]
            if (n <= last_seq or n > snapshot["sequence"] or n in sequences
                    or day > snapshot["last_day"] or day <= last_day):
                raise ValueError("invalid_private_puppet_organizer_history_order")
            sequences.add(n)
            last_seq, last_day = n, day
    if len(sequences) != snapshot["sequence"]:
        raise ValueError("private_puppet_organizer_history_gap")


def _binding(c):
    return tuple(norm(c[k]) for k in IDENTITY_FIELDS)


def _held(observations, candidate=None):
    if any(obs["status"] in BLOCKING for obs in observations):
        return True
    variants = {_binding(obs["candidate"]) for obs in observations}
    if candidate is not None:
        variants.add(_binding(candidate))
    return len(variants) > 1


def _deferrals(records, indexed, today):
    deferred, reused, held = set(), 0, 0
    # Count unresolved adverse history even when the current source plan loses
    # the candidate; an expired show no longer needs operational review.
    for key, history in records.items():
        candidate = indexed.get(key)
        if _day(history[-1]["candidate"]["start"]["date"]) < today:
            continue
        blocking = _held(history, candidate)
        held += int(blocking)
        if candidate is None:
            continue
        latest = history[-1]
        age = (today - _day(latest["day"])).days
        # A failed/missing refresh invalidates reuse, not old audit history.
        # Recheck on the day of the advertised session even within seven days.
        same_reference = candidate["municipal_url"] == latest["candidate"]["municipal_url"]
        fresh = (latest["status"] == POSITIVE and same_reference and age < REFRESH_DAYS
                 and (candidate["start"]["date"] != today.isoformat() or age == 0))
        if age == 0 or fresh:
            deferred.add(key)
            reused += int(fresh and not blocking)
    return deferred, reused, held


def _write(path, snapshot, today):
    _validate(snapshot, today)
    raw = (json.dumps(snapshot, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(raw) > MAX_BYTES or path.is_symlink():
        raise ValueError("private_puppet_organizer_checkpoint_capacity_or_symlink")
    fd, temporary = tempfile.mkstemp(prefix=".puppet-organizer-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def run_private_cycle(private_dir, today, *, execute_live=False,
                      rotator=run_live_private_batch, limit=2):
    if (type(today) is not date or type(execute_live) is not bool
            or type(limit) is not int or not 1 <= limit <= MAX_BATCH or not callable(rotator)):
        raise ValueError("invalid_private_puppet_organizer_runner")
    if not execute_live:
        return {"status": "dry_run_no_network_or_writes", **FLAGS}
    root = Path(private_dir)
    if (root.is_symlink() or not root.is_dir() or root.resolve().is_relative_to(ROOT)
            or root.stat().st_mode & 0o077):
        raise ValueError("private_puppet_organizer_directory_required")
    path = root / FILENAME
    lock = root / (FILENAME + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        st_path, q_path = root / "puppet-start-memory.json", root / "puppet-qualification-memory.json"
        starts, st_raw = _read(st_path, START_BYTES, missing=True)
        qualification, q_raw = _read(q_path, QUAL_BYTES, missing=True)
        current, previous_raw = _read(path, MAX_BYTES, missing=True)
        if current is None:
            current = {"schema": SCHEMA, "sequence": 0, "last_day": today.isoformat(),
                       "records": {}, **FLAGS}
        _validate(current, today)
        records = deepcopy(current["records"])
        candidates, counts = build_organizer_plan(starts, qualification, today)
        indexed = {c["id"]: c for c in candidates}
        deferred, reused, held = _deferrals(records, indexed, today)
        summary = {**counts, "puppet_organizer_claims_deferred": len(deferred),
                   "puppet_organizer_recent_private_corroborations_reused": reused,
                   "puppet_organizer_active_historical_holds": held,
                   "puppet_organizer_claims_attempted": 0, **FLAGS}
        if len(deferred) == len(indexed):
            return {"status": "no_due_private_organizer_research", **summary}
        previous = {"schema": RESEARCH_SCHEMA, "sequence": current["sequence"],
                    "attempts": {k: h[-1]["sequence"] for k, h in records.items()}}
        cursor, report = rotator(starts, qualification, previous, today, limit=limit,
                                 deferred_claim_ids=deferred)
        if (not _flags(report) or report.get("schema") != RESEARCH_SCHEMA
                or not _flags(report.get("summary")) or type(report.get("private_results")) is not list
                or len(report["private_results"]) > limit or type(cursor) is not dict
                or set(cursor) != {"schema", "sequence", "attempts"}
                or cursor["schema"] != RESEARCH_SCHEMA or type(cursor["sequence"]) is not int
                or type(cursor["attempts"]) is not dict
                or any(type(n) is not int for n in cursor["attempts"].values())):
            raise ValueError("untrusted_private_puppet_organizer_rotation")
        seen, seq = set(), current["sequence"]
        for result in report["private_results"]:
            if (not _flags(result) or set(result) != {
                    "claim_id", "day", "status", "private_organizer_corroboration", *FLAGS}):
                raise ValueError("invalid_private_puppet_organizer_result")
            key = result["claim_id"]
            if (type(key) is not str or key not in indexed or key in seen or key in deferred
                    or result["day"] != today.isoformat()):
                raise ValueError("private_puppet_organizer_unplanned_result")
            seq += 1
            observation = {"sequence": seq, "day": result["day"], "status": result["status"],
                           "candidate": deepcopy(indexed[key]),
                           "evidence": deepcopy(result["private_organizer_corroboration"])}
            _validate_observation(observation, key, today)
            history = records.setdefault(key, [])
            if len(records) > MAX_CLAIMS or len(history) >= MAX_OBSERVATIONS:
                raise ValueError("private_puppet_organizer_history_requires_partition")
            history.append(observation)
            seen.add(key)
        expected = {key: records[key][-1]["sequence"] for key in indexed if key in records}
        if cursor["sequence"] != seq or cursor["attempts"] != expected:
            raise ValueError("private_puppet_organizer_cursor_result_mismatch")
        if not seen:
            return {"status": "no_private_organizer_result", **summary}
        if (_read(st_path, START_BYTES, missing=True)[1] != st_raw
                or _read(q_path, QUAL_BYTES, missing=True)[1] != q_raw
                or _read(path, MAX_BYTES, missing=True)[1] != previous_raw):
            raise ValueError("private_puppet_organizer_memories_changed_during_research")
        snapshot = {"schema": SCHEMA, "sequence": seq, "last_day": today.isoformat(),
                    "records": records, **FLAGS}
        _write(path, snapshot, today)
        _, _, held_after = _deferrals(records, indexed, today)
        return {"status": "private_organizer_checkpoint_committed", **summary,
                "puppet_organizer_claims_attempted": len(seen),
                "puppet_organizer_active_historical_holds": held_after,
                "puppet_organizer_remembered_claims": len(records)}
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-research-root", required=True, type=Path)
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--execute-live", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run_private_cycle(args.private_research_root, args.day,
                                      execute_live=args.execute_live, limit=args.limit), sort_keys=True))


if __name__ == "__main__":
    main()
