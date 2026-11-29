"""Static job-boundary qualification. No production secret or write token."""
import pathlib
import re
import yaml
from radio_production_controller import REPO,CODE_REF
from radio_production_controller_cli import CONFIG_FIELDS

def main():
    root=pathlib.Path(".github/workflows")
    doc=yaml.load((root/"radio-production-initial.yml").read_text(),Loader=yaml.BaseLoader)
    assert set(doc["on"])=={"workflow_dispatch"}
    assert doc["permissions"]=={}
    assert doc["concurrency"]["cancel-in-progress"]=="false"
    jobs=doc["jobs"]
    assert list(jobs)==["prepare","sign","transport","readback","finalize"]
    assert REPO in jobs["prepare"]["if"] and CODE_REF in jobs["prepare"]["if"]
    assert "vars.RADIO_PROD_INITIAL_ENABLED == 'true'" in jobs["prepare"]["if"]
    assert "github.sha == vars.RADIO_PROD_REVIEWED_SHA" in jobs["prepare"]["if"]
    expected={"prepare":(None,None,{"contents":"read","actions":"read"}),
              "sign":("prepare","radio-prod-signing",{"contents":"read"}),
              "transport":("sign","radio-prod-transport",{"contents":"write"}),
              "readback":("transport","radio-prod-readback",{"contents":"read"}),
              "finalize":("readback","radio-prod-transport",{"contents":"write"})}
    for name,job in jobs.items():
        needs,environment,permissions=expected[name]
        assert job.get("needs")==needs and job.get("environment")==environment
        assert job["permissions"]==permissions
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"actions/[a-z-]+@[a-f0-9]{40}",step["uses"])
                if "checkout@" in step["uses"]:
                    assert step["with"]["persist-credentials"]=="false"
            for key,value in step.get("env",{}).items():
                if "secrets." in value:
                    assert name=="sign" and key in {"RADIO_PROD_ENCRYPTED_KEY","RADIO_PROD_PASSPHRASE"}
                    assert "controller_cli.py sign " in step["run"]
                if key=="RADIO_PROD_JOB_TOKEN":
                    assert name in {"transport","readback","finalize"}
        if name=="sign":
            checks=[i for i,s in enumerate(job["steps"]) if "controller_cli.py check-sign " in s.get("run","")]
            secrets=[i for i,s in enumerate(job["steps"]) if "RADIO_PROD_ENCRYPTED_KEY" in s.get("env",{})]
            assert len(checks)==len(secrets)==1 and checks[0]<secrets[0]
    assert "candidate_zip_sha256" in CONFIG_FIELDS and "approved_rights_sha" in CONFIG_FIELDS
    print("RADIO_PROD_WORKFLOW_BOUNDARIES_OK",len(jobs),"jobs; no schedule or secret access")

if __name__=="__main__":
    main()
