"""Read-only festival-to-music discovery planning, never an admission.

A lineup name is an observation, not an authenticated artist identity or
individual genre. The caller must independently verify the edition, source,
performer and musical scope before any durable admission. No network, writes,
genre transfer or event publication. Detailed observations are private.
"""
import argparse
from collections import Counter, defaultdict
import datetime as dt
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import concert_artist_scope_contract as scope
from scripts import music_festival_trust_policy as trust

SCHEMA = "grossesondes.music.festival-lineup-discovery.v1"
STATUSES = ("unknown", "known_not_accepted", "needs_identity_review",
            "ambiguous", "accepted_identity_candidate", "invalid")


def plan(catalogue, index, *, today, policy=None):
    scope.require(type(today) is dt.date and isinstance(catalogue, dict)
                  and catalogue.get("schema") == 1
                  and isinstance(catalogue.get("festivals"), list)
                  and len(catalogue["festivals"]) <= 5000)
    reviewed = trust.validate(policy) if policy is not None else {}
    observations = defaultdict(list)
    variants = defaultdict(set)
    seen = set()
    counts = Counter()
    for festival in catalogue["festivals"]:
        scope.require(isinstance(festival, dict)
                      and isinstance(festival.get("slug"), str)
                      and 0 < len(festival["slug"]) <= 250
                      and festival["slug"] not in seen)
        slug = festival["slug"]
        seen.add(slug)
        if festival.get("status") not in ("Confirmé", "Annoncé"):
            continue
        try:
            end = dt.date.fromisoformat(festival.get("endDate"))
        except (ValueError, TypeError):
            counts["invalidDate"] += 1
            continue
        if end < today:
            continue
        counts["upcomingFestivals"] += 1
        lineup = festival.get("lineup")
        if lineup is None:
            continue
        scope.require(isinstance(lineup, list) and len(lineup) <= 1000)
        if not lineup:
            continue
        counts["festivalsWithLineup"] += 1
        scope_policy = trust.classify(festival, reviewed, today=today)
        source = festival.get("source")
        # A stored link is only a provenance hint, never a fetch target.
        source = source if isinstance(source, str) and 0 < len(source) <= 4096 else None
        labels = defaultdict(set)
        for label in lineup:
            key = scope.exact(label)
            if not key:
                counts["invalidLabels"] += 1
                continue
            labels[key].add(label)
        for key, spellings in sorted(labels.items()):
            counts["lineupSlots"] += 1
            folded = scope.folded(key)
            if folded:
                variants[folded].add(key)
            observations[key].append({"festivalSlug": slug,
                "festivalEndDate": end.isoformat(), "names": sorted(spellings),
                "sourceHint": source, "festivalScopePolicy": scope_policy})
    rows = []
    for key, sightings in observations.items():
        result = index.lookup(key)
        status = result["status"]
        scope.require(status in STATUSES
                      and result["requiresIndependentEventIdentity"] is True
                      and result["eventPublicationAllowed"] is False)
        # Multiple folded spellings are NOT aliases. Keep both observations
        # and require resolution even if only one matches an existing name.
        if not scope.folded(key):
            status = "needs_identity_review"
        elif len(variants[scope.folded(key)]) > 1:
            status = "ambiguous"
        sightings.sort(key=lambda x: (x["festivalEndDate"], x["festivalSlug"]))
        rows.append({"nameKey": key, "status": status, "observations": sightings,
                     "requiresIndependentIdentity": True,
                     "requiresIndependentMusicalScope": True,
                     "admissionAllowed": False, "eventPublicationAllowed": False})
    # Prioritize unresolved names occurring in multiple editions, then nearest
    # edition. Do not rank or merge by guessed genre or folded spelling.
    rows.sort(key=lambda r: (r["status"] == "accepted_identity_candidate",
                            -len(r["observations"]),
                            r["observations"][0]["festivalEndDate"], r["nameKey"]))
    statuses = Counter(r["status"] for r in rows)
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "upcomingFestivals": counts["upcomingFestivals"],
            "festivalsWithLineup": counts["festivalsWithLineup"],
            "lineupSlots": counts["lineupSlots"], "distinctNames": len(rows),
            "invalidLabels": counts["invalidLabels"], "invalidDates": counts["invalidDate"],
            "statusCounts": {s: statuses[s] for s in STATUSES},
            "admissionAllowed": False, "eventPublicationAllowed": False,
            "observations": rows}


def run(public, public_base, private, private_base, *, today):
    # Reuse the authenticated Publisher snapshot and historical revocations.
    from scripts import music_publisher_authenticated_snapshot as snapshot
    from scripts import music_publisher_registry_git as storage
    source = snapshot.Snapshot(public, public_base, private, private_base)
    index = source.name_index(today=today)
    oid = storage.blob_at(source.public, public_base, storage.FESTIVALS_PATH)
    scope.require(oid is not None)
    catalogue = storage.read_blob(source.public, oid)
    policy_raw = storage.git(source.public, "show",
                             public_base + ":automation/music/festival-trust-policy.json")
    policy = storage.decode(policy_raw)
    report = plan(catalogue, index, today=today, policy=policy)
    report["festivalTrust"] = trust.summarize(catalogue, policy, today=today)
    source.check_heads()
    # Only aggregate counts in the CLI; no private identity data in logs.
    report.pop("observations")
    return dict(report, publicCommit=public_base)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("public-repo", "private-repo"):
        parser.add_argument("--"+name, required=True, type=Path)
    for name in ("public-base", "private-base"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--today", type=dt.date.fromisoformat,
                        default=dt.datetime.now(dt.timezone.utc).date())
    args = parser.parse_args()
    try:
        report = run(args.public_repo, args.public_base, args.private_repo,
                     args.private_base, today=args.today)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        raise SystemExit("Festival lineup audit refused; no state written") from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
