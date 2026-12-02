"""Plan a private refresh before downloading the large MusicBrainz archive.

Caller supplies the digest from an independently verified signed manifest
and an authenticated private checkout. No network, writes, bootstrap,
schedule, or admission authority. Re-reading unchanged inputs does not
make an old observation artificially fresh.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_match_history as history
from scripts import musicbrainz_match_storage as storage
from scripts import musicbrainz_current_match_hints as current
from scripts import musicbrainz_wikidata_research_batch as research
from scripts import music_publisher_registry_git as git_store


def plan(memory, checkpoint, *, input_sha, archive_sha, today):
    scope.require(type(today) is dt.date and history.digest(input_sha)
                  and history.digest(archive_sha))
    history.validate(memory)
    latest = memory["latest"]
    scope.require(latest is not None)
    observed = history.day(latest["observedOn"])
    scope.require(observed <= today)
    candidates = research.hints(checkpoint, today=today)
    size = len(candidates)
    scope.require(size <= dump.MAX_TARGETS)
    changed_archive = latest["sourceSha256"] != archive_sha
    changed_input = latest["inputSha256"] != input_sha
    if not changed_input:
        scope.require(size == latest["candidatePairs"])
    as_of = history.day(checkpoint["research"]["asOf"])
    stale = (today - observed > current.MAX_OBSERVATION_AGE
             or today - as_of > current.MAX_OBSERVATION_AGE)
    if not size:
        reason = "no_eligible_candidates"
    elif today - as_of > current.MAX_OBSERVATION_AGE:
        reason = "research_stale"
    elif changed_input or changed_archive:
        reason = "new_inputs"
    else:
        reason = "unchanged_inputs"
    return {"schema": "grossesondes.music.refresh-preflight.v1",
            "refreshNeeded": reason == "new_inputs",
            "reason": reason, "candidatePairs": size,
            "historicalPairs": len(memory["history"]),
            "archiveChanged": changed_archive, "checkpointChanged": changed_input,
            "observationStale": stale, "historyWritten": False,
            "identityAuthenticated": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False}


def inspect(repo, base, expected_sha, *, today):
    repo = Path(repo).resolve()
    with storage.stage("checkout_preflight"):
        storage.check_checkout(repo, base)
    with storage.stage("source_blob"):
        source = storage.committed_bytes(repo, base, storage.SOURCE)
        scope.require(source is not None)
    with storage.stage("history_blob"):
        previous = storage.committed_bytes(repo, base, storage.TARGET)
        scope.require(previous is not None)
        storage.check_target(repo, previous)
    with storage.stage("refresh_plan"):
        result = plan(git_store.decode(previous), git_store.decode(source),
                      input_sha=hashlib.sha256(source).hexdigest(),
                      archive_sha=expected_sha, today=today)
    with storage.stage("checkout_recheck"):
        storage.check_checkout(repo, base)
        storage.check_target(repo, previous)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--main-sha", required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        result = inspect(args.repo, args.main_sha, args.sha256,
                         today=dt.datetime.now(dt.timezone.utc).date())
    except Exception:
        raise SystemExit("Private refresh preflight refused; no write") from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
