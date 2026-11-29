"""Read-only scheduling decision for the production radio cycle.

No initial cutover, no signature, no publication. Exactly one fixed workflow
dispatch per invocation; a pending successor always takes precedence.
"""
import datetime as dt
from radio_daily_git_lab_transport import ZERO
from radio_production_cutover_guard import require_sha,OID
from radio_stream_recheck_ledger import parse_day

COLLECT="radio-production-dynamic-collection.yml"
PUBLISH="radio-production-successor.yml"
INITIAL="radio-production-initial.yml"
ACTIVE=("queued","in_progress","requested","waiting","pending")
LIMIT=3

def decision(doc,production_head,runs,*,day,reviewed_sha,reviewed_previous_shas=()):
    day=parse_day(day)
    require_sha(reviewed_sha,OID)
    allowed={reviewed_sha,*reviewed_previous_shas}
    if any(not isinstance(s,str) or not OID.fullmatch(s) for s in allowed):
        raise ValueError("invalid reviewed scheduler revisions")
    if set(runs)!={COLLECT,PUBLISH,INITIAL}:
        raise ValueError("complete workflow inventory required")
    all_runs=[]
    for workflow,items in runs.items():
        if not isinstance(items,list):
            raise ValueError("invalid workflow run inventory")
        for v in items:
            if (type(v.get("id")) is not int or v["id"]<=0 or not isinstance(v.get("created_at"),str)
                or v.get("status") not in (*ACTIVE,"completed") or not OID.fullmatch(v.get("head_sha",""))):
                raise ValueError("invalid scheduler run")
            if v["status"]!="completed":
                all_runs.append((workflow,v))
    if all_runs:
        return dict(action="hold",reason="workflow_active")
    accepted,pending=doc["accepted"],doc["pending"]
    if accepted is None:
        if pending is not None:
            return dict(action="hold",reason="initial_recovery_requires_owner")
        if production_head!=ZERO:
            raise ValueError("production exists without accepted journal")
        return dict(action="hold",reason="initial_cutover_not_accepted")
    if pending is not None:
        if production_head not in (pending["parent"],pending["resource_commit"],pending["release"]["commit"]):
            raise ValueError("unrecognized pending production head")
    elif production_head!=accepted["commit"]:
        raise ValueError("accepted production head mismatch")
    today={}
    for workflow,items in runs.items():
        rows=sorted((v for v in items if v["created_at"][:10]==day),key=lambda v:v["id"])
        if any(v["head_sha"] not in allowed for v in rows):
            raise ValueError("unreviewed workflow execution today")
        today[workflow]=rows
    def dispatch(workflow,reason):
        if len(today[workflow])>=LIMIT:
            return dict(action="hold",reason="daily_attempt_limit",workflow=workflow)
        return dict(action="dispatch",workflow=workflow,reason=reason)
    if pending is not None:
        return dispatch(PUBLISH,"recover_pending_successor")
    collected=[v for v in today[COLLECT] if v.get("qualified_success") is True]
    if not collected:
        return dispatch(COLLECT,"daily_collection_missing")
    latest=collected[-1]
    published=[v for v in today[PUBLISH] if v["id"]>latest["id"] and v.get("qualified_success") is True]
    if published:
        return dict(action="hold",reason="daily_cycle_complete",collection_run=latest["id"],publisher_run=published[-1]["id"])
    return dispatch(PUBLISH,"qualify_latest_daily_collection")
