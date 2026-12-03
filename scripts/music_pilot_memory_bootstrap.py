"""Explicit initialization of the private pilot memories, without activation.

A trusted orchestrator must commit the exact three new files together or
discard the checkout. This helper never pushes, fetches artist data, admits
artists or authorizes a request. Preview is the default.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_batch_pilot_storage as batch
from scripts import music_wikidata_shared_gate_storage as shared
from scripts import music_private_single_source_registry as single

SINGLE_TARGET = "automation/concerts/intake/music-single-source-admissions.json"
TARGETS = (batch.TARGET, shared.TARGET, SINGLE_TARGET)


def single_load(repo, base, *, allow_bootstrap=False):
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    row = git_store.git(repo, "ls-tree", "-z", base, "--", SINGLE_TARGET)
    if not row:
        scope.require(allow_bootstrap is True and not git_store.git(
            repo, "log", "--first-parent", "--full-history", "--no-renames",
            "-1", "--format=%H", base, "--", SINGLE_TARGET).strip())
        raw = None
        state = single.empty()
    else:
        scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
        meta, name = row[:-1].split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        scope.require(mode == "100644" and kind == "blob"
                      and name.decode() == SINGLE_TARGET and git_store.SHA.fullmatch(oid))
        size = int(git_store.git(repo, "cat-file", "-s", oid))
        scope.require(0 < size <= match.MAX_BYTES)
        raw = git_store.git(repo, "cat-file", "blob", oid)
        scope.require(len(raw) == size)
        state = git_store.decode(raw)
    single.validate(state)
    target = repo / SINGLE_TARGET
    for part in reversed(target.parents):
        if part == repo or repo not in part.parents:
            continue
        scope.require(part.is_dir() and not part.is_symlink())
    scope.require(not target.is_symlink())
    if raw is None:
        scope.require(not target.exists())
    else:
        scope.require(target.is_file() and target.stat().st_size == len(raw)
                      and target.read_bytes() == raw)
    return state, raw


def run(repo, base, *, mode="preview"):
    scope.require(mode in ("preview", "bootstrap"))
    repo = Path(repo).resolve()
    with match.stage("bootstrap_checkout"):
        match.check_checkout(repo, base)
    with match.stage("bootstrap_batch_memory"):
        batch_state, batch_raw = batch.load(repo, base, allow_bootstrap=True)
    with match.stage("bootstrap_shared_memory"):
        shared_state, shared_raw = shared.load(repo, base, allow_bootstrap=True)
    with match.stage("bootstrap_single_memory"):
        single_state, single_raw = single_load(repo, base, allow_bootstrap=True)
    states = (batch_state, shared_state, single_state)
    raws = (batch_raw, shared_raw, single_raw)
    missing = sum(raw is None for raw in raws)
    if mode == "bootstrap":
        # No partial initialization or reset. An existing set is not rewritten.
        scope.require(missing in (0, len(TARGETS)))
        if missing:
            match.check_checkout(repo, base)
            payloads = [git_store.encode(state) for state in states]
            for path, payload in zip(TARGETS, payloads):
                match.write_atomic(repo / path, payload)
    return {"mode": mode, "initializedMemories": len(TARGETS)-missing,
            "missingMemories": missing,
            "preparedNewFiles": missing if mode == "bootstrap" else 0,
            "networkQualificationAllowed": False,
            "eventPublicationAllowed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--mode", choices=("preview", "bootstrap"), default="preview")
    args = parser.parse_args()
    try:
        report = run(args.repo, args.base, mode=args.mode)
    except match.StorageRefused as exc:
        raise SystemExit("Private pilot bootstrap refused at " + str(exc)) from None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError,
            subprocess.SubprocessError, RecursionError):
        raise SystemExit("Private pilot bootstrap refused; discard local checkout") from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
