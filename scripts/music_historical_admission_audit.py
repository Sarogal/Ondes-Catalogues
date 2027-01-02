"""Offline inventory of historical artist references; never an admission action."""
import argparse
import datetime as dt
import json
import heapq
import subprocess
from collections import Counter, defaultdict

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import music_specialized_archive_admissions as specialized


def review_priority(by_festival, by_name, pending):
    """Rank research work by marginal distinct pending names, never approval.

    A reference already covered by an earlier *planned* festival is excluded
    from later marginal counts; these are potential review opportunities, not
    admissions or even proof that a review will succeed.
    """
    remaining = {slug: keys & pending for slug, keys in by_festival.items()}
    heap = [(-len(keys), slug) for slug, keys in remaining.items() if keys]
    heapq.heapify(heap)
    total = 0
    plan = []
    while heap:
        negative, slug = heapq.heappop(heap)
        keys = remaining[slug]
        if not keys:
            continue
        if -negative != len(keys):
            heapq.heappush(heap, (-len(keys), slug))
            continue
        total += len(keys)
        plan.append({"festival": slug, "marginalPendingReferences": len(keys),
                     "cumulativePendingReferences": total})
        for key in list(keys):
            for related in {obs[0] for obs in by_name[key]}:
                remaining[related].discard(key)
    if total != len(pending):
        raise ValueError("Incomplete historical review priority coverage")
    return plan


def audit(archive, today):
    """Compare every eligible historical observation to the editorial scope.

    Name-normalized references are not verified identities. A reference found
    in several festivals is counted once globally, even if pending in several.
    The input's existing validators exclude invalid, cancelled or held rows.
    """
    if type(today) is not dt.date or not isinstance(archive, dict):
        raise ValueError("Invalid historical audit input")
    members = editorial.membership(archive, today)
    by_name = defaultdict(set)
    labels = defaultdict(set)
    by_festival = defaultdict(set)
    directly_reviewed = defaultdict(set)
    reviewed_editions = set()
    reviewed_sources = set()
    for label, obs in seed.archive_observations(archive, today):
        key = seed.stable_name_key(label)
        labels[key].add(label)
        by_name[key].add((obs["slug"], obs["startDate"], obs["endDate"], obs["source"]))
        by_festival[obs["slug"]].add(key)
    for source in (seed.licensed_archive_observations, specialized.observations):
        for label, obs in source(archive, today):
            directly_reviewed[obs["slug"]].add(seed.stable_name_key(label))
            reviewed_editions.add((obs["slug"], obs["startDate"], obs["endDate"]))
            reviewed_sources.add((obs["slug"], obs["startDate"], obs["endDate"], obs["source"]))
    all_names = set(by_name)
    admitted = all_names & set(members)
    pending = all_names - admitted
    # Classify the strongest observed review coverage, not the artist's genre
    # or identity. A pinned source can still contain unreviewed labels.
    def reason(obs):
        if obs in reviewed_sources:
            return "source_partially_reviewed_label_not_approved"
        if obs[:3] in reviewed_editions:
            return "edition_reviewed_other_source_label_not_approved"
        if obs[0] in directly_reviewed:
            return "edition_without_review_in_reviewed_festival"
        return "festival_without_editorial_archive_review"

    reason_order = ("source_partially_reviewed_label_not_approved",
                    "edition_reviewed_other_source_label_not_approved",
                    "edition_without_review_in_reviewed_festival",
                    "festival_without_editorial_archive_review")
    diagnoses = {k: min({reason(o) for o in by_name[k]}, key=reason_order.index)
                 for k in pending}
    # Work units are exact festival/edition/source tuples; no cross-year
    # matching and no promotion by source domain or normalized-name overlap.
    work = defaultdict(set)
    for k in pending:
        for obs in by_name[k]:
            work[obs].add(k)
    rows = []
    for slug, keys in sorted(by_festival.items()):
        remaining = keys & pending
        rows.append({"festival": slug, "historicalReferences": len(keys),
                     "alreadyAdmitted": len(keys & admitted),
                     "pendingReferences": len(remaining),
                     "directlyReviewedReferences": len(directly_reviewed[slug]),
                     "exclusivePendingReferences": sum(
                         len({obs[0] for obs in by_name[k]}) == 1 for k in remaining)})
    rows.sort(key=lambda row: (-row["pendingReferences"], row["festival"]))
    return {"schema": "grossesondes.music.historical-admission-audit.v1",
            "asOf": today.isoformat(), "publicationAllowed": False,
            "admissionAllowed": False, "approvalsProposed": 0,
            "counts": {"festivals": len(rows),
                       "historicalReferences": len(all_names),
                       "historicalAdmittedReferences": len(admitted),
                       "historicalPendingReferences": len(pending),
                       "editorialReferences": len(members),
                       "editorialReferencesOutsideHistory": len(set(members) - all_names)},
            "festivals": rows,
            "pendingReasonCounts": dict(sorted(Counter(diagnoses.values()).items())),
            "editionReviewWork": [
                {"festival": slug, "startDate": start, "endDate": end,
                 "source": url, "reason": reason((slug, start, end, url)),
                 "pendingReferences": len(keys)}
                for (slug, start, end, url), keys in sorted(
                    work.items(), key=lambda item: (-len(item[1]), item[0]))],
            "reviewPriority": review_priority(by_festival, by_name, pending),
            "pending": [{"reference": k, "observedNames": sorted(labels[k]),
                         "reason": diagnoses[k],
                         "observations": [{"festival": slug, "startDate": start,
                                           "endDate": end, "source": url}
                                          for slug, start, end, url in sorted(by_name[k])]}
                        for k in sorted(pending)]}



def reconcile_private(result, research, authority):
    """Compare exact reference IDs to a pinned private snapshot.

    Read-only: potential name matches are not identity links, and a missing
    membership is not proof of an extraction error or a genre refusal.
    """
    if (not isinstance(research, dict) or not isinstance(authority, dict)
            or research.get("schema") != seed.SCHEMA
            or research.get("publicationAllowed") is not False
            or research.get("approvalsProposed") != 0
            or authority.get("schema") != "grossesondes.music.admission-authority.v1"
            or authority.get("publicationAllowed") is not False
            or authority.get("approvalsProposed") != 0
            or authority.get("asOf") != result["asOf"]):
        raise ValueError("Invalid or incompatible private audit snapshots")
    rows = research["festivalNames"]
    index = authority["nameIndex"]
    if (not isinstance(rows, dict) or not isinstance(index, dict)
            or index.get("schema") != "grossesondes.music.common-name-index.v1"
            or index.get("publicationAllowed") is not False
            or index.get("approvalsProposed") != 0
            or not isinstance(index.get("nameBuckets"), dict)):
        raise ValueError("Invalid private name index")
    buckets = index["nameBuckets"]
    admitted = {r["reference"] for refs in buckets.values() for r in refs
                if r["source"] == "festival_name"}
    historical = {r["reference"]: r["reason"] for r in result["pending"]}
    pending = []
    persisted = set()
    for ident, row in sorted(rows.items()):
        labels = row.get("observedNames")
        if (row.get("festivalNameId") != ident or row.get("publicationAllowed") is not False
                or not isinstance(labels, list) or not labels
                or any(not seed.name_key(x) or seed.stable_name_key(x) != ident for x in labels)):
            raise ValueError("Invalid private festival reference")
        if row.get("universeMembership", {}).get("status") == "included":
            persisted.add(ident)
            continue
        if ident in historical:
            reason = historical[ident]
        elif row.get("archiveObservations"):
            reason = "prior_history_not_in_current_corpus"
        elif row.get("festivalSlugs"):
            reason = "current_programme_without_historical_provenance"
        else:
            reason = "no_current_or_historical_provenance"
        pending.append({"reference": ident, "reason": reason,
                        "hasArchiveObservation": bool(row.get("archiveObservations")),
                        "hasCurrentFestival": bool(row.get("festivalSlugs")),
                        "possibleConcertIdentity": bool(row.get("possibleConcertArtistIds")),
                        "admittedNameOverlap": any(buckets.get(seed.name_key(n)) for n in labels),
                        "multipleObservedSpellings": len(set(labels)) > 1})
    return {"schema": "grossesondes.music.private-backlog-reconciliation.v1",
            "publicationAllowed": False, "admissionAllowed": False,
            "counts": {"registryReferences": len(rows), "membershipIncluded": len(persisted),
                       "authorityAdmitted": len(admitted), "pending": len(pending),
                       "includedNotInAuthority": len(persisted - admitted),
                       "authorityNotIncluded": len(admitted - persisted),
                       "historicalPendingMissingOrIncluded": len(set(historical) -
                           {row["reference"] for row in pending}),
                       "pendingReasonCounts": dict(sorted(Counter(
                           row["reason"] for row in pending).items()))},
            "pending": pending}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--as-of", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--private-research", help="Local private research snapshot (optional)")
    parser.add_argument("--private-authority", help="Local private authority projection (optional)")
    args = parser.parse_args()
    if bool(args.private_research) != bool(args.private_authority):
        parser.error("Both private snapshot paths are required together")
    base = subprocess.check_output(["git", "-C", args.repo, "rev-parse",
                                    "--verify", "--end-of-options", args.ref + "^{commit}"],
                                   text=True).strip()
    from scripts.music_targeted_admission_plan import committed_archive
    result = audit(committed_archive(args.repo, base), args.as_of)
    result["sourceCommit"] = base
    if args.private_research:
        with open(args.private_research, encoding="utf-8") as handle:
            research = json.load(handle)
        with open(args.private_authority, encoding="utf-8") as handle:
            authority = json.load(handle)
        # Existing production files wrap the research and authority objects.
        research = research.get("research", research)
        authority = authority.get("commonProfiles", {}).get("admissionAudit", authority)
        result["privateReconciliation"] = reconcile_private(result, research, authority)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
