"""Independent production state migration, local preparation only.

Both signed snapshots use the same approved production trust anchor.
Only existing resource-bound evidence is migrated; derived qualifications
must be rebuilt. No lab state is read or written by this module.
"""
from radio_daily_release_context import STATE_FILES,MIGRATED_FILES,REQUALIFY
from radio_daily_state_migration import migrate
from radio_daily_baseline_verify import strict_json
from radio_stream_recheck_ledger import parse_day
from radio_production_trust import verify_release

STATE_REF="refs/heads/state/go-radio-production"


def prepare_state(old_pointer,old_body,new_pointer,new_body,*,old_anchor,new_anchor,day,state):
    day=parse_day(day)
    verify_release(old_pointer,old_body,**old_anchor)
    if any(old_anchor[k]!=new_anchor[k] for k in ("public_key","key_id")):
        raise ValueError("production key rotation requires separate review")
    verify_release(new_pointer,new_body,**new_anchor,
        previous=(old_anchor["expected_sequence"],old_anchor["expected_sha"]))
    if not isinstance(state,dict) or set(state)!=set(STATE_FILES):
        raise ValueError("complete production predecessor evidence required")
    for name,report in state.items():
        if (not isinstance(report,dict) or report.get("schemaVersion")!=1
                or report.get("publicationAllowed") is not False
                or report.get("catalogBaselineSha256")!=old_anchor["expected_sha"]
                or parse_day(report.get("scanDate"))>day):
            raise ValueError("incompatible production evidence: "+name)
    if new_anchor["expected_sequence"]==old_anchor["expected_sequence"]:
        if new_pointer!=old_pointer or new_body!=old_body:
            raise ValueError("unchanged release bytes differ")
        return {},dict(state_ref=STATE_REF,mode="unchanged",sequence=old_anchor["expected_sequence"],
                       sha256=old_anchor["expected_sha"],publication_allowed=False)
    result=migrate(old_pointer,old_body,new_pointer,new_body,
                   old_anchor=old_anchor,new_anchor=new_anchor,day=day,**state)
    reports={MIGRATED_FILES[key]:result[key] for key in MIGRATED_FILES}
    for report in reports.values():
        if (report.get("catalogBaselineSha256")!=new_anchor["expected_sha"]
                or report.get("scanDate")!=day
                or report.get("publicationAllowed") is not False
                or report.get("approvedCount",0)!=0):
            raise ValueError("invalid migrated production evidence")
    return reports,dict(state_ref=STATE_REF,mode="migrated",
                        sequence=new_anchor["expected_sequence"],sha256=new_anchor["expected_sha"],
                        migration=result["migration"],qualification_reports_to_rebuild=list(REQUALIFY),
                        publication_allowed=False,remote_state_written=False)
