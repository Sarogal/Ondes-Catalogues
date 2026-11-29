"""Protected private checkpoint writer. No signing or public Git write."""
import datetime,os,json,subprocess
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_production_controller import REPO,REPO_ID,CODE_REF
from radio_production_controller_cli import bounded
from radio_production_dynamic_collection_cli import config,PATH
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_observation_remote import PrivateCheckpoint,REPO_ID as OBS_REPO_ID
from radio_production_journal_github import GitHubJournal
from radio_production_github_readback import ProductionReadback,ProductionJSONReader,REF
from radio_daily_github_transfer_contract import DESTINATION

def main():
    c=config()
    if os.environ.get("RADIO_PROD_ROLE_ENV")!="radio-prod-observations-write":
        raise ValueError("private checkpoint writer environment required")
    token=os.environ.pop("RADIO_PROD_READ_TOKEN")
    read_token=os.environ.pop("RADIO_OBSERVATIONS_READ_TOKEN")
    write_token=os.environ.pop("RADIO_OBSERVATIONS_WRITE_TOKEN")
    root=Path(os.environ["RUNNER_TEMP"])/"collection-checkpoint"
    if root.is_symlink() or {p.name for p in root.iterdir()}!=set(NAMES)|{MANIFEST}:
        raise ValueError("unexpected collection checkpoint inventory")
    files={n:bounded(root/n,12*1024*1024) for n in NAMES}
    raw=bounded(root/MANIFEST,65536)
    m=strict_json(raw)
    run_id=int(os.environ["GITHUB_RUN_ID"])
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    env=dict(os.environ,GH_TOKEN=token)
    def api(path):
        return json.loads(subprocess.check_output(["gh","api","repos/"+REPO+"/"+path],env=env,timeout=60))
    run=api("actions/runs/"+str(run_id))
    if (run["id"]!=run_id or run["head_sha"]!=c["reviewed_commit"] or run["path"]!=PATH
        or run["event"]!="workflow_dispatch" or run["head_repository"]["id"]!=REPO_ID
        or run["head_branch"]!=CODE_REF.removeprefix("refs/heads/")):
        raise ValueError("checkpoint source run mismatch")
    jobs=api("actions/runs/"+str(run_id)+"/jobs?filter=latest&per_page=100")
    if jobs["total_count"]!=len(jobs["jobs"]) or [j["conclusion"] for j in jobs["jobs"] if j["name"]=="collect"]!=["success"]:
        raise ValueError("collection job not successfully completed")
    pin=strict_json(Path("radio-catalog-lab/production-public-pin.json").read_bytes())
    def head():
        return ProductionReadback(ProductionJSONReader(token=token,max_seconds=120)).read_head(DESTINATION,REF)
    with GitHubJournal(read_token=token,public_key=pin["public_key_base64"],key_id=pin["key_id"],
                       bootstrap_sequence=c["bootstrap_sequence"],bootstrap_sha=c["bootstrap_sha"]) as journal:
        doc,_=journal.journal.read(journal.loaded)
        accepted=doc["accepted"]
        if (accepted is None or doc["pending"] is not None or head()!=accepted["commit"]
            or m["baseline_sha256"]!=accepted["sha256"] or m["scan_date"]!=day):
            raise ValueError("checkpoint accepted baseline mismatch")
        with PrivateCheckpoint(repo_id=OBS_REPO_ID,read_token=read_token,write_token=write_token,authorized=True,
             allowed_shas={c["reviewed_commit"],*c["reviewed_previous_shas"]},day=day) as storage:
            if journal.head()!=journal.loaded or head()!=accepted["commit"]:
                raise ValueError("production changed before checkpoint")
            result=storage.save(files,raw,baseline_sha=accepted["sha256"],run_id=run_id,code_sha=c["reviewed_commit"])
            if journal.head()!=journal.loaded or head()!=accepted["commit"]:
                raise ValueError("production changed during checkpoint")
            print("RADIO_PRIVATE_OBSERVATIONS_SAVED",result["commit"],digest(raw),len(files))

if __name__=="__main__":
    main()
