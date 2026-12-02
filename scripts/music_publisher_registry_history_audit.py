"""Read-only rehearsal of historical musical admissions on pinned main.

No network queries, private approvals, writes or authority to publish events.
Only aggregate diagnostics are emitted. Run on a clean trusted main worktree
with the proposed verifier loaded from a separate checkout.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import music_publisher_registry_git as storage
from scripts import music_publisher_admission_registry as registry
from scripts.concerts_cloud_sync import generic_publisher_genre_attested


def eligible(state, current):
    artists = {a["id"]: a for a in state["snapshot"]["artists"]}
    current_names = {a["id"]: a["name"] for a in current["artists"]}
    accepted = set()
    for event in state["snapshot"]["events"]:
        aid = event["artistIds"][0]
        if aid in accepted:
            continue
        try:
            registry.verify(
                state, current, artist_id=aid, source_event_id=event["id"],
                proposed_event_id="history-audit-not-a-proposal",
                official_artist_names=[current_names.get(aid, artists[aid]["name"])],
                genre_attested=generic_publisher_genre_attested)
        except ValueError:
            continue
        accepted.add(aid)
    return accepted


def audit(repo, main_sha):
    base = storage.pinned_main(repo, main_sha)
    current = storage.read_blob(repo, storage.blob_at(repo, base, storage.CATALOGUE_PATH))
    # Reconstruct in memory independently of any existing registry file.
    commits = storage.catalogue_history(repo, base)
    history = registry.empty()
    # Report the location of a malformed historical revision without printing
    # catalogue contents or claiming successful completion.
    for index, commit in enumerate(commits, 1):
        try:
            history = storage.replay(repo, history, [commit],
                                     genre_attested=generic_publisher_genre_attested)
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"History replay held at revision {index}/{len(commits)} ({commit})") from None
    latest = registry.advance(registry.empty(), current,
                              genre_attested=generic_publisher_genre_attested)
    historical_ids = eligible(history, current)
    latest_ids = eligible(latest, current)
    return {"sourceCommit": base, "catalogueRevisions": len(commits),
            "currentEvents": len(current["events"]), "currentArtists": len(current["artists"]),
            "currentOnlyReceipts": len(latest["snapshot"]["events"]),
            "currentOnlyEligibleArtists": len(latest_ids),
            "historicalReceipts": len(history["snapshot"]["events"]),
            "historicallyEligibleArtists": len(historical_ids),
            "additionalHistoricalArtists": len(historical_ids - latest_ids),
            "currentOnlyArtistsHeldByHistory": len(latest_ids - historical_ids),
            "revokedEventIdsCount": len(history["revokedEventIds"]),
            "revokedArtistIdsCount": len(history["revokedArtistIds"]),
            "eventPublicationAllowed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--main-sha", required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.repo, args.main_sha), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
