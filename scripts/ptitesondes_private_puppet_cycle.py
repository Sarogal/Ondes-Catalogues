"""Bounded bridge between the existing natural intake and private puppet runners.

Git checkouts restore file modes as 0644. Stage only the exact private input
and checkpoint files in isolated 0700 directories, run independent workers
with hard wall-clock limits, then atomically retain only validated checkpoints.
No provider logs, event data, credentials, patch or public writes.
"""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

import ptitesondes_private_puppet_venue_runner as venue
import ptitesondes_private_puppet_organizer_runner as organizer

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {"puppet-start-memory.json": venue.START_BYTES,
          "puppet-qualification-memory.json": venue.QUAL_BYTES}
WORKERS = (("venue", venue, 100), ("organizer", organizer, 70))
FLAGS = {"publication_ready": False, "publisher_connected": False, "public_writes": 0}
COUNTS = {
    "venue": ("puppet_venue_research_groups", "puppet_venue_groups_attempted",
              "puppet_venue_recent_private_evidence_reused", "puppet_venue_active_coordinate_conflicts"),
    "organizer": ("puppet_organizer_research_candidates", "puppet_organizer_claims_attempted",
                  "puppet_organizer_recent_private_corroborations_reused",
                  "puppet_organizer_active_historical_holds"),
}


def _read_optional(path, maximum):
    # Git restores permissions, but never trust a symlink, special file or
    # oversized file. O_NOFOLLOW also closes the lstat/open symlink race.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= maximum:
            raise ValueError("private_puppet_bridge_input_invalid")
        raw = stream.read(maximum + 1)
    if not 0 < len(raw) <= maximum:
        raise ValueError("private_puppet_bridge_input_capacity")
    return raw


def _stage(path, raw):
    if raw is not None:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)


def _worker(root, today, name, module, timeout, execute):
    files = {**INPUTS, module.FILENAME: module.MAX_BYTES}
    try:
        original = {key: _read_optional(root / key, maximum)
                    for key, maximum in files.items()}
        # No discovery memory means no useful work, and no new checkpoint.
        if any(original[key] is None for key in INPUTS):
            return {"status": "no_private_discovery_memory"}
        with tempfile.TemporaryDirectory(prefix="ptitesondes-puppet-") as directory:
            stage = Path(directory)
            for key, raw in original.items():
                _stage(stage / key, raw)
            # No intake write token or private OpenAgenda credential is passed
            # to the isolated, read-only public-provider workers.
            env = {"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONUTF8": "1"}
            completed = execute(
                [sys.executable, str(Path(module.__file__).resolve()),
                 "--private-research-root", str(stage), "--day", today.isoformat(),
                 "--limit", "1", "--execute-live"],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=timeout, check=False)
            if completed.returncode != 0:
                return {"status": "worker_failed"}
            if not isinstance(completed.stdout, bytes) or len(completed.stdout) > 16000:
                raise ValueError("invalid_private_puppet_bridge_summary")
            report = json.loads(completed.stdout)
            if not module._flags(report):
                raise ValueError("private_puppet_bridge_public_guard")
            statuses = {f"private_{name}_checkpoint_committed",
                        f"no_due_private_{name}_research",
                        f"no_private_{name}_result"}
            if report.get("status") not in statuses:
                raise ValueError("invalid_private_puppet_bridge_status")
            summary = {"status": report["status"]}
            for key in COUNTS[name]:
                value = report.get(key)
                if type(value) is not int or value < 0:
                    raise ValueError("invalid_private_puppet_bridge_counter")
                summary[key] = value
            result = _read_optional(stage / module.FILENAME, module.MAX_BYTES)
            if report["status"] == f"private_{name}_checkpoint_committed":
                if result is None or result == original[module.FILENAME]:
                    raise ValueError("private_puppet_bridge_checkpoint_missing")
                snapshot = json.loads(result)
                module._validate(snapshot, today)
                # Refuse stale commits even if another local task changed one
                # of the three exact files during this isolated research.
                if any(_read_optional(root / key, maximum) != original[key]
                       for key, maximum in files.items()):
                    return {"status": "private_inputs_changed"}
                module._write(root / module.FILENAME, snapshot, today)
            elif result != original[module.FILENAME]:
                raise ValueError("unexpected_private_puppet_bridge_checkpoint")
            return summary
    except subprocess.TimeoutExpired:
        return {"status": "worker_time_budget"}
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        return {"status": "worker_refused_private_state"}


def run_cycle(private_root, today, *, execute_live=False, execute=subprocess.run):
    if type(today) is not date or type(execute_live) is not bool or not callable(execute):
        raise ValueError("invalid_private_puppet_bridge")
    if not execute_live:
        return {"status": "dry_run_no_network_or_writes", **FLAGS}
    root = Path(private_root)
    if (root.is_symlink() or not root.is_dir() or root.resolve().is_relative_to(ROOT)):
        raise ValueError("private_puppet_bridge_root_required")
    # Workflow already serializes the whole private intake; this second lock
    # protects standalone calls in the same checkout. No lock is copied to Git.
    lock = root / ".puppet-cycle.lock"
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        summaries = {name: _worker(root, today, name, module, timeout, execute)
                     for name, module, timeout in WORKERS}
        return {"status": "private_puppet_cycle_complete", **summaries, **FLAGS}
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-research-root", required=True, type=Path)
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--execute-live", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run_cycle(args.private_research_root, args.day,
                               execute_live=args.execute_live), sort_keys=True))


if __name__ == "__main__":
    main()
