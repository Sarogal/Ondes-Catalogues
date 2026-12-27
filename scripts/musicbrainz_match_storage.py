"""Prepare MusicBrainz match history on a trusted private Git checkout.

The caller supplies a fresh, authenticated full checkout of private main,
the archive and its independently verified signed-manifest digest, and owns
serialization. This program never fetches credentials, commits, pushes,
authenticates genres or authorizes publication. Preview is the default.
"""
import argparse
from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import subprocess

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_wikidata_research_batch as research
from scripts import musicbrainz_match_history as history

SOURCE = "automation/concerts/intake/music-encyclopedia-research.json"
TARGET = "automation/concerts/intake/musicbrainz-match-history.json"
BOOKING_ROSTER_TARGET = "automation/concerts/intake/music-necrofury-roster-research.json"
GENRE_TARGET = "automation/concerts/intake/musicbrainz-genre-screen.json"
NAME_RESEARCH = "automation/concerts/intake/wikidata-research.json"
ENCYCLOPEDIA = "automation/concerts/intake/artist-encyclopedia.json"
INTAKE_REGISTRY = "automation/concerts/intake/registry.json"
ORIGINS = {"https://github.com/Sarogal/GrossesOndes",
           "https://github.com/Sarogal/GrossesOndes.git"}
MAX_BYTES = 48_000_000


class StorageRefused(ValueError):
    """Fixed stage only; never include private paths, content or Git stderr."""


@contextmanager
def stage(name):
    try:
        yield
    except (OSError, ValueError, TypeError, KeyError, RuntimeError,
            subprocess.SubprocessError, RecursionError, UnicodeError):
        raise StorageRefused(name) from None


def check_checkout(repo, base):
    scope.require(Path(git_store.git(repo, "rev-parse", "--show-toplevel")
                       .decode().strip()).resolve() == repo)
    scope.require(git_store.git(repo, "remote", "get-url", "origin")
                  .decode().strip() in ORIGINS)
    # The remote URL is a guard against mistakes, not proof of authenticity.
    git_store.pinned_main(repo, base)
    scope.require(not git_store.git(repo, "status", "--porcelain",
                                    "--untracked-files=all").strip())


def committed_bytes(repo, base, path):
    scope.require(path in (SOURCE, TARGET, GENRE_TARGET, NAME_RESEARCH, ENCYCLOPEDIA, INTAKE_REGISTRY,
                           BOOKING_ROSTER_TARGET))
    row = git_store.git(repo, "ls-tree", "-z", base, "--", path)
    if not row:
        return None
    scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    scope.require(mode == "100644" and kind == "blob" and name.decode() == path
                  and git_store.SHA.fullmatch(oid))
    size = int(git_store.git(repo, "cat-file", "-s", oid))
    scope.require(0 < size <= MAX_BYTES)
    raw = git_store.git(repo, "cat-file", "blob", oid)
    scope.require(len(raw) == size)
    return raw


def check_target(repo, previous, path=TARGET):
    scope.require(path in (TARGET, GENRE_TARGET, BOOKING_ROSTER_TARGET))
    target = repo / path
    for part in reversed(target.parents):
        if part == repo or repo not in part.parents:
            continue
        scope.require(part.is_dir() and not part.is_symlink())
    scope.require(not target.is_symlink())
    if previous is None:
        scope.require(not target.exists())
    else:
        scope.require(target.is_file() and target.stat().st_size == len(previous)
                      and target.read_bytes() == previous)
    return target


def write_atomic(target, payload):
    scope.require(0 < len(payload) <= MAX_BYTES)
    with tempfile.NamedTemporaryFile("wb", dir=target.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            os.chmod(temp, 0o644)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)


def run(repo, base, archive, expected_sha, *, today, mode="preview"):
    scope.require(mode in ("preview", "bootstrap", "refresh") and type(today) is dt.date)
    repo = Path(repo).resolve()
    with stage("checkout_preflight"):
        check_checkout(repo, base)
    with stage("source_blob"):
        source = committed_bytes(repo, base, SOURCE)
        scope.require(source is not None)
    with stage("history_blob"):
        previous = committed_bytes(repo, base, TARGET)
    with stage("target_preflight"):
        target = check_target(repo, previous)
    with stage("history_preflight"):
        if previous is None:
            # Never silently rebuild a deleted history, even in preview.
            scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                            "--no-renames", "-1", "--format=%H", base,
                                            "--", TARGET).strip())
            scope.require(mode != "refresh")
            prior = history.empty()
        else:
            scope.require(mode != "bootstrap")
            prior = git_store.decode(previous)
            history.validate(prior)
    with stage("research_and_archive_scan"):
        report = research.reconcile(git_store.decode(source), today=today,
                                    archive=Path(archive), expected_sha=expected_sha)
    with stage("history_transition"):
        updated = history.incorporate(prior, report, today=today,
                                      input_sha=hashlib.sha256(source).hexdigest())
        payload = git_store.encode(updated)
        scope.require(len(payload) <= MAX_BYTES)
        changed = previous is None or updated != prior
    with stage("checkout_recheck"):
        # Recheck the checkout after the long scan before writing anything.
        check_checkout(repo, base)
        check_target(repo, previous)
    if mode != "preview" and changed:
        with stage("atomic_local_write"):
            write_atomic(target, payload)
    return {"mode": mode, "candidatePairs": report["candidatePairs"],
            "rowsScanned": report["rowsScanned"],
            "matchedPairsCount": len(report["matchedPairs"]),
            "mismatchedPairs": report["mismatchedPairs"],
            "unresolvedPairs": report["unresolvedPairs"],
            "historicalPairs": len(updated["history"]), "historyChanged": changed,
            "historyWritten": mode != "preview" and changed,
            "identityAuthenticated": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--main-sha", required=True)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--mode", choices=("preview", "bootstrap", "refresh"),
                        default="preview")
    args = parser.parse_args()
    try:
        report = run(args.repo, args.main_sha, args.archive, args.sha256,
                     today=dt.datetime.now(dt.timezone.utc).date(), mode=args.mode)
    except StorageRefused as exc:
        # The exception text is a fixed stage created by this module.
        raise SystemExit("Private match storage refused: " + str(exc)) from None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError,
            subprocess.SubprocessError, RecursionError):
        raise SystemExit("Private match storage refused: invalid_invocation") from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()

