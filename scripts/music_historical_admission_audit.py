"""Offline inventory of historical artist references; never an admission action."""
import argparse
import datetime as dt
import json
import heapq
import subprocess
from collections import defaultdict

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
    for label, obs in seed.archive_observations(archive, today):
        key = seed.stable_name_key(label)
        labels[key].add(label)
        by_name[key].add((obs["slug"], obs["startDate"], obs["endDate"], obs["source"]))
        by_festival[obs["slug"]].add(key)
    for source in (seed.licensed_archive_observations, specialized.observations):
        for label, obs in source(archive, today):
            directly_reviewed[obs["slug"]].add(seed.stable_name_key(label))
    all_names = set(by_name)
    admitted = all_names & set(members)
    pending = all_names - admitted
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
            "reviewPriority": review_priority(by_festival, by_name, pending),
            "pending": [{"reference": k, "observedNames": sorted(labels[k]),
                         "observations": [{"festival": slug, "startDate": start,
                                           "endDate": end, "source": url}
                                          for slug, start, end, url in sorted(by_name[k])]}
                        for k in sorted(pending)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--as-of", required=True, type=dt.date.fromisoformat)
    args = parser.parse_args()
    base = subprocess.check_output(["git", "-C", args.repo, "rev-parse",
                                    "--verify", "--end-of-options", args.ref + "^{commit}"],
                                   text=True).strip()
    from scripts.music_targeted_admission_plan import committed_archive
    result = audit(committed_archive(args.repo, base), args.as_of)
    result["sourceCommit"] = base
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
