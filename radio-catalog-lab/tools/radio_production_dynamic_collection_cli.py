"""Read-only live collection context and authenticated predecessor archive."""
import datetime,json,os,subprocess,zipfile,sys
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_journal_github import GitHubJournal
from radio_production_github_readback import ProductionReadback,ProductionJSONReader,REF
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_dynamic_collection import select_accepted,prior_reports,INITIAL_SHA
from radio_production_controller import REPO,REPO_ID,CODE_REF
from radio_production_cutover_guard import require_sha,OID
from radio_production_observation_remote import PrivateCheckpoint,REPO_ID as OBS_REPO_ID

PATH=".github/workflows/radio-production-dynamic-collection.yml"
ARTIFACT="radio-production-dynamic-collection-state"
SEED_RUN=46233950095
SEED_ARTIFACT=15299475946
SEED_DIGEST="sha256:67ed4823cf4254db5ce887018c586a149b7e0278a20a1baf81ee8f55659546aa"
SEED_CODE="534a1ec9a6c1caaa5789825dbd4858985dfd99c4"
SEED_MANIFEST="30d4ce9b9ccb6bdee008fcd0641d9944fb30a1ddc9dfda89ab4db48b26b70507"

def config():
    c=strict_json(os.environ["RADIO_PROD_COLLECTION_CONFIG"].encode())
    if (set(c)!={"enabled","reviewed_commit","bootstrap_sequence","bootstrap_sha","reviewed_previous_shas"}
        or c["enabled"] is not True or c["bootstrap_sequence"]!=11 or c["bootstrap_sha"]!=INITIAL_SHA
        or c["reviewed_commit"]!=os.environ["GITHUB_SHA"]
        or os.environ["GITHUB_REPOSITORY"]!=REPO or int(os.environ["GITHUB_REPOSITORY_ID"])!=REPO_ID
        or os.environ["GITHUB_REF"]!=CODE_REF or os.environ["GITHUB_EVENT_NAME"]!="workflow_dispatch"):
        raise ValueError("collection activation not reviewed")
    require_sha(c["reviewed_commit"],OID)
    if not isinstance(c["reviewed_previous_shas"],list) or len(c["reviewed_previous_shas"])>30:
        raise ValueError("invalid reviewed collection revisions")
    for sha in c["reviewed_previous_shas"]:
        require_sha(sha,OID)
    return c

def get_archive(root,c,selected,token,*,allow_seed=True):
    repo="repos/Sarogal/Ondes-Catalogues/"
    env=dict(os.environ,GH_TOKEN=token)
    def api(path):
        return json.loads(subprocess.check_output(["gh","api",repo+path],env=env,timeout=60))
    runs=api("actions/workflows/radio-production-dynamic-collection.yml/runs?branch=feature/radio-production-controller-20261129&status=success&per_page=30")
    current=int(os.environ["GITHUB_RUN_ID"])
    allowed={c["reviewed_commit"],*c["reviewed_previous_shas"]}
    def valid_run(v):
        return (type(v.get("id")) is int and v["id"]<current and v.get("path")==PATH
                and v.get("head_repository",{}).get("id")==REPO_ID
                and v.get("head_branch")==CODE_REF.removeprefix("refs/heads/")
                and v.get("event")=="workflow_dispatch" and v.get("head_sha") in allowed)
    def job_results(run):
        listing=api("actions/runs/"+str(run["id"])+"/jobs?filter=latest&per_page=100")
        jobs=listing["jobs"]
        if listing["total_count"]!=len(jobs) or len({j["name"] for j in jobs})!=len(jobs):
            raise ValueError("incomplete collection job inventory")
        return {j["name"]:j["conclusion"] for j in jobs}
    candidates=[]
    for v in runs["workflow_runs"]:
        if v["id"]>=current:
            continue
        if not valid_run(v):
            raise ValueError("unreviewed production collection history")
        if v.get("conclusion")=="success" and job_results(v)=={"collect":"success","checkpoint":"success","checkpoint-readback":"success"}:
            candidates.append(v)
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    private_token=os.environ.pop("RADIO_OBSERVATIONS_READ_TOKEN")
    with PrivateCheckpoint(repo_id=OBS_REPO_ID,read_token=private_token,allowed_shas=allowed|{SEED_CODE},day=day) as storage:
        meta,files,raw=storage.store.read(storage.loaded,day=day)
        if storage.head()!=storage.loaded:
            raise ValueError("observation checkpoint changed during selection")
        latest=max(candidates,key=lambda x:x["id"]) if candidates else None
        if meta is not None:
            if meta["source_run_id"]==SEED_RUN:
                if (not allow_seed or latest is not None or selected["anchor"]["expected_sequence"]!=11
                    or meta["code_sha"]!=SEED_CODE or digest(raw)!=SEED_MANIFEST):
                    raise ValueError("private seed not authorized for this collection")
                return files,strict_json(raw),True
            run=api("actions/runs/"+str(meta["source_run_id"]))
            if not valid_run(run) or run["status"]!="completed" or run["head_sha"]!=meta["code_sha"]:
                raise ValueError("private checkpoint source run identity mismatch")
            jobs=job_results(run)
            if jobs.get("collect")!="success" or (latest and latest["id"]>run["id"]):
                raise ValueError("private checkpoint is older than successful collection")
            if not allow_seed and (latest is None or latest["id"]!=run["id"] or jobs.get("checkpoint")!="success" or jobs.get("checkpoint-readback")!="success"):
                raise ValueError("publisher requires fully successful durable collection")
            return files,strict_json(raw),False
        if latest is not None or candidates:
            raise ValueError("successful collection without durable checkpoint")
    if not allow_seed or selected["anchor"]["expected_sequence"]!=11:
        raise ValueError("no durable production observation checkpoint")
    seed=True
    run=dict(id=SEED_RUN,head_sha=SEED_CODE)
    name="radio-production-resumed-collection-state"
    listing=api("actions/runs/"+str(run["id"])+"/artifacts?per_page=100")
    if listing["total_count"]!=len(listing["artifacts"]):
        raise ValueError("incomplete artifact inventory")
    matches=[a for a in listing["artifacts"] if a.get("name")==name]
    if len(matches)!=1:
        raise ValueError("missing or ambiguous predecessor archive")
    a=matches[0]
    if (a.get("expired") is not False or a.get("workflow_run",{}).get("id")!=run["id"]
        or type(a.get("id")) is not int or a["id"]<=0
        or type(a.get("size_in_bytes")) is not int or not 0<a["size_in_bytes"]<=32*1024*1024):
        raise ValueError("invalid predecessor archive metadata")
    if seed and (a["id"]!=SEED_ARTIFACT or a["digest"]!=SEED_DIGEST):
        raise ValueError("initial rehearsal archive mismatch")
    path=root/"dynamic-previous.zip"
    with path.open("xb") as out:
        subprocess.run(["gh","api",repo+"actions/artifacts/"+str(a["id"])+"/zip"],
                       env=env,stdout=out,check=True,timeout=90)
    if not 0<path.stat().st_size<=32*1024*1024 or "sha256:"+digest(path.read_bytes())!=a["digest"]:
        raise ValueError("predecessor archive digest mismatch")
    with zipfile.ZipFile(path) as z:
        if len(z.namelist())!=len(set(z.namelist())) or set(z.namelist())!=set(NAMES)|{MANIFEST}:
            raise ValueError("unexpected predecessor archive entries")
        if any(not 0<z.getinfo(n).file_size<=12*1024*1024 for n in z.namelist()):
            raise ValueError("predecessor archive entry budget")
        manifest_raw=z.read(MANIFEST)
        files={n:z.read(n) for n in NAMES}
    m=strict_json(manifest_raw)
    if encode(m)!=manifest_raw:
        raise ValueError("noncanonical collection manifest")
    if (m!=dict(schema_version=1,mode="isolated_unsigned_rehearsal",baseline_sha256=m["baseline_sha256"],
                scan_date=m["scan_date"],source_run_id=run["id"],code_sha=run["head_sha"],
                publication_allowed=False,files={n:dict(sha256=digest(v),length=len(v)) for n,v in sorted(files.items())})
        or seed and digest(manifest_raw)!=SEED_MANIFEST):
        raise ValueError("predecessor manifest mismatch")
    return files,m,seed

def main():
    c=config()
    token=os.environ.pop("RADIO_PROD_READ_TOKEN")
    root=Path(os.environ["RUNNER_TEMP"])
    pin=strict_json(Path("radio-catalog-lab/production-public-pin.json").read_bytes())
    def reader():
        return ProductionReadback(ProductionJSONReader(token=token,max_seconds=600))
    def head():
        return reader().read_head(DESTINATION,REF)
    with GitHubJournal(read_token=token,public_key=pin["public_key_base64"],key_id=pin["key_id"],
                       bootstrap_sequence=c["bootstrap_sequence"],bootstrap_sha=c["bootstrap_sha"]) as remote:
        if sys.argv[1:]==["--check-end"]:
            context=strict_json((root/"dynamic-context.json").read_bytes())
            if remote.loaded!=context["journal_commit"] or head()!=context["publication_commit"]:
                raise ValueError("accepted context changed during collection")
            print("RADIO_DYNAMIC_COLLECTION_CONTEXT_STABLE",remote.loaded)
            return
        if sys.argv[1:]:
            raise ValueError("unknown collection mode")
        selected=select_accepted(remote.journal,remote.loaded,read_head=head,
                  read_tree=lambda commit:reader().read_tree(DESTINATION,commit),read_journal_head=remote.head)
        files,m,seed=get_archive(root,c,selected,token)
        day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        previous,report=prior_reports(selected,files,m,day=day,bootstrap_sequence=c["bootstrap_sequence"],
                                       bootstrap_sha=c["bootstrap_sha"],allow_rehearsal_seed=seed)
        if head()!=selected["commit"] or remote.head()!=selected["journal_commit"]:
            raise ValueError("accepted context changed during preparation")
        directory=root/"go-radio-production-previous"
        directory.mkdir()
        for n,v in previous.items():
            (directory/n).write_bytes(v)
        (root/"go-radio-production-baseline.json").write_bytes(selected["body"])
        (root/"go-radio-production-pointer.json").write_bytes(selected["pointer"])
        (root/"go-radio-production-preview").mkdir()
        context=dict(report,previous_scan_date=m["scan_date"],previous_run=m["source_run_id"],
                     baseline_sha256=selected["anchor"]["expected_sha"],
                     baseline_sequence=selected["anchor"]["expected_sequence"],
                     journal_commit=selected["journal_commit"],publication_commit=selected["commit"])
        (root/"dynamic-context.json").write_bytes(encode(context))
        with open(os.environ["GITHUB_ENV"],"a") as out:
            out.write("BASELINE_SHA256="+context["baseline_sha256"]+"\n")
        print("RADIO_DYNAMIC_COLLECTION_CONTEXT",context)

if __name__=="__main__":
    main()
