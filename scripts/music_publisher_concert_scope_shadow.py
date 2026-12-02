"""Read-only rehearsal of registry reuse by the Concerts Publisher.

Use the persisted registry, catch up every intervening committed catalogue
revision in memory, and count existing multi-artist bills with separate solo
evidence. The public catalogue is a benchmark, NOT fresh official event proof.
This module is deliberately not called by validate_approval or merge.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_admission_registry as registry
from scripts import music_publisher_registry_git as storage
from scripts.concerts_cloud_sync import generic_publisher_genre_attested


def scope_for_bill(state, current, *, proposed_event_id, artist_ids,
                   independently_verified_names, genre_attested):
    """Return only artists with separate historical scope, never event authority.

    Caller must independently verify each identity and official performer name.
    No name search, inference from a co-performer, or copied genre labels.
    """
    scope.require(isinstance(artist_ids, list) and isinstance(independently_verified_names, list)
                  and 1 <= len(artist_ids) == len(independently_verified_names) <= 30
                  and all(isinstance(a, str) and a for a in artist_ids)
                  and len(set(artist_ids)) == len(artist_ids)
                  and all(scope.exact(n) for n in independently_verified_names)
                  and len(set(map(scope.folded, independently_verified_names))) == len(artist_ids))
    _, sources, _, _ = registry.unpack(state)
    by_artist = {}
    for event in sources.values():
        by_artist.setdefault(event["artistIds"][0], []).append(event["id"])
    found = []
    for aid, name in zip(artist_ids, independently_verified_names):
        for eid in sorted(by_artist.get(aid, [])):
            if eid == proposed_event_id:
                continue
            try:
                proof = registry.verify(state, current, artist_id=aid, source_event_id=eid,
                                        proposed_event_id=proposed_event_id,
                                        official_artist_names=[name],
                                        genre_attested=genre_attested)
            except ValueError:
                continue
            found.append(proof)
            break
    return {"proofs": found, "allArtistsCovered": len(found) == len(artist_ids),
            "eventPublicationAllowed": False}


def rehearse(state, current, *, genre_attested):
    artists = registry.indexed(current["artists"])
    report = {"multiArtistBills": 0, "billsWithSomePriorScope": 0,
              "billsWithAllPriorScope": 0, "performerSlots": 0,
              "performerSlotsWithPriorScope": 0, "distinctCoveredArtists": 0,
              "publicationAllowed": False, "freshEventsValidated": 0}
    covered = set()
    for event in current["events"]:
        ids = event.get("artistIds")
        if (event.get("status") != "confirmed" or not isinstance(ids, list)
                or not 2 <= len(ids) <= 30 or any(a not in artists for a in ids)):
            continue
        report["multiArtistBills"] += 1
        report["performerSlots"] += len(ids)
        result = scope_for_bill(state, current, proposed_event_id=event["id"],
                                artist_ids=ids,
                                independently_verified_names=[artists[a]["name"] for a in ids],
                                genre_attested=genre_attested)
        proofs = result["proofs"]
        report["billsWithSomePriorScope"] += bool(proofs)
        report["billsWithAllPriorScope"] += result["allArtistsCovered"]
        report["performerSlotsWithPriorScope"] += len(proofs)
        covered.update(p["artistId"] for p in proofs)
    report["distinctCoveredArtists"] = len(covered)
    return report


def audit(repo, base):
    current = storage.read_blob(repo, storage.blob_at(repo, base, storage.CATALOGUE_PATH))
    envelope = storage.prepare(repo, base, genre_attested=generic_publisher_genre_attested,
                               allow_bootstrap=False)
    report = rehearse(envelope["registry"], current,
                      genre_attested=generic_publisher_genre_attested)
    report["sourceCommit"] = base
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--main-sha", required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.repo, args.main_sha), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
