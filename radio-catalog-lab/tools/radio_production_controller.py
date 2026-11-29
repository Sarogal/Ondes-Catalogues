"""Initial production controller, dormant until protected workflows are reviewed.

Inputs are separate from protected configuration. No secret discovery, default
authorization, scheduler or branch creation. Each role revalidates exact bytes.
"""
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_daily_logo_plan import EXTENSIONS
from radio_daily_publication_simulator import check_logo
from radio_artwork_negative_evidence import reject_reason
from radio_production_artwork_audit import PRODUCTION_BASE
from radio_production_cutover_guard import check_authorization, require_sha, OID
from radio_production_initial_signer import sign_initial
from radio_production_trust import validate_public_pin
from radio_production_local_publication import public_files
from radio_production_deterministic_stage import stage_initial
from radio_production_github_executor import execute_initial
from radio_production_github_readback import REF, ProductionReadback, ProductionJSONReader
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_public_acceptance import verify_production_https

REPO = "Sarogal/Ondes-Catalogues"
REPO_ID = 1438875064
CODE_REF = "refs/heads/feature/radio-production-controller-20261129"
FINGERPRINT = "34731a702ab84930cea41e40cd07d8ac5dd563e1ff9a81345b3b77df1e7b9edd"
ENVIRONMENTS = {"prepare": "", "sign": "radio-prod-signing", "transport": "radio-prod-transport",
                "readback": "radio-prod-readback", "finalize": "radio-prod-transport"}


def preflight(body, rights, marker, *, config, context, role):
    """Protected caller supplies config independently of the unsigned bundle.

    The workflow must enforce the environment and permission boundary; Python
    context checks are defense in depth, not GitHub environment protection.
    """
    if role not in ENVIRONMENTS:
        raise ValueError("unknown production role")
    commit = require_sha(config["reviewed_commit"], OID)
    if context != dict(repository=REPO, repository_id=REPO_ID, ref=CODE_REF,
                       sha=commit, event="workflow_dispatch", environment=ENVIRONMENTS[role]):
        raise ValueError("unexpected production execution context")
    if config.get("activation_enabled") is not True:
        raise ValueError("production activation disabled")
    if validate_public_pin(config["public_key"], config["key_id"]) != FINGERPRINT:
        raise ValueError("unexpected owner production key")
    authorization = {k:config[k] for k in ("reviewed_commit","source_sha",
                     "approved_sha","approved_rights_sha","public_key","key_id")}
    receipt = check_authorization(body, rights, marker, **authorization)
    if type(config["expected_sequence"]) is not int or receipt["sequence"] != config["expected_sequence"]:
        raise ValueError("unapproved production sequence")
    if strict_json(body)["generated_at"] != config["published_at"]:
        raise ValueError("unapproved production timestamp")
    anchor = dict(public_key=config["public_key"], key_id=config["key_id"],
                  expected_sha=config["approved_sha"], expected_sequence=config["expected_sequence"])
    return authorization, anchor


def artwork_preflight(body, objects):
    """Check exact referenced images before any private key loader is called."""
    verified = {}
    for station in strict_json(body)["stations"]:
        logo = station["logo"]
        if logo is None:
            continue
        name = logo["sha256"]+"."+EXTENSIONS[logo["mime_type"]]
        if logo["url"] != PRODUCTION_BASE+name or reject_reason(logo["sha256"],logo["url"]):
            raise ValueError("unapproved artwork namespace or negative evidence")
        path = Path(objects)/name
        if name not in verified:
            if path.is_symlink() or not path.is_file() or path.stat().st_size != logo["byte_size"]:
                raise ValueError("missing or invalid production artwork")
            verified[name] = path.read_bytes()
        check_logo(logo, verified[name])
    return len(verified)


def sign(body, rights, marker, objects, *, config, context, load_key):
    authorization, anchor = preflight(body, rights, marker, config=config, context=context, role="sign")
    artwork_preflight(body, objects)
    pointer, receipt = sign_initial(body, rights, marker, authorization=authorization,
        load_key=load_key, expected_sequence=anchor["expected_sequence"], published_at=config["published_at"])
    public_files(pointer, body, objects, anchor=anchor)
    return pointer, receipt


def transport(source, pointer, body, rights, marker, objects, *, config, context, write_token):
    _, anchor = preflight(body, rights, marker, config=config, context=context, role="transport")
    resource, final = stage_initial(source, pointer, body, objects, anchor=anchor)
    # Writer token is used in this job only; new reader budgets are independent
    # for each tree check to avoid a cumulative budget on exact retry.
    reader = lambda: ProductionReadback(ProductionJSONReader(token=write_token,max_seconds=600))
    return execute_initial(source, pointer, body, objects, anchor=anchor,
        resource_commit=resource, final_commit=final,
        read_head=lambda dest,ref: reader().read_head(dest,ref),
        read_tree=lambda dest,commit: reader().read_tree(dest,commit),
        write_token=write_token,authorized=True)


def readback(source, pointer, body, rights, marker, objects, *, config, context, read_token):
    _, anchor = preflight(body, rights, marker, config=config, context=context, role="readback")
    _, expected = stage_initial(source,pointer,body,objects,anchor=anchor)
    _, visible, _ = public_files(pointer,body,objects,anchor=anchor)
    def reader():
        return ProductionReadback(ProductionJSONReader(token=read_token,max_seconds=600))
    def head():
        return reader().read_head(DESTINATION,REF)
    if head()!=expected or reader().read_tree(DESTINATION,expected)!=visible or head()!=expected:
        raise ValueError("independent production Git readback mismatch")
    receipt=verify_production_https(pointer,body,visible,anchor=anchor)
    if head()!=expected:
        raise ValueError("production ref changed during public readback")
    return dict(receipt,commit=expected,remote_readback_verified=True,
                activation_receipt_verified=True,publication_allowed=False)
