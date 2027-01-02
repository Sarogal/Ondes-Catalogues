"""One private discovery+qualification pilot, with atomic combined output.

No automatic schedule, public writes or implicit network. The production-facing
caller must persist the resulting bundle to its private branch (never Pages).
A fresh temporary working directory isolates each attempt and abandoned locks.
"""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import tempfile

from ptitesondes_datatourisme_family_place_discovery import FLAGS, scan, fetch_page
from ptitesondes_datatourisme_family_place_memory import (
    KEY_ENV, initial_state, validate_state, advance, MAX_STATE_BYTES,
)
from ptitesondes_datatourisme_place_research_handoff import preview_handoff
from ptitesondes_private_teaching_farm_runner import (
    FILENAME, MAX_BYTES, ROOT, _validate, _flags, _write, run_private_cycle,
)
from ptitesondes_private_teaching_farm_rotation import run_live_private_batch

SCHEMA = "ptitesondes.private_teaching_farm_pilot.v1"
MAX_BUNDLE = MAX_BYTES + MAX_STATE_BYTES + 100_000
MAX_PUBLIC = 16_000_000


def _load(path, cap):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid_farm_pilot_input")
    with path.open("rb") as stream:
        raw = stream.read(cap + 1)
    if not 0 < len(raw) <= cap:
        raise ValueError("farm_pilot_input_size")
    return json.loads(raw)


def _encode(obj, cap):
    data = (json.dumps(obj, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode()
    if len(data) > cap:
        raise ValueError("farm_pilot_capacity")
    return data


def _bundle(previous):
    if previous is None:
        return initial_state(), None
    if (not _flags(previous) or previous.get("schema") != SCHEMA
            or set(previous) != {"schema", "memory", "checkpoint", *FLAGS}):
        raise ValueError("invalid_farm_pilot_bundle")
    memory, checkpoint = previous["memory"], previous["checkpoint"]
    validate_state(memory)
    _validate(checkpoint)
    if (memory["sequence"] != checkpoint["serial"]
            or memory["last_observed_day"] != checkpoint["last_day"]):
        raise ValueError("farm_pilot_bundle_revision_mismatch")
    # Enforce both component capacities independently.
    _encode(memory, MAX_STATE_BYTES)
    _encode(checkpoint, MAX_BYTES)
    return memory, checkpoint


def pilot(previous, public_places, today, *, execute_live=False,
          fetch=None, rotator=run_live_private_batch):
    """Return (new bundle or None, anonymous summary); no caller input mutation."""
    if type(today) is not date or type(execute_live) is not bool:
        raise ValueError("invalid_farm_pilot_mode")
    memory, checkpoint = _bundle(previous)
    if memory["last_observed_day"] and today.isoformat() < memory["last_observed_day"]:
        raise ValueError("farm_pilot_clock_regressed")
    handoff = preview_handoff(memory, public_places)
    if not execute_live:
        return None, {"status": "dry_run_no_network_or_writes",
                      "identities_stored": len(memory["records"]),
                      "eligible_candidates": len(handoff["source_provenance"]), **FLAGS}
    if not callable(fetch) or not callable(rotator):
        raise ValueError("farm_pilot_provider_required")
    # Two requests maximum, allowing recovery of a demonstrably obsolete cursor.
    batch = scan(memory["next_page"], fetch=fetch, budget=2)
    updated, discovery = advance(memory, batch, today.isoformat())
    _encode(updated, MAX_STATE_BYTES)
    # Temporary working files are NOT authoritative. A failed later stage
    # discards all output; the next job restores the last combined checkpoint.
    with tempfile.TemporaryDirectory(prefix="private-farm-pilot-") as directory:
        path = Path(directory) / FILENAME
        if checkpoint is not None:
            _write(path, checkpoint)
        qualification = run_private_cycle(updated, public_places, directory, today,
                                         execute_live=True, rotator=rotator, limit=3)
        new_checkpoint = _load(path, MAX_BYTES)
    result = {"schema": SCHEMA, "memory": updated, "checkpoint": new_checkpoint, **FLAGS}
    _bundle(result)
    _encode(result, MAX_BUNDLE)
    return result, {"status": "private_pilot_complete",
                    "discovery": discovery, "qualification": qualification, **FLAGS}


def write_bundle(path, bundle):
    """Atomic replacement of a private staging file, not a public catalogue."""
    path = Path(path)
    if (path.is_symlink() or not path.parent.is_dir()
            or path.parent.is_symlink() or path.parent.resolve().is_relative_to(ROOT)
            or path.parent.stat().st_mode & 0o077):
        raise ValueError("farm_pilot_private_output_required")
    _bundle(bundle)
    data = _encode(bundle, MAX_BUNDLE)
    fd, name = tempfile.mkstemp(prefix=".farm-pilot-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--previous", type=Path)
    source.add_argument("--bootstrap", action="store_true")
    parser.add_argument("--public-places", type=Path, required=True)
    parser.add_argument("--date", required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--confirmation", choices=["execute-private-farm-pilot"])
    args = parser.parse_args()
    live = args.confirmation is not None
    try:
        if live != (args.output is not None):
            raise ValueError("farm_pilot_output_confirmation_mismatch")
        if live and not os.environ.get(KEY_ENV):
            raise ValueError("farm_pilot_key_unavailable")
        if live and args.previous and args.previous.resolve() == args.output.resolve():
            raise ValueError("farm_pilot_distinct_input_output_required")
        previous = _load(args.previous, MAX_BUNDLE) if args.previous else None
        if args.previous and previous is None:
            raise ValueError("farm_pilot_explicit_bootstrap_required")
        public_places = _load(args.public_places, MAX_PUBLIC)
        if live and (args.output.is_symlink() or not args.output.parent.is_dir()
                     or args.output.parent.is_symlink()
                     or args.output.parent.resolve().is_relative_to(ROOT)
                     or args.output.parent.stat().st_mode & 0o077):
            raise ValueError("farm_pilot_private_output_required")
        bundle, summary = pilot(previous, public_places, date.fromisoformat(args.date),
                                execute_live=live,
                                fetch=lambda page: fetch_page(page, os.environ[KEY_ENV]))
        if live:
            write_bundle(args.output, bundle)
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        parser.exit(1, "private_farm_pilot_failed_no_bundle\n")
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
