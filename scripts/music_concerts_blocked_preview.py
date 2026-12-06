"""Bounded aggregate rehearsal of encyclopedia proposals on committed leads.

No persistence, catalogue changes or approval export. Only the existing
first-party proposal selector and independently authenticated artist records
are used; a matching name schedules a check but grants no event authority.
"""
import datetime as dt

from automation.concerts import dynamic_osm_official_proposals as proposals
from automation.concerts import open_world_frontier as frontier
from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_authenticated_snapshot as storage
from scripts import musicbrainz_match_storage as match
from scripts import music_publisher_registry_git as git_store

MAX_CHECKS = 8


def preview(snapshot, today, *, limit=MAX_CHECKS, fetch=proposals.verified.safe_fetch):
    scope.require(isinstance(snapshot, storage.Snapshot)
                  and type(today) is dt.date and type(limit) is int
                  and 1 <= limit <= MAX_CHECKS and callable(fetch))
    snapshot.check_heads()
    catalogue = snapshot._catalogue
    approvals = snapshot.read_approvals()
    snapshot.assert_inputs(catalogue, approvals)
    raw = match.committed_bytes(snapshot.private, snapshot.private_base, match.INTAKE_REGISTRY)
    scope.require(raw is not None)
    registry = git_store.decode(raw)
    names = {scope.exact(row["name"]) for row in snapshot._single["artists"].values()
             if row["source"] == "wikidata"
             and row["genreEvidenceLicense"] == "CC0-1.0"
             and dt.date.fromisoformat(row["admittedAt"]) <= today}
    approved = {(row["event"]["officialUrl"], row["event"]["date"])
                for row in approvals["approvals"]}
    report = {"admittedWikidataNames": len(names), "eligibleCandidates": 0,
              "checkedCandidates": 0, "encyclopediaProofsVerified": 0,
              "ordinaryProofsVerified": 0, "heldCandidates": 0,
              "eventPublicationAllowed": False, "persistencePerformed": False}
    if not names:
        snapshot.check_heads()
        return report
    venues = {v["id"]: v for v in catalogue["venues"]}
    seen = set()
    eligible = []
    for row in proposals.eligible(registry, catalogue, today):
        url, date, vid, candidate = row
        key = (url, date)
        if (key in approved or key in seen or candidate.get("cancellationNotice") is True
                or candidate.get("reviewBucket") != "genre_unknown"
                or proposals.official_source.official_origin(venues[vid], url) is None
                or not names.intersection(scope.exact(n) for n in frontier.observed_artists(candidate))):
            continue
        seen.add(key)
        eligible.append(row)
    report["eligibleCandidates"] = len(eligible)
    for row in eligible[:limit]:
        snapshot.check_heads()
        report["checkedCandidates"] += 1
        try:
            approval = proposals.propose(row, catalogue, today, fetch=fetch,
                                         music_snapshot=snapshot)
        except (ValueError, KeyError, TypeError, OSError, TimeoutError):
            report["heldCandidates"] += 1
        else:
            field = ("encyclopediaProofsVerified" if
                     "encyclopediaGenreSource" in approval["officialEvidence"][0]
                     else "ordinaryProofsVerified")
            report[field] += 1
        snapshot.check_heads()
    return report


def preview_common(snapshot, today, *, limit=MAX_CHECKS, fetch=proposals.verified.safe_fetch):
    """Run the real independent verifier on the earliest common-index groups.

    The queue is only a selection hint. Preserve existing source eligibility
    and event validation, including explicit genre/identity requirements.
    Return aggregate counts only; no approval, private URL or key escapes.
    """
    from scripts import music_blocked_candidate_coverage as coverage

    scope.require(isinstance(snapshot, storage.Snapshot)
                  and type(today) is dt.date and type(limit) is int
                  and 1 <= limit <= MAX_CHECKS and callable(fetch))
    snapshot.check_heads()
    catalogue = snapshot._catalogue
    approvals = snapshot.read_approvals()
    snapshot.assert_inputs(catalogue, approvals)
    raw = match.committed_bytes(snapshot.private, snapshot.private_base, match.INTAKE_REGISTRY)
    scope.require(raw is not None)
    registry = git_store.decode(raw)
    coverage_report, groups = coverage.analyze(
        registry, snapshot.name_index(today=today), today=today, catalogue=catalogue)
    group_by_object = {}
    selected = {}
    for i, group in enumerate(groups):
        for key in group["candidateKeys"]:
            selected[key] = registry["items"][key]
            group_by_object[id(selected[key]["candidate"])] = i
    eligible = proposals.eligible({**registry, "items":selected}, catalogue, today)
    approved = {(row["event"]["officialUrl"], row["event"]["date"])
                for row in approvals["approvals"]}
    by_group = {}
    seen = set()
    for row in eligible:
        url, date, vid, candidate = row
        key = (url, date, vid)
        if (id(candidate) not in group_by_object or key in seen
                or (url, date) in approved):
            continue
        seen.add(key)
        by_group.setdefault(group_by_object[id(candidate)], []).append(row)
    report = {"coverage":coverage_report,"groupsWithEligibleSource":len(by_group),
              "checkedCandidates":0,"ordinaryProofsVerified":0,
              "encyclopediaProofsVerified":0,"heldCandidates":0,
              "eventPublicationAllowed":False,"persistencePerformed":False}
    # First check one source per group, then alternate sources only if needed.
    verified_groups = set()
    rounds = max((len(v) for v in by_group.values()), default=0)
    for round_no in range(rounds):
        for i in sorted(by_group):
            rows = by_group[i]
            if i in verified_groups or round_no >= len(rows):
                continue
            if report["checkedCandidates"] >= limit:
                snapshot.check_heads()
                return report
            snapshot.check_heads()
            report["checkedCandidates"] += 1
            try:
                approval = proposals.propose(rows[round_no], catalogue, today,
                                             fetch=fetch, music_snapshot=snapshot)
                event = approval["event"]
                scope.require((event["officialUrl"], event["date"]) not in approved)
            except (ValueError, KeyError, TypeError, OSError, TimeoutError):
                report["heldCandidates"] += 1
            else:
                field = ("encyclopediaProofsVerified" if
                         "encyclopediaGenreSource" in approval["officialEvidence"][0]
                         else "ordinaryProofsVerified")
                report[field] += 1
                verified_groups.add(i)
            snapshot.check_heads()
    snapshot.check_heads()
    return report
