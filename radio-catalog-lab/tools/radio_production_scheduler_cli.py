"""Fixed workflow dispatcher. Default branch only, explicit owner activation."""
import datetime,json,os,subprocess
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_production_controller import REPO,REPO_ID,CODE_REF
from radio_production_cutover_guard import require_sha,OID
from radio_production_dynamic_collection import INITIAL_SHA
from radio_production_journal_github import GitHubJournal
from radio_production_github_readback import ProductionReadback,ProductionJSONReader,REF
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_scheduler import COLLECT,PUBLISH,INITIAL,decision

def inventory(api,branch,day):
    result={}
    for workflow in (COLLECT,PUBLISH,INITIAL):
        response=api("actions/workflows/"+workflow+"/runs?branch="+branch+"&per_page=100")
        rows=response["workflow_runs"]
        if not isinstance(rows,list) or (response["total_count"]>len(rows) and
            (not rows or rows[-1]["created_at"][:10]>=day)):
            raise ValueError("incomplete daily run inventory")
        relevant=[]
        for v in rows:
            if v.get("head_repository",{}).get("id")!=REPO_ID or v.get("head_branch")!=branch:
                raise ValueError("unexpected workflow run identity")
            if v["status"]=="completed" and v["created_at"][:10]!=day:
                continue
            if v.get("path")!=".github/workflows/"+workflow or v.get("event")!="workflow_dispatch":
                raise ValueError("unexpected production workflow invocation")
            v=dict(v,qualified_success=False)
            if v["status"]=="completed" and v["conclusion"]=="success" and workflow!=INITIAL:
                listing=api("actions/runs/"+str(v["id"])+"/jobs?filter=latest&per_page=100")
                jobs=listing["jobs"]
                if listing["total_count"]!=len(jobs) or len({j["name"] for j in jobs})!=len(jobs):
                    raise ValueError("incomplete production job inventory")
                results={j["name"]:j["conclusion"] for j in jobs}
                if workflow==COLLECT:
                    v["qualified_success"]=results=={"collect":"success","checkpoint":"success","checkpoint-readback":"success"}
                else:
                    v["qualified_success"]=(results==dict(prepare="success",requalify="skipped",sign="skipped",transport="skipped",readback="skipped",finalize="skipped")
                        or results==dict(prepare="success",requalify="success",sign="success",transport="success",readback="success",finalize="success")
                        or results==dict(prepare="success",requalify="skipped",sign="skipped",transport="success",readback="success",finalize="success"))
            relevant.append(v)
        result[workflow]=relevant
    return result

def main():
    if (os.environ.get("RADIO_PROD_SCHEDULER_ENABLED")!="true" or os.environ.get("GITHUB_REPOSITORY")!=REPO
        or int(os.environ["GITHUB_REPOSITORY_ID"])!=REPO_ID or os.environ["GITHUB_REF"]!="refs/heads/main"
        or os.environ["GITHUB_EVENT_NAME"] not in ("schedule","workflow_dispatch")):
        raise ValueError("scheduler disabled or unexpected context")
    sha=require_sha(os.environ["RADIO_PROD_REVIEWED_SHA"],OID)
    actual=subprocess.check_output(["git","rev-parse","HEAD"],timeout=15).decode().strip()
    if actual!=sha:
        raise ValueError("scheduler checkout differs from reviewed revision")
    c=strict_json(os.environ["RADIO_PROD_COLLECTION_CONFIG"].encode())
    s=strict_json(os.environ["RADIO_PROD_SUCCESSOR_CONFIG"].encode())
    if (os.environ.get("RADIO_PROD_COLLECTION_ENABLED")!="true" or os.environ.get("RADIO_PROD_SUCCESSORS_ENABLED")!="true"
        or c.get("enabled") is not True or s.get("successors_enabled") is not True
        or any(x.get("reviewed_commit")!=sha or x.get("bootstrap_sequence")!=11
               or x.get("bootstrap_sha")!=INITIAL_SHA for x in (c,s))):
        raise ValueError("production collection and successor policy not jointly enabled")
    previous=c["reviewed_previous_shas"]
    if not isinstance(previous,list) or previous!=s["reviewed_previous_shas"] or len(previous)>30:
        raise ValueError("inconsistent reviewed workflow history")
    pin=strict_json(Path("radio-catalog-lab/production-public-pin.json").read_bytes())
    if s["public_key"]!=pin["public_key_base64"] or s["key_id"]!=pin["key_id"]:
        raise ValueError("scheduler public pin mismatch")
    token=os.environ.pop("RADIO_PROD_DISPATCH_TOKEN")
    env=dict(os.environ,GH_TOKEN=token)
    def api(path):
        return json.loads(subprocess.check_output(["gh","api","repos/"+REPO+"/"+path],env=env,timeout=60))
    branch=CODE_REF.removeprefix("refs/heads/")
    def branch_head():
        obj=api("git/ref/heads/"+branch)
        if obj.get("ref")!=CODE_REF or obj["object"]["type"]!="commit":
            raise ValueError("unexpected controller ref")
        return obj["object"]["sha"]
    if branch_head()!=sha:
        raise ValueError("controller branch changed; review required")
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    def head():
        return ProductionReadback(ProductionJSONReader(token=token,max_seconds=120)).read_head(DESTINATION,REF)
    with GitHubJournal(read_token=token,public_key=s["public_key"],key_id=s["key_id"],
                       bootstrap_sequence=11,bootstrap_sha=INITIAL_SHA) as remote:
        doc,_=remote.journal.read(remote.loaded)
        publication=head()
        runs=inventory(api,branch,day)
        result=decision(doc,publication,runs,day=day,reviewed_sha=sha,reviewed_previous_shas=previous)
        print("RADIO_PRODUCTION_SCHEDULER_DECISION",result)
        if result["action"]!="dispatch":
            if result["reason"] in ("daily_attempt_limit","initial_recovery_requires_owner"):
                raise ValueError(result["reason"])
            return
        if branch_head()!=sha or remote.head()!=remote.loaded or head()!=publication:
            raise ValueError("controller or publication state changed before dispatch")
        # Re-read inventory to suppress a concurrently started manual run.
        if decision(doc,publication,inventory(api,branch,day),day=day,reviewed_sha=sha,
                    reviewed_previous_shas=previous)!=result:
            raise ValueError("workflow inventory changed before dispatch")
        if result["workflow"] not in (COLLECT,PUBLISH):
            raise ValueError("unapproved workflow dispatch")
        subprocess.run(["gh","workflow","run",result["workflow"],"--repo",REPO,"--ref",branch],
                       env=env,check=True,timeout=60)
        print("RADIO_PRODUCTION_DISPATCH_REQUESTED",result["workflow"],sha)

if __name__=="__main__":
    main()
