"""Prepare the current private genre screening queue in a pinned Git checkout.

Reuse the tested match-storage boundary. Only the dedicated screening file
may be written. The caller authenticates and serializes private checkout
access and verifies the signed archive manifest. No push, no admissions.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_match_storage as storage
from scripts import musicbrainz_batch_genre_screen as screen
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import musicbrainz_wikidata_research_batch as research
from scripts import music_publisher_registry_git as git_store

TARGET = storage.GENRE_TARGET


def run(repo, base, archive, expected_sha, *, today, mode="preview"):
    scope.require(mode in ("preview", "bootstrap", "refresh") and type(today) is dt.date)
    repo = Path(repo).resolve()
    with storage.stage("checkout_preflight"):
        storage.check_checkout(repo, base)
    with storage.stage("source_blob"):
        source = storage.committed_bytes(repo, base, storage.SOURCE)
        scope.require(source is not None)
    with storage.stage("history_blob"):
        previous = storage.committed_bytes(repo, base, TARGET)
    with storage.stage("target_preflight"):
        target = storage.check_target(repo, previous, TARGET)
    with storage.stage("history_preflight"):
        if previous is None:
            scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                            "--no-renames", "-1", "--format=%H", base,
                                            "--", TARGET).strip())
            scope.require(mode != "refresh")
            prior = None
        else:
            scope.require(mode != "bootstrap")
            prior = git_store.decode(previous)
            snapshot.validate(prior)
    with storage.stage("research_and_archive_scan"):
        checkpoint = git_store.decode(source)
        pairs = research.hints(checkpoint, today=today)
        report = screen.screen(checkpoint, today=today,
                               archive=Path(archive), expected_sha=expected_sha)
    with storage.stage("history_transition"):
        updated = snapshot.replace(prior, report, today=today,
                    input_sha=hashlib.sha256(source).hexdigest(), eligible_pairs=pairs)
        payload = git_store.encode(updated)
        scope.require(len(payload) <= storage.MAX_BYTES)
        changed = updated != prior
        metrics = snapshot.metrics(updated)
    with storage.stage("checkout_recheck"):
        storage.check_checkout(repo, base)
        storage.check_target(repo, previous, TARGET)
    if mode != "preview" and changed:
        with storage.stage("atomic_local_write"):
            storage.write_atomic(target, payload)
    return dict(metrics, mode=mode, rowsScanned=report["rowsScanned"],
                historyChanged=changed, historyWritten=mode != "preview" and changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--main-sha", required=True)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--mode", choices=("preview", "bootstrap", "refresh"), default="preview")
    args = parser.parse_args()
    try:
        report = run(args.repo, args.main_sha, args.archive, args.sha256,
                     today=dt.datetime.now(dt.timezone.utc).date(), mode=args.mode)
    except storage.StorageRefused as exc:
        raise SystemExit("Private match storage refused: " + str(exc)) from None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError,
            subprocess.SubprocessError, RecursionError):
        raise SystemExit("Private match storage refused: invalid_invocation") from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
