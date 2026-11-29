"""Successor controller. No automatic activation, state write or credential lookup.

The accepted anchor is independently supplied by a trusted durable acceptance
store, never inferred from the mutable remote pointer. A pending transaction
must be resumed with the original signed bytes and predecessor.
"""
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_baseline_verify import FIELDS,strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_trust import verify_release,validate_public_pin
from radio_production_controller import artwork_preflight,REPO,REPO_ID,CODE_REF,FINGERPRINT
from radio_production_collection_archive import check_reports,NAMES
from radio_production_cutover_guard import require_sha,OID
from radio_production_daily_candidate import build_daily
from radio_daily_live_release_preview import qualify_operations
from radio_production_successor_stage import history,stage_successor,successor_files
from radio_production_github_executor import execute_successor
from radio_production_github_readback import ProductionReadback,ProductionJSONReader,REF
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_public_acceptance import verify_production_https
from radio_stream_recheck_ledger import parse_day

ROLES={"prepare":"radio-prod-observations-read","requalify":"radio-prod-observations-read","finalize":"radio-prod-transport","sign":"radio-prod-signing","transport":"radio-prod-transport","readback":"radio-prod-readback"}
REPORTS=dict(discovery="candidates.json",dossiers="qualification-dossiers.json",
             maintenance="maintenance-preview.json",repair="repair-preview.json",
             confirmation="repair-confirmation-preview.json",status="status-transition-preview.json",
             logo_maintenance="logo-maintenance-preview.json",missing_logo="missing-logo-preview.json")

def role_gate(config,context,role):
    if config.get("successors_enabled") is not True:
        raise ValueError("unattended successors disabled")
    if validate_public_pin(config["public_key"],config["key_id"])!=FINGERPRINT:
        raise ValueError("unexpected owner production key")
    sha=require_sha(config["reviewed_commit"],OID)
    if context!=dict(repository=REPO,repository_id=REPO_ID,ref=CODE_REF,sha=sha,
                     event="workflow_dispatch",environment=ROLES[role]):
        raise ValueError("unreviewed successor execution context")

def accepted_release(files,*,anchor,bootstrap_sequence,bootstrap_sha):
    history(files,anchor=anchor,bootstrap_sequence=bootstrap_sequence,bootstrap_sha=bootstrap_sha)
    return files["pointer.json"],files["releases/"+anchor["expected_sha"]+".json"]

def qualify(pointer,body,files,manifest_bytes,*,anchor,day,expected_manifest_sha,
            expected_run_id,expected_code_sha):
    """Rebuild live strict gates; archived observations alone never authorize."""
    verify_release(pointer,body,**anchor)
    day=parse_day(day)
    require_sha(expected_code_sha,OID)
    require_sha(expected_manifest_sha)
    if type(expected_run_id) is not int or expected_run_id<1:
        raise ValueError("invalid reviewed collection run")
    if digest(manifest_bytes)!=expected_manifest_sha:
        raise ValueError("unapproved collection manifest")
    manifest=strict_json(manifest_bytes)
    expected=dict(schema_version=1,mode="isolated_unsigned_rehearsal",
        baseline_sha256=anchor["expected_sha"],scan_date=day,source_run_id=expected_run_id,
        code_sha=expected_code_sha,publication_allowed=False,
        files={n:dict(sha256=digest(b),length=len(b)) for n,b in sorted(files.items())})
    if manifest!=expected or set(files)!=set(NAMES):
        raise ValueError("collection manifest or baseline mismatch")
    check_reports(files,sha=anchor["expected_sha"],day=day)
    results,operations=qualify_operations(pointer,body,anchor=anchor,day=day,allow_logo=False,
        **{k:strict_json(files[v]) for k,v in REPORTS.items()})
    candidate,report=build_daily(pointer,body,anchor=anchor,day=day,operations=operations)
    return candidate,dict(report,strict_gate_results=results,collection_run=expected_run_id,
                         collection_manifest_sha256=expected_manifest_sha)

def _sign_bytes(body,anchor,key):
    if not isinstance(key,Ed25519PrivateKey):
        raise ValueError("protected Ed25519 key required")
    public=base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii")
    if public!=anchor["public_key"]:
        raise ValueError("private key mismatch")
    doc=strict_json(body)
    sha=digest(body)
    kid=anchor["key_id"]
    p=dict(schema_version=1,catalog_id="grosses-ondes-radio",release_sequence=doc["release_sequence"],
        published_at=doc["generated_at"],content_sha256=sha,content_length=len(body),
        content_path="releases/"+sha+".json")
    msg=("GO-RADIO-CATALOG-POINTER-V1\n"+"".join(str(p[k])+"\n" for k in FIELDS)+kid+"\n").encode()
    p["signature"]=dict(algorithm="Ed25519",key_id=kid,signature_base64=base64.b64encode(key.sign(msg)).decode())
    result=encode(p)
    new=dict(anchor,expected_sha=sha,expected_sequence=doc["release_sequence"])
    verify_release(result,body,**new)
    return result,new

def sign_successor(accepted,proposed,objects,files,manifest_bytes,*,anchor,bootstrap_sequence,
                   bootstrap_sha,accepted_commit,config,context,load_key,**evidence):
    role_gate(config,context,"sign")
    require_sha(accepted_commit,OID)
    if any(anchor[k]!=config[k] for k in ("public_key","key_id")):
        raise ValueError("accepted trust pin mismatch")
    pointer,body=accepted_release(accepted,anchor=anchor,bootstrap_sequence=bootstrap_sequence,
                                 bootstrap_sha=bootstrap_sha)
    candidate,report=qualify(pointer,body,files,manifest_bytes,anchor=anchor,**evidence)
    if candidate!=proposed:
        raise ValueError("fresh qualification differs from proposed bytes")
    if candidate is None:
        return None,None,dict(report,accepted_commit=accepted_commit,signature_created=False)
    artwork_preflight(candidate,objects)
    # Only the exact live-rebuilt delta reaches the protected key loader.
    signed,new=_sign_bytes(candidate,anchor,load_key())
    successor_files(accepted,signed,candidate,objects,old_anchor=anchor,new_anchor=new,
                    bootstrap_sequence=bootstrap_sequence,bootstrap_sha=bootstrap_sha)
    return signed,new,dict(report,accepted_commit=accepted_commit,signature_created=True)

def transfer(source,accepted,pointer,body,objects,*,accepted_commit,config,context,write_token,**anchors):
    role_gate(config,context,"transport")
    if any(a[k]!=config[k] for a in (anchors["old_anchor"],anchors["new_anchor"]) for k in ("public_key","key_id")):
        raise ValueError("successor trust pin mismatch")
    resource,final=stage_successor(source,accepted_commit,accepted,pointer,body,objects,**anchors)
    def reader():
        return ProductionReadback(ProductionJSONReader(token=write_token,max_seconds=600))
    return execute_successor(source,accepted,pointer,body,objects,accepted_commit=accepted_commit,
        resource_commit=resource,final_commit=final,read_head=lambda d,r:reader().read_head(d,r),
        read_tree=lambda d,c:reader().read_tree(d,c),write_token=write_token,authorized=True,**anchors)

def accept(source,accepted,pointer,body,objects,*,accepted_commit,config,context,read_token,**anchors):
    role_gate(config,context,"readback")
    if any(a[k]!=config[k] for a in (anchors["old_anchor"],anchors["new_anchor"]) for k in ("public_key","key_id")):
        raise ValueError("successor trust pin mismatch")
    resource,final=stage_successor(source,accepted_commit,accepted,pointer,body,objects,**anchors)
    _,expected=successor_files(accepted,pointer,body,objects,**anchors)
    def reader():
        return ProductionReadback(ProductionJSONReader(token=read_token,max_seconds=600))
    def head():
        return reader().read_head(DESTINATION,REF)
    if head()!=final or reader().read_tree(DESTINATION,final)!=expected or head()!=final:
        raise ValueError("successor independent Git readback mismatch")
    receipt=verify_production_https(pointer,body,expected,anchor=anchors["new_anchor"])
    if head()!=final:
        raise ValueError("successor ref changed during HTTPS acceptance")
    return dict(receipt,commit=final,accepted_commit=accepted_commit,resource_commit=resource,
                remote_readback_verified=True,state_written=False,publication_allowed=False)
