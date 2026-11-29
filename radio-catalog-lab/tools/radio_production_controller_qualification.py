"""Operational negative qualification against exact real unsigned V11."""
import os
import zipfile
from pathlib import Path
from unittest.mock import Mock
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_controller import sign,preflight,artwork_preflight,REPO,REPO_ID,CODE_REF,ENVIRONMENTS

def reject(call, message):
    try:
        call()
    except ValueError as exc:
        if message not in str(exc):
            raise
    else:
        raise AssertionError("production gate failed open")

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    pin=strict_json(Path("radio-catalog-lab/production-public-pin.json").read_bytes())
    with zipfile.ZipFile(root/"radio-controller-v11.zip") as z:
        assert len(z.namelist())==len(set(z.namelist()))
        for n in ("report.json","unsigned-candidate.json","artwork-rights-review-queue.json"):
            assert 0<z.getinfo(n).file_size<=10485760
        body=z.read("unsigned-candidate.json")
        report=strict_json(z.read("report.json"))
        queue=strict_json(z.read("artwork-rights-review-queue.json"))
    sha="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"
    assert digest(body)==sha==report["candidate_sha256"]==queue["same_artwork_candidate_sha256"]
    assert queue["distinct_artworks"]==187 and queue["station_references"]==263
    assert queue["rights_verified"] is False and queue["publication_allowed"] is False
    doc=strict_json(body)
    assert artwork_preflight(body,Path("radio-audit-source/objects/sha256"))==187
    # Negative test fixture only: NOT owner approval or a rights receipt.
    rights=encode(dict(schema_version=1,candidate_sha256=sha,reviewer="negative CI fixture",records=[]))
    config=dict(reviewed_commit=os.environ["GITHUB_SHA"],source_sha=report["baseline_sha256"],
                approved_sha=sha,approved_rights_sha=digest(rights),public_key=pin["public_key_base64"],
                key_id=pin["key_id"],expected_sequence=11,published_at=doc["generated_at"],
                activation_enabled=False)
    marker=dict(schema_version=1,reviewed_commit=config["reviewed_commit"],source_sha256=config["source_sha"],
                candidate_sha256=sha,rights_sha256=digest(rights),key_fingerprint=pin["public_key_sha256"],
                authorize_initial_production=False)
    loader=Mock(side_effect=AssertionError("private key access forbidden"))
    context=dict(repository=REPO,repository_id=REPO_ID,ref=CODE_REF,sha=config["reviewed_commit"],
                 event="workflow_dispatch",environment=ENVIRONMENTS["sign"])
    def attempt():
        return sign(body,rights,marker,Path("radio-audit-source/objects/sha256"),
                    config=config,context=context,load_key=loader)
    reject(attempt,"activation disabled")
    config["activation_enabled"]=True
    reject(attempt,"explicit exact cutover authorization")
    marker["authorize_initial_production"]=True
    reject(attempt,"incomplete artwork rights review")
    loader.assert_not_called()
    for role,env in ENVIRONMENTS.items():
        reject(lambda:preflight(body,rights,marker,config=config,context=dict(context,environment=env),role=role),
               "incomplete artwork rights review")
        reject(lambda:preflight(body,rights,marker,config=config,context=dict(context,environment="wrong"),role=role),
               "unexpected production execution context")
    # Exact existing artwork retention may only pass with a separate owner
    # marker. These temporary values test preflight only, never persist approval.
    from radio_production_cutover_guard import retention_scope,check_authorization
    retained=encode(dict(schema_version=2,candidate_sha256=sha,reviewer="CI simulation only",
          policy="retain_existing_artwork_pending_review",rights_verified=False,records=retention_scope(doc)))
    c=dict(config,approved_rights_sha=digest(retained))
    m=dict(marker,schema_version=2,rights_sha256=digest(retained),
           retain_existing_artwork_pending_review=True)
    auth={k:c[k] for k in ("reviewed_commit","source_sha","approved_sha","approved_rights_sha","public_key","key_id")}
    result=check_authorization(body,retained,m,**auth)
    assert result["owner_retained_artwork_count"]==187 and result["rights_verified"] is False
    assert result["owner_attested_artwork_count"]==0
    for role,env in ENVIRONMENTS.items():
        preflight(body,retained,m,config=c,context=dict(context,environment=env),role=role)
        reject(lambda:preflight(body,retained,dict(m,retain_existing_artwork_pending_review=False),
               config=c,context=dict(context,environment=env),role=role),"retention and cutover authorization")
    loader.assert_not_called()
    print("RADIO_REAL_V11_RETENTION_POLICY_SIMULATED",187,263,"rights_verified=false owner_approval=false")
    print("RADIO_CONTROLLER_REAL_V11_BLOCKED",sha,"187 images verified; no rights approval, key access, or publication")

if __name__=="__main__":
    main()
