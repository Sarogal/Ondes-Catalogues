"""Offline edition-scoped evidence worklist; never admission or event authority.

An exact label on two different hosts is a corroboration *candidate*, not
proof that the sources are independent, the act played, or the identity is
resolved. No requests, writes, budget reservations or workflow integration.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from urllib.parse import urlsplit

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial
from scripts import concert_artist_scope_contract as scope
from scripts import music_festival_archive_engine as engine
from scripts import music_festival_archive_nominations as bridge
from scripts import music_festival_archive_production as production
from scripts import music_publisher_registry_git as storage


SCHEMA = "grossesondes.music.archive-edition-review-preview.v1"
# Best work opportunity per distinct nominal reference; never approval.
PRIORITY = (
    "edition_snapshot_conflict", "label_requires_review", "edition_dates_missing",
    "edition_dates_conflict", "same_edition_name_missing",
    "historical_source_same_host", "distinct_host_corroboration_candidate",
    "already_editorially_admitted_reference",
)


def host(url):
    # Different hosts may share ownership or copy one another. Even if
    # different, independence remains a required editorial proof.
    return (urlsplit(url).hostname or "").removeprefix("www.").casefold()


def different_host(left, right):
    a, b = host(left), host(right)
    # Obvious aliases/subdomains of the same host are not separate evidence.
    return bool(a and b and a != b and not a.endswith("." + b) and not b.endswith("." + a))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def build(state, config, history, archive, *, today, details=True):
    """Match only current collected snapshots to exact festival/year dates.

    A year-only page may not supply edition dates. A unique date pair from
    dated archive observations is a mapping candidate, not an authenticated
    performance. Conflicts, unresolved credits and folded collisions hold.
    """
    engine.require(type(today) is date and isinstance(archive, dict))
    registry = engine.registry(config, history)
    engine.validate(state, registry, today)
    members = editorial.membership(archive, today)
    dates = defaultdict(set)
    date_sources = defaultdict(lambda: defaultdict(set))
    historical = defaultdict(lambda: defaultdict(set))
    variants = defaultdict(lambda: defaultdict(set))
    for label, obs in seed.archive_observations(archive, today):
        edition = (obs["slug"], int(obs["startDate"][:4]))
        pair = (obs["startDate"], obs["endDate"])
        dates[edition].add(pair)
        date_sources[edition][pair].add(obs["source"])
        # Exact (NFC, casefold) form is stricter than compatibility-normalized
        # registry IDs, and folded collisions never qualify as exact evidence.
        historical[edition][scope.exact(label)].add((pair, obs["source"]))
        variants[edition][scope.folded(label)].add(scope.exact(label))
    editions = defaultdict(list)
    excluded = Counter()
    for url, page in sorted(state["pages"].items()):
        obs = engine.current_snapshot(page)
        if obs is None:
            if page["snapshots"]:
                excluded["not_current_or_ambiguous_snapshot"] += 1
            continue
        adapter = registry[page["slug"]]["adapter"]
        for year, labels in engine.snapshot_editions(adapter, url, obs):
            if year is None or year >= today.year:
                excluded["not_past_edition"] += 1
                continue
            edition = (page["slug"], year)
            editions[edition].append((url, adapter, obs, labels))
            for label in labels:
                variants[edition][scope.folded(label)].add(scope.exact(label))

    work = []
    work_units = 0
    counts = Counter()
    refs = {}
    new_candidates = set()
    for edition, observations in sorted(editions.items()):
        # Multiple current pages for one edition require separate review
        # even if they agree: do not infer that either is a complete roster.
        conflict = len(observations) != 1
        pairs = sorted(dates[edition])
        for url, adapter, obs, labels in observations:
            work_units += 1
            entries = []
            for label in sorted(labels, key=lambda x: (scope.exact(x), x)):
                key, folded = scope.exact(label), scope.folded(label)
                ref = seed.stable_name_key(label)
                matches = sorted(historical[edition].get(key, set()))
                alternatives = sorted({source for pair, source in matches
                                       if len(pairs) == 1 and pair == pairs[0]
                                       and different_host(source, url)})
                if conflict:
                    status = "edition_snapshot_conflict"
                elif ref in members:
                    status = "already_editorially_admitted_reference"
                elif (not key or not folded or folded in bridge.PLACEHOLDERS
                        or bridge.AMBIGUOUS.search(label)
                        or variants[edition][folded] != {key}):
                    status = "label_requires_review"
                elif not pairs:
                    status = "edition_dates_missing"
                elif len(pairs) != 1:
                    status = "edition_dates_conflict"
                elif not matches:
                    status = "same_edition_name_missing"
                elif not alternatives:
                    status = "historical_source_same_host"
                else:
                    status = "distinct_host_corroboration_candidate"
                    new_candidates.add(ref)
                counts[status] += 1
                if ref not in refs or PRIORITY.index(status) > PRIORITY.index(refs[ref]):
                    refs[ref] = status
                if details:
                    entries.append({"reference": ref, "observedName": label, "status": status,
                        "historicalSources": alternatives,
                        "identityAuthenticated": False, "sourceIndependenceVerified": False,
                        "admissionAllowed": False, "performanceVerified": False})
            if details:
                work.append({"festival": edition[0], "editionYear": edition[1],
                             "candidateDatePairs": [list(pair) for pair in pairs],
                             "dateEvidence": [{"startDate": pair[0], "endDate": pair[1],
                                               "sources": sorted(date_sources[edition][pair])}
                                              for pair in pairs],
                             "sourceUrl": url, "reader": adapter, "observedOn": obs["observedOn"],
                             "documentSha256": obs["documentSha256"],
                             "editionNamesSha256": digest(labels),
                             "entries": entries, "admissionAllowed": False})
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "admissionAllowed": False, "eventPublicationAllowed": False,
            "publicationAllowed": False, "admissionsAdded": 0,
            "counts": {"currentEditions": len(editions), "editionSourceWorkUnits": work_units,
                       "labelOccurrences": sum(counts.values()), "distinctReferences": len(refs),
                       "occurrenceStatuses": dict(sorted(counts.items())),
                       "referenceStatuses": dict(sorted(Counter(refs.values()).items())),
                       "distinctPendingCorroborationCandidates": len(new_candidates),
                       "excluded": dict(sorted(excluded.items()))},
            "work": work}


def from_commits(public, public_base, private, private_base, *, today, details=True):
    """Read fixed blobs at explicit Git commits, never a working tree."""
    engine.require(storage.SHA.fullmatch(public_base) and storage.SHA.fullmatch(private_base))
    from scripts.music_targeted_admission_plan import committed_archive
    # This is a read-only replay; a caller-selected commit is not authority.
    source = storage.git(public, "ls-tree", "-z", public_base, "--", engine.REGISTRY)
    engine.require(source.endswith(b"\x00") and source.count(b"\x00") == 1)
    meta, name = source[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode().split()
    engine.require(mode == "100644" and kind == "blob" and name.decode() == engine.REGISTRY
                   and storage.SHA.fullmatch(oid))
    config = production.config_for_production(storage.read_blob(public, oid))
    history_oid = storage.blob_at(public, public_base, storage.FESTIVAL_HISTORY_PATH)
    engine.require(history_oid is not None)
    history = storage.read_blob(public, history_oid)
    archive = committed_archive(public, public_base)
    raw = production.read_raw(private, private_base)
    state = engine.empty() if raw is None else storage.decode(raw)
    result = build(state, config, history, archive, today=today, details=details)
    result["sourceCommit"] = public_base
    result["privateCommit"] = private_base
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-repo", required=True)
    parser.add_argument("--public-commit", required=True)
    parser.add_argument("--private-repo", required=True)
    parser.add_argument("--private-commit", required=True)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    parser.add_argument("--private-details", action="store_true",
                        help="Include private names and sources; never send to public logs")
    args = parser.parse_args()
    result = from_commits(args.public_repo, args.public_commit, args.private_repo,
                          args.private_commit, today=args.as_of, details=args.private_details)
    if not args.private_details:
        del result["work"]
        del result["privateCommit"]
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
