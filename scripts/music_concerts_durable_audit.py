"""Read-only rehearsal of real blocked concerts; aggregate output only."""
import argparse
from collections import Counter
import datetime as dt
import json
from zoneinfo import ZoneInfo

from scripts import concert_artist_scope_contract as scope
from scripts import music_durable_event_preview as shadow
from scripts import music_blocked_candidate_coverage as coverage
from scripts import musicbrainz_match_storage as match
from scripts import music_publisher_registry_git as git_store

MAX_CHECKS = 8
STATUSES = ("ordinary_genre", "durable_directory_identity", "durable_exact_name",
            "durable_generic_scope", "openagenda_name_match_only",
            "archive_name_match_only", "editorial_name_match_only", "held")
ELIGIBILITY_REASONS = ("malformed_candidate", "not_pending_review", "invalid_observation_stability", "unsafe_discovery_flags", "possible_duplicate", "other_review_bucket", "not_official_source_claim", "invalid_date", "past_event", "not_individual_first_party_url", "no_unique_published_venue", "insufficient_stability", "already_published")


def run(snapshot, today, *, limit=MAX_CHECKS, fetch=shadow.verified.safe_fetch,
        observe_stage=lambda _: None):
    scope.require(isinstance(snapshot,shadow.storage.Snapshot) and type(today) is dt.date
                  and type(limit) is int and 1<=limit<=MAX_CHECKS and callable(fetch))
    observe_stage("snapshot_heads")
    snapshot.check_heads()
    catalogue=snapshot._catalogue
    observe_stage("approvals")
    approvals=snapshot.read_approvals()
    snapshot.assert_inputs(catalogue,approvals)
    observe_stage("intake_registry")
    raw=match.committed_bytes(snapshot.private,snapshot.private_base,match.INTAKE_REGISTRY)
    scope.require(raw is not None)
    registry=git_store.decode(raw)
    observe_stage("name_index")
    index=snapshot.name_index(today=today)
    observe_stage("coverage")
    metrics,groups=coverage.analyze(registry,index,today=today,catalogue=catalogue)
    observe_stage("eligible_sources")
    selected={}
    by_object={}
    for i,group in enumerate(groups):
        for key in group["candidateKeys"]:
            selected[key]=registry["items"][key]
            by_object[id(selected[key]["candidate"])]=i
    approved={(a["event"]["officialUrl"],a["event"]["date"]) for a in approvals["approvals"]}
    eligibility=Counter()
    rows=shadow.proposals.eligible({**registry,"items":selected},catalogue,today,
                                   diagnostics=eligibility)
    scope.require(set(eligibility)<=set(ELIGIBILITY_REASONS))
    by_group={}
    seen=set()
    for row in rows:
        url,date,vid,candidate=row
        key=(url,date,vid)
        if id(candidate) not in by_object or key in seen or (url,date) in approved:
            continue
        seen.add(key)
        by_group.setdefault(by_object[id(candidate)],[]).append(row)
    observe_stage("official_checks")
    outcomes=dict.fromkeys(STATUSES,0)
    held_reasons=dict.fromkeys(shadow.CHECK_STAGES,0)
    done=set()
    for round_no in range(max((len(v) for v in by_group.values()),default=0)):
        for i in sorted(by_group):
            if sum(outcomes.values())>=limit:
                break
            if i in done or round_no>=len(by_group[i]):
                continue
            snapshot.check_heads()
            stage="snapshot_heads"
            def observe_check(value):
                nonlocal stage
                scope.require(value in held_reasons)
                stage=value
            try:
                status=shadow.check(by_group[i][round_no],snapshot,today,fetch=fetch,
                                    observe_stage=observe_check)
                scope.require(status in STATUSES[:-1])
            except (ValueError,TypeError,KeyError,OSError,TimeoutError):
                status="held"
                held_reasons[stage]+=1
            else:
                done.add(i)
            snapshot.check_heads()
            outcomes[status]+=1
        if sum(outcomes.values())>=limit:
            break
    observe_stage("final_heads")
    snapshot.check_heads()
    return {"coverage":metrics,"groupsWithEligibleSource":len(by_group),
            "checkedCandidates":sum(outcomes.values()),"outcomes":outcomes,
            "eligibilityReasons":{k:eligibility[k] for k in ELIGIBILITY_REASONS},
            "heldReasons":held_reasons,
            "eventPublicationAllowed":False,"persistencePerformed":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("public-repo","public-base","private-repo","private-base"):
        parser.add_argument("--"+name,required=True)
    args=parser.parse_args()
    stage="snapshot_init"

    def observe(value):
        nonlocal stage
        stage=value

    try:
        snapshot=shadow.storage.Snapshot(args.public_repo,args.public_base,
                                        args.private_repo,args.private_base)
        report=run(snapshot,dt.datetime.now(ZoneInfo("Europe/Paris")).date(),
                   observe_stage=observe)
    except Exception:
        # CLI boundary: unexpected exceptions must also fail closed with a fixed stage.
        raise SystemExit("Durable event audit refused; no publication; stage="+stage) from None
    print(json.dumps(report,sort_keys=True))


if __name__=="__main__":
    main()
