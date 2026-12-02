"""Measure possible cross-catalogue artist matches, not festival admissions.

Festival lineups provide names, not canonical Concerts artist identities.
A unique exact name is only a discovery hint; folded collisions (including
archived identities) suppress the hint. Never infer identity, individual
genre or event publication authority from the name or festival style alone.
"""
import argparse
from collections import defaultdict
import datetime as dt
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
from scripts import music_publisher_registry_history_audit as audit
from scripts.concerts_cloud_sync import generic_publisher_genre_attested


def measure(state, current, festivals, today):
    scope.require(type(today) is dt.date and isinstance(festivals, dict)
                  and festivals.get("schema") == 1
                  and isinstance(festivals.get("festivals"), list))
    archived, _, _, revoked = registry.unpack(state)
    live = registry.indexed(current["artists"])
    # Preserve the old and new names for collision detection, without
    # recognizing an obsolete alias as an identity.
    canonical, folded = defaultdict(set), defaultdict(set)
    for row in [*archived.values(), *live.values()]:
        aid = row["id"]
        for name in [row["name"], *row.get("aliases", [])]:
            if scope.folded(name):
                folded[scope.folded(name)].add(aid)
    identities = {**archived, **live}
    for aid, row in identities.items():
        canonical[scope.exact(row["name"])].add(aid)
    eligible = audit.eligible(state, current) - revoked
    report = {"upcomingConfirmedOrAnnouncedFestivals": 0, "festivalsWithLineup": 0,
              "lineupSlots": 0, "distinctLineupNames": 0,
              "slotsWithUniqueKnownName": 0, "slotsWithPotentialPriorScope": 0,
              "slotsWithAmbiguousName": 0, "festivalsWithPotentialPriorScope": 0,
              "festivalsWithAllNamesPotentiallyCovered": 0,
              "distinctPotentiallyCoveredArtistIds": 0,
              "identityAuthenticated": False, "freshEventsValidated": 0,
              "publicationAllowed": False}
    seen, names, covered = set(), set(), set()
    for festival in festivals["festivals"]:
        scope.require(isinstance(festival, dict) and isinstance(festival.get("slug"), str)
                      and bool(festival["slug"]) and festival["slug"] not in seen)
        seen.add(festival["slug"])
        if festival.get("status") not in ("Confirmé", "Annoncé"):
            continue
        try:
            end = dt.date.fromisoformat(festival.get("endDate"))
        except (ValueError, TypeError):
            continue
        if end < today:
            continue
        report["upcomingConfirmedOrAnnouncedFestivals"] += 1
        lineup = festival.get("lineup", [])
        if lineup is None:
            continue
        scope.require(isinstance(lineup, list))
        labels = {scope.exact(n): n for n in lineup if scope.exact(n)}
        if not labels:
            continue
        report["festivalsWithLineup"] += 1
        report["lineupSlots"] += len(labels)
        hits = 0
        for key, name in labels.items():
            names.add(key)
            owners = canonical.get(key, set())
            collisions = folded.get(scope.folded(name), set())
            if len(owners) > 1 or len(collisions) > 1:
                report["slotsWithAmbiguousName"] += 1
                continue
            if len(owners) != 1 or owners != collisions:
                continue
            report["slotsWithUniqueKnownName"] += 1
            aid = next(iter(owners))
            if aid in eligible:
                hits += 1
                covered.add(aid)
        report["slotsWithPotentialPriorScope"] += hits
        report["festivalsWithPotentialPriorScope"] += bool(hits)
        report["festivalsWithAllNamesPotentiallyCovered"] += hits == len(labels)
    report["distinctLineupNames"] = len(names)
    report["distinctPotentiallyCoveredArtistIds"] = len(covered)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--main-sha", required=True)
    parser.add_argument("--today", type=dt.date.fromisoformat,
                        default=dt.datetime.now(dt.timezone.utc).date())
    args = parser.parse_args()
    base = storage.pinned_main(args.repo, args.main_sha)
    envelope = storage.prepare(args.repo, base,
                               genre_attested=generic_publisher_genre_attested)
    current = storage.read_blob(args.repo, storage.blob_at(args.repo, base, storage.CATALOGUE_PATH))
    festivals = storage.read_blob(args.repo, storage.blob_at(args.repo, base, storage.FESTIVALS_PATH))
    report = measure(envelope["registry"], current, festivals, args.today)
    report.update(sourceCommit=base, asOf=args.today.isoformat())
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
