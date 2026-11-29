"""Check successor role boundaries and offline signer fail-closed path."""
import os,re,tempfile
from pathlib import Path
from unittest.mock import patch
import yaml
from radio_daily_v9_generator import encode
from radio_production_successor_cli import offline_sign

def main():
    wf=yaml.load(Path(".github/workflows/radio-production-successor.yml").read_text(),Loader=yaml.BaseLoader)
    assert set(wf["on"])=={"workflow_dispatch"} and wf["permissions"]=={}
    assert wf["concurrency"]==dict(group="radio-production-controller",**{"cancel-in-progress":"false"})
    jobs=wf["jobs"]
    assert list(jobs)==["prepare","requalify","sign","transport","readback","finalize"]
    roles={"prepare":(None,"radio-prod-observations-read",{"contents":"read","actions":"read"}),
           "requalify":("prepare","radio-prod-observations-read",{"contents":"read","actions":"read"}),
           "sign":(["prepare","requalify"],"radio-prod-signing",{"contents":"read","actions":"read"}),
           "transport":(["prepare","requalify","sign"],"radio-prod-transport",{"contents":"write"}),
           "readback":("transport","radio-prod-readback",{"contents":"read"}),
           "finalize":("readback","radio-prod-transport",{"contents":"write"})}
    for name,job in jobs.items():
        needs,env,permissions=roles[name]
        assert job.get("needs")==needs and job.get("environment")==env and job["permissions"]==permissions
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"actions/[a-z-]+@[a-f0-9]{40}",step["uses"])
                if "checkout@" in step["uses"]:
                    assert step["with"]["persist-credentials"]=="false"
            for key,val in step.get("env",{}).items():
                if "secrets." in val:
                    if key=="RADIO_OBSERVATIONS_READ_TOKEN":
                        assert name in ("prepare","requalify") and val=="${{ secrets.RADIO_OBSERVATIONS_READ }}" and (step["run"].endswith("successor_cli.py prepare") or step["run"].endswith("successor_cli.py check-sign"))
                        continue
                    assert name=="sign" and key in ("RADIO_PROD_ENCRYPTED_KEY","RADIO_PROD_PASSPHRASE")
                    assert step["run"].endswith("successor_cli.py sign")
                    assert "RADIO_PROD_JOB_TOKEN" not in step["env"]
    assert "vars.RADIO_PROD_SUCCESSORS_ENABLED == 'true'" in jobs["prepare"]["if"]
    assert "github.sha == vars.RADIO_PROD_REVIEWED_SHA" in jobs["prepare"]["if"]
    assert jobs["requalify"]["if"]=="needs.prepare.outputs.mode == 'new'"
    assert jobs["sign"]["if"]=="needs.prepare.outputs.mode == 'new' && needs.requalify.result == 'success'"
    assert "needs.sign.result == 'skipped'" in jobs["transport"]["if"] and "'recover'" in jobs["transport"]["if"]
    assert "'no_change'" not in jobs["transport"]["if"]
    assert "needs.transport.result == 'success'" in jobs["readback"]["if"]
    assert "needs.readback.result == 'success'" in jobs["finalize"]["if"]
    checks=[s for s in jobs["requalify"]["steps"] if s.get("run","").endswith("successor_cli.py check-sign")]
    assert len(checks)==1 and "RADIO_PROD_ENCRYPTED_KEY" not in checks[0]["env"]
    # No secret lookup without a matching local seal and candidate.
    from radio_daily_v9_generator import digest
    c={"reviewed_commit":"a"*40}
    plan=dict(schema_version=1,run_id=123,reviewed_commit=c["reviewed_commit"],
              config_sha256=digest(encode(c)),mode="new",candidate_sha256="b"*64)
    with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"GITHUB_RUN_ID":"123"}):
        root=Path(tmp)
        (root/"plan").mkdir()
        (root/"plan/plan.json").write_bytes(encode(plan))
        with patch("radio_production_successor_cli.encrypted_key_loader",side_effect=AssertionError("key forbidden")) as loader:
            for seal in (None,dict(plan,mode="recover"),plan):
                if seal is not None:
                    (root/"sign-seal.json").write_bytes(encode(seal))
                (root/"plan/body.json").write_bytes(b"tampered")
                try:
                    offline_sign(root,c)
                except ValueError:
                    pass
                else:
                    raise AssertionError("invalid signing plan accepted")
            loader.assert_not_called()
    print("RADIO_SUCCESSOR_WORKFLOW_BOUNDARIES_OK",dict(jobs=6,recovery_skips_sign=True,
          no_change_skips_publish=True,secret_step_offline=True,invalid_seal_blocked=True,remote_writes=False))

if __name__=="__main__":
    main()
