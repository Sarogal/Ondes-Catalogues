"""Prioritize discovery hypotheses by distinct future concert dates, not proof.

An exact label may only increase scheduling priority if no other research
identity has a colliding folded label. No identity admission, event approval
or network I/O; no private names or date details are returned to public logs.
"""
from collections import defaultdict

from scripts import concert_artist_scope_contract as scope
from scripts import music_targeted_admission_plan as targeted


def by_qid(checkpoint, intake, *, today):
    if intake is None:
        return {}
    dates = targeted.blocked_dates(intake, today)
    candidates = checkpoint["research"]["wikidataCandidates"]
    owners = defaultdict(set)
    labels = {}
    for q, row in candidates.items():
        names = row.get("labels", [])
        scope.require(isinstance(names, list) and all(isinstance(n,str) for n in names))
        labels[q] = {scope.exact(n):scope.folded(n) for n in names
                     if scope.exact(n) and scope.folded(n)}
        for folded in labels[q].values():
            owners[folded].add(q)
    result = {}
    for q, names in labels.items():
        if any(row_flag is True for row_flag in (
                candidates[q].get("identifierConflict"),
                candidates[q].get("externalNameAmbiguous"),
                candidates[q].get("localNameAmbiguous"),
                candidates[q].get("identityReviewRequired"))):
            continue
        days = {d for exact, folded in names.items()
                if owners[folded] == {q} for d in dates.get(exact, ())}
        if days:
            result[q] = (len(days), min(days).toordinal())
    return result
