"""Fail-closed initial production authorization preflight.

Read-only. A review receipt is an owner attestation, not independent legal proof.
No signing, publication, environment mutation or default authorization.
"""
import re
from radio_daily_baseline_verify import strict_json, validate_shape
from radio_daily_v9_generator import digest
from radio_production_trust import validate_public_pin

SHA=re.compile(r"[a-f0-9]{64}")
OID=re.compile(r"[a-f0-9]{40}")
RETAIN_SOURCE="170386cc58f81e711e41f2526759a06693294e2226dfe115ce930a39ce5f1a5c"
RETAIN_CANDIDATE="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"
BASES={"documented_permission","documented_license","reviewed_applicable_legal_basis"}


def require_sha(value, pattern=SHA):
    if not isinstance(value,str) or not pattern.fullmatch(value):
        raise ValueError("invalid independently approved hash")
    return value


def check_authorization(body, rights_bytes, marker, *, reviewed_commit, source_sha,
                        approved_sha, approved_rights_sha, public_key, key_id):
    """Bind explicit authorization to independently pinned exact bytes.

    All anchors must come from protected configuration, not the candidate.
    The trusted reviewer must examine the underlying rights evidence separately.
    """
    require_sha(reviewed_commit,OID)
    require_sha(source_sha)
    require_sha(approved_sha)
    require_sha(approved_rights_sha)
    fingerprint=validate_public_pin(public_key,key_id)
    if not isinstance(body,bytes) or not 0<len(body)<=10485760 or digest(body)!=approved_sha:
        raise ValueError("unapproved catalogue bytes")
    if not isinstance(rights_bytes,bytes) or not 0<len(rights_bytes)<=10485760 or digest(rights_bytes)!=approved_rights_sha:
        raise ValueError("unapproved rights review bytes")
    doc=strict_json(body)
    validate_shape(doc)
    rights=strict_json(rights_bytes)
    # A different owner decision may preserve only the exact reviewed legacy
    # image inventory, without representing that rights have been established.
    # It is not a permission, a license, or automatic authorization.
    if isinstance(rights,dict) and rights.get("schema_version")==2:
        return check_retention(doc,rights,marker,reviewed_commit=reviewed_commit,
            source_sha=source_sha,approved_sha=approved_sha,
            approved_rights_sha=approved_rights_sha,fingerprint=fingerprint)
    if (not isinstance(marker,dict) or marker!={"schema_version":1,"reviewed_commit":reviewed_commit,
            "source_sha256":source_sha,"candidate_sha256":approved_sha,
            "rights_sha256":approved_rights_sha,"key_fingerprint":fingerprint,
            "authorize_initial_production":True}):
        raise ValueError("explicit exact cutover authorization required")
    if (not isinstance(rights,dict) or set(rights)!={"schema_version","candidate_sha256","reviewer","records"}
            or rights["schema_version"]!=1 or rights["candidate_sha256"]!=approved_sha
            or not isinstance(rights["reviewer"],str) or not rights["reviewer"].strip()
            or not isinstance(rights["records"],list)):
        raise ValueError("reviewed rights receipt required")
    expected={}
    for s in doc["stations"]:
        logo=s["logo"]
        if logo is not None:
            expected.setdefault(logo["sha256"],set()).add(s["go_station_id"])
    seen=set()
    for row in rights["records"]:
        if not isinstance(row,dict) or set(row)!={"sha256","station_ids","basis","evidence_sha256","evidence_reference"}:
            raise ValueError("invalid rights record")
        sha=require_sha(row["sha256"])
        if sha in seen or sha not in expected:
            raise ValueError("duplicate or unexpected rights record")
        ids=row["station_ids"]
        if not isinstance(ids,list) or not all(isinstance(x,str) for x in ids) or len(ids)!=len(set(ids)) or set(ids)!=expected[sha]:
            raise ValueError("rights station scope mismatch")
        if row["basis"] not in BASES:
            raise ValueError("unresolved artwork rights")
        require_sha(row["evidence_sha256"])
        if not isinstance(row["evidence_reference"],str) or not row["evidence_reference"].strip():
            raise ValueError("documented rights evidence required")
        seen.add(sha)
    if seen!=set(expected):
        raise ValueError("incomplete artwork rights review")
    return {"candidate_sha256":approved_sha,"rights_sha256":approved_rights_sha,
            "sequence":doc["release_sequence"],"key_fingerprint":fingerprint,
            "owner_attested_artwork_count":len(seen),"preflight_passed":True,
            "independent_legal_review_performed":False,"publication_performed":False}

def retention_scope(doc):
    expected={}
    for station in doc["stations"]:
        if station["logo"] is not None:
            expected.setdefault(station["logo"]["sha256"],[]).append(station["go_station_id"])
    return [{"sha256":sha,"station_ids":sorted(ids),"rights_state":"not_documented"}
            for sha,ids in sorted(expected.items())]

def check_retention(doc,receipt,marker,*,reviewed_commit,source_sha,approved_sha,
                    approved_rights_sha,fingerprint):
    if (source_sha!=RETAIN_SOURCE or approved_sha!=RETAIN_CANDIDATE
        or doc["release_sequence"]!=11):
        raise ValueError("retention policy restricted to exact existing V11 catalogue")
    expected=retention_scope(doc)
    if len(expected)!=187 or sum(len(row["station_ids"]) for row in expected)!=263:
        raise ValueError("unexpected existing artwork scope")
    if (set(receipt)!={"schema_version","candidate_sha256","reviewer","policy","rights_verified","records"}
        or receipt["schema_version"]!=2 or receipt["candidate_sha256"]!=approved_sha
        or not isinstance(receipt["reviewer"],str) or not receipt["reviewer"].strip()
        or receipt["policy"]!="retain_existing_artwork_pending_review"
        or receipt["rights_verified"] is not False or receipt["records"]!=expected):
        raise ValueError("exact existing artwork retention decision required")
    if marker!={"schema_version":2,"reviewed_commit":reviewed_commit,
            "source_sha256":source_sha,"candidate_sha256":approved_sha,
            "rights_sha256":approved_rights_sha,"key_fingerprint":fingerprint,
            "authorize_initial_production":True,
            "retain_existing_artwork_pending_review":True}:
        raise ValueError("explicit exact owner retention and cutover authorization required")
    return {"candidate_sha256":approved_sha,"rights_sha256":approved_rights_sha,
            "sequence":11,"key_fingerprint":fingerprint,
            "owner_attested_artwork_count":0,"owner_retained_artwork_count":len(expected),
            "rights_verified":False,"preflight_passed":True,
            "independent_legal_review_performed":False,"publication_performed":False}
