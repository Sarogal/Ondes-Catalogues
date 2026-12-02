"""Prepare the durable musical registry on a trusted Publisher checkout.

Preview never writes. Explicit bootstrap and refresh write only the registry
path; the workflow owns the publication lock and a normal fast-forward push.
No concert/festival publication decision is changed by this command.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

# Direct CLI execution must not dirty its own trusted checkout.
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as storage
from scripts import music_publisher_registry_history_audit as audit
from scripts.concerts_cloud_sync import generic_publisher_genre_attested


def write_state(repo, payload):
    """Replace only the intended file atomically on a clean trusted worktree."""
    root = Path(repo).resolve()
    target = root / storage.STATE_PATH
    for directory in (target.parent.parent, target.parent):
        scope.require(not directory.is_symlink())
        if directory.exists():
            scope.require(directory.is_dir())
    scope.require(not target.is_symlink() and (not target.exists() or target.is_file()))
    target.parent.mkdir(parents=True, exist_ok=True)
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


def require_clean(repo):
    if storage.git(repo, "status", "--porcelain", "--untracked-files=all").strip():
        raise ValueError("Registry write refused: Git working tree is not clean")


def run(repo, expected_main, mode):
    scope.require(mode in ("preview", "bootstrap", "refresh"))
    repo = Path(repo)
    base = storage.pinned_main(repo, expected_main)
    if mode != "preview":
        require_clean(repo)
    previous = storage.blob_at(repo, base, storage.STATE_PATH)
    if mode == "bootstrap":
        scope.require(previous is None)
    if mode == "refresh":
        scope.require(previous is not None)
    envelope = storage.prepare(repo, base, genre_attested=generic_publisher_genre_attested,
                               allow_bootstrap=mode in ("preview", "bootstrap"))
    current = storage.read_blob(repo, storage.blob_at(repo, base, storage.CATALOGUE_PATH))
    state = envelope["registry"]
    report = {"mode": mode, "sourceCommit": base,
              "eligibleArtists": len(audit.eligible(state, current)),
              "historicalReceipts": len(state["snapshot"]["events"]),
              "revokedEventIdsCount": len(state["revokedEventIds"]),
              "revokedArtistIdsCount": len(state["revokedArtistIds"]),
              "registryChanged": previous is None or
                  envelope != storage.read_blob(repo, previous),
              "registryWritten": False, "eventPublicationAllowed": False}
    if mode != "preview" and report["registryChanged"]:
        # Recheck the pinned checkout and working tree just before writing.
        storage.pinned_main(repo, base)
        scope.require(not storage.git(repo, "status", "--porcelain",
                                      "--untracked-files=all").strip())
        write_state(repo, storage.encode(envelope))
        report["registryWritten"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--main-sha", required=True)
    parser.add_argument("--mode", choices=("preview", "bootstrap", "refresh"),
                        default="preview")
    args = parser.parse_args()
    print(json.dumps(run(args.repo, args.main_sha, args.mode), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
