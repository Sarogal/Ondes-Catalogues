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
            "openagenda_name_match_only", "held")


def run(snapshot, today, *, limit=MAX_CHECKS, fetch=shadow.verified.safe_fetch):
    scope.require(isinstance(snapshot,shadow.storage.Snapshot) and type(today) is dt.date
                  and type(limit) is int and 1<=limit<=MAX_CHECKS and callable(fetch))
    snapshot.check_heads()
    catalogue=snapshot._catalogue
    approvals=snapshot.read_approvals()
    snapshot.assert_inputs(catalogue,approvals)
    raw=match.committed_bytes(snapshot.private,snapshot.private_base,match.INTAKE_REGISTRY)
    scope.require(raw is not None)
    registry=git_store.decode(raw)
    metrics,groups=coverage.analyze(registry,snapshot.name_index(today=today),
                                    today=today,catalogue=catalogue)
    selected={}
    by_object={}
    for i,group in enumerate(groups):
        for key in group["candidateKeys"]:
            selected[key]=registry["items"][key]
            by_object[id(selected[key]["candidate"])]=i
    approved={(a["event"]["officialUrl"],a["event"]["date"]) for a in approvals["approvals"]}
    rows=shadow.proposals.eligible({**registry,"items":selected},catalogue,today)
    by_group={}
    seen=set()
    for row in rows:
        url,date,vid,candidate=row
        key=(url,date,vid)
        if id(candidate) not in by_object or key in seen or (url,date) in approved:
            continue
        seen.add(key)
        by_group.setdefault(by_object[id(candidate)],[]).append(row)
    outcomes=dict.fromkeys(STATUSES,0)
    done=set()
    for round_no in range(max((len(v) for v in by_group.values()),default=0)):
        for i in sorted(by_group):
            if sum(outcomes.values())>=limit:
                break
            if i in done or round_no>=len(by_group[i]):
                continue
            snapshot.check_heads()
            try:
                status=shadow.check(by_group[i][round_no],snapshot,today,fetch=fetch)
                scope.require(status in STATUSES[:-1])
            except (ValueError,TypeError,KeyError,OSError,TimeoutError):
                status="held"
            else:
                done.add(i)
            snapshot.check_heads()
            outcomes[status]+=1
        if sum(outcomes.values())>=limit:
            break
    snapshot.check_heads()
    return {"coverage":metrics,"groupsWithEligibleSource":len(by_group),
            "checkedCandidates":sum(outcomes.values()),"outcomes":outcomes,
            "eventPublicationAllowed":False,"persistencePerformed":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("public-repo","public-base","private-repo","private-base"):
        parser.add_argument("--"+name,required=True)
    args=parser.parse_args()
    try:
        snapshot=shadow.storage.Snapshot(args.public_repo,args.public_base,
                                        args.private_repo,args.private_base)
        report=run(snapshot,dt.datetime.now(ZoneInfo("Europe/Paris")).date())
    except (ValueError,TypeError,KeyError,OSError,RuntimeError,TimeoutError):
        raise SystemExit("Durable event audit refused; no publication") from None
    print(json.dumps(report,sort_keys=True))


if __name__=="__main__":
    main()
