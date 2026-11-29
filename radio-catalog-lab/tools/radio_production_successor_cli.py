"""Dormant successor workflow CLI: exact plan, fresh checks, journal-first transport.

The sign-check step performs live qualification without the signing secrets.
The subsequent protected sign job uses only the same-run qualification seal and
does not perform network I/O. Recovery reads pending bytes from the journal.
"""
import datetime,os,sys
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_controller import artwork_preflight
from radio_production_controller_cli import bounded
from radio_production_cutover_guard import require_sha,OID
from radio_production_dynamic_collection import INITIAL_SHA
from radio_production_dynamic_collection_cli import get_archive
from radio_production_github_readback import ProductionReadback,ProductionJSONReader,REF
from radio_production_journal_github import GitHubJournal
from radio_production_successor_controller import role_gate,qualify,_sign_bytes,transfer,accept
from radio_production_successor_transaction import inspect,register,pending_from_context,verify_pending,finalize
from radio_production_initial_signer import encrypted_key_loader
from radio_production_trust import verify_release

def settings(role):
    c=strict_json(os.environ["RADIO_PROD_SUCCESSOR_CONFIG"].encode())
    if (set(c)!={"successors_enabled","reviewed_commit","public_key","key_id","bootstrap_sequence",
                  "bootstrap_sha","reviewed_previous_shas"} or c["bootstrap_sequence"]!=11
            or c["bootstrap_sha"]!=INITIAL_SHA or not isinstance(c["reviewed_previous_shas"],list)
            or len(c["reviewed_previous_shas"])>30):
        raise ValueError("invalid successor configuration")
    for sha in c["reviewed_previous_shas"]:
        require_sha(sha,OID)
    context=dict(repository=os.environ["GITHUB_REPOSITORY"],repository_id=int(os.environ["GITHUB_REPOSITORY_ID"]),
                 ref=os.environ["GITHUB_REF"],sha=os.environ["GITHUB_SHA"],
                 event=os.environ["GITHUB_EVENT_NAME"],environment=os.environ.get("RADIO_PROD_ROLE_ENV",""))
    role_gate(c,context,role)
    return c,context

def materialize(ctx,directory):
    directory.mkdir()
    prefix="objects/sha256/"
    for path,data in ctx["accepted_files"].items():
        if path.startswith(prefix):
            (directory/path.removeprefix(prefix)).write_bytes(data)

def plan_context(c,ctx):
    return dict(schema_version=1,run_id=int(os.environ["GITHUB_RUN_ID"]),
                reviewed_commit=c["reviewed_commit"],config_sha256=digest(encode(c)),
                accepted_commit=ctx["accepted_commit"],old_anchor=ctx["old_anchor"],
                journal_commit=ctx["journal_commit"])

def build_plan(c,ctx,root,token,objects):
    plan=plan_context(c,ctx)
    if ctx["action"]!="collect":
        p=ctx["pending"]
        plan.update(mode="recover",candidate_sha256=p["release"]["sha256"],
                    manifest_sha256=p["manifest_sha256"])
        return plan,None
    old=ctx["old_anchor"]
    files,m,seed=get_archive(root,c,dict(anchor=old),token,allow_seed=False)
    raw=encode(m)
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if seed or m["scan_date"]!=day or m["baseline_sha256"]!=old["expected_sha"]:
        raise ValueError("fresh current-baseline production collection required")
    accepted=ctx["accepted_files"]
    candidate,report=qualify(accepted["pointer.json"],accepted["releases/"+old["expected_sha"]+".json"],
        files,raw,anchor=old,day=day,expected_manifest_sha=digest(raw),
        expected_run_id=m["source_run_id"],expected_code_sha=m["code_sha"])
    if candidate is not None:
        artwork_preflight(candidate,objects)
    plan.update(mode="new" if candidate is not None else "no_change",
                candidate_sha256=digest(candidate) if candidate is not None else None,
                manifest_sha256=digest(raw),collection_run=m["source_run_id"])
    print("RADIO_SUCCESSOR_QUALIFICATION",report)
    return plan,candidate

def check_plan(plan,c):
    if (plan.get("schema_version")!=1 or plan.get("run_id")!=int(os.environ["GITHUB_RUN_ID"])
        or plan.get("reviewed_commit")!=c["reviewed_commit"] or plan.get("config_sha256")!=digest(encode(c))
        or plan.get("mode") not in ("new","recover","no_change")):
        raise ValueError("successor plan run/configuration mismatch")

def offline_sign(root,c):
    plan=strict_json(bounded(root/"plan/plan.json",65536))
    check_plan(plan,c)
    seal=strict_json(bounded(root/"sign-seal.json",65536))
    if seal!=plan or plan["mode"]!="new":
        raise ValueError("fresh same-run qualification seal required")
    candidate=bounded(root/"plan/body.json")
    if digest(candidate)!=plan["candidate_sha256"]:
        raise ValueError("candidate bytes changed after qualification")
    old=plan["old_anchor"]
    if any(old[k]!=c[k] for k in ("public_key","key_id")) or strict_json(candidate)["release_sequence"]!=old["expected_sequence"]+1:
        raise ValueError("unapproved successor identity")
    if strict_json(candidate)["generated_at"][:10]!=datetime.datetime.now(datetime.timezone.utc).date().isoformat():
        raise ValueError("signing day changed")
    key=encrypted_key_loader(os.environ.pop("RADIO_PROD_ENCRYPTED_KEY").encode(),
                             os.environ.pop("RADIO_PROD_PASSPHRASE").encode())
    pointer,_=_sign_bytes(candidate,old,key)
    (root/"signed").mkdir()
    (root/"signed/pointer.json").write_bytes(pointer)
    print("RADIO_SUCCESSOR_SIGNED",plan["candidate_sha256"])

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ("prepare","check-sign","sign","transport","readback","finalize"):
        raise ValueError("explicit successor role required")
    step=sys.argv[1]
    role="requalify" if step=="check-sign" else step
    c,execution=settings(role)
    root=Path(os.environ["RUNNER_TEMP"])
    if step=="sign":
        return offline_sign(root,c)
    token=os.environ.pop("RADIO_PROD_JOB_TOKEN")
    writer=role in ("transport","finalize")
    def reader():
        return ProductionReadback(ProductionJSONReader(token=token,max_seconds=600))
    def head():
        return reader().read_head(DESTINATION,REF)
    def tree(commit):
        return reader().read_tree(DESTINATION,commit)
    with GitHubJournal(read_token=token,public_key=c["public_key"],key_id=c["key_id"],
        bootstrap_sequence=c["bootstrap_sequence"],bootstrap_sha=c["bootstrap_sha"],
        write_token=token if writer else None,authorized=writer) as remote:
        source=remote.publication_source()
        ctx=inspect(remote,source,read_head=head,read_tree=tree)
        if step=="prepare":
            objects=root/"accepted-objects"
            materialize(ctx,objects)
            plan,candidate=build_plan(c,ctx,root,token,objects)
            if remote.head()!=ctx["journal_commit"] or remote.journal.resume(remote.loaded,head())["action"]!=ctx["action"]:
                raise ValueError("successor context changed during qualification")
            (root/"plan").mkdir()
            (root/"plan/plan.json").write_bytes(encode(plan))
            if candidate is not None:
                (root/"plan/body.json").write_bytes(candidate)
            with open(os.environ["GITHUB_OUTPUT"],"a") as out:
                out.write("mode="+plan["mode"]+"\n")
            print("RADIO_SUCCESSOR_PLAN",plan["mode"])
            return
        plan=strict_json(bounded(root/"plan/plan.json",65536))
        check_plan(plan,c)
        if step=="finalize" and ctx["action"]=="collect":
            proof=strict_json(bounded(root/"receipt/acceptance.json",65536))
            record=remote.journal.read(remote.loaded)[0]["accepted"]
            pointer=ctx["accepted_files"]["pointer.json"]
            body=ctx["accepted_files"]["releases/"+record["sha256"]+".json"]
            if record["sha256"]!=plan["candidate_sha256"]:
                raise ValueError("different successor already accepted")
            state=finalize(remote,source,ctx,pointer,body,None,proof,
                manifest_sha256=plan["manifest_sha256"],run_id=plan["run_id"],
                reviewed_commit=c["reviewed_commit"],read_head=head)
            print("RADIO_SUCCESSOR_FINALIZED",state)
            return
        if (plan["accepted_commit"]!=ctx["accepted_commit"] or plan["old_anchor"]!=ctx["old_anchor"]):
            raise ValueError("accepted predecessor differs from reviewed plan")
        objects=root/"accepted-objects"
        materialize(ctx,objects)
        if step=="check-sign":
            if plan["mode"]!="new" or ctx["action"]!="collect":
                raise ValueError("no new successor signature required")
            fresh,candidate=build_plan(c,ctx,root,token,objects)
            if fresh!=plan or candidate!=bounded(root/"plan/body.json"):
                raise ValueError("fresh qualification changed proposed successor")
            if remote.head()!=ctx["journal_commit"] or head()!=ctx["accepted_commit"]:
                raise ValueError("production changed during signing qualification")
            (root/"sign-seal.json").write_bytes(encode(fresh))
            print("RADIO_SUCCESSOR_SIGN_CHECK_OK")
            return
        if plan["mode"]=="no_change":
            raise ValueError("no-change plan cannot publish")
        binding=plan["manifest_sha256"]
        if ctx["action"]=="collect":
            if step!="transport" or plan["mode"]!="new" or ctx["journal_commit"]!=plan["journal_commit"]:
                raise ValueError("no pending successor for this role")
            body=bounded(root/"plan/body.json")
            pointer=bounded(root/"signed/pointer.json",16384)
            if digest(body)!=plan["candidate_sha256"]:
                raise ValueError("signed successor bytes changed")
            state,pending,a=register(remote,source,ctx,pointer,body,objects,
                manifest_sha256=binding,read_head=head)
        else:
            pointer,body,pending,a=pending_from_context(remote,source,ctx,objects)
            state=remote.loaded
            if digest(body)!=plan["candidate_sha256"] or pending["manifest_sha256"]!=binding:
                raise ValueError("pending successor differs from plan")
        if step=="transport":
            result=transfer(source,ctx["accepted_files"],pointer,body,objects,
                accepted_commit=ctx["accepted_commit"],config=c,context=execution,write_token=token,**a)
            if result["commit"]!=pending["release"]["commit"] or remote.head()!=state:
                raise ValueError("successor transfer mismatch")
        elif step=="readback":
            verify_pending(remote,source,ctx,pointer,body,objects,manifest_sha256=binding,read_head=head)
            result=accept(source,ctx["accepted_files"],pointer,body,objects,
                accepted_commit=ctx["accepted_commit"],config=c,context=execution,read_token=token,**a)
            if remote.head()!=state:
                raise ValueError("journal changed during independent acceptance")
            result.update(controller_run_id=plan["run_id"],reviewed_commit=c["reviewed_commit"],
                          pending_journal_commit=state,transaction_binding=binding)
            (root/"acceptance.json").write_bytes(encode(result))
        elif step=="finalize":
            proof=strict_json(bounded(root/"receipt/acceptance.json",65536))
            state=finalize(remote,source,ctx,pointer,body,objects,proof,
                manifest_sha256=binding,run_id=plan["run_id"],reviewed_commit=c["reviewed_commit"],read_head=head)
            result=dict(commit=proof["commit"],journal_commit=state,accepted_state_persisted=True)
        else:
            raise ValueError("unexpected successor step")
        print("RADIO_SUCCESSOR_ROLE_COMPLETED",step,result["commit"])

if __name__=="__main__":
    main()
