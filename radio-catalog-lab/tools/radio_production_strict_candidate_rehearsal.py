"""Strict candidate rehearsal from previously collected production evidence.

Use a temporary Ed25519 key solely to exercise the actual verification
pipeline with real V10 catalogue bytes. No durable signature or publication.
Artwork operations remain held pending independent rights evidence.
"""
import base64
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from radio_daily_baseline_verify import FIELDS,strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_collection_archive import NAMES,check_reports
from radio_daily_live_release_preview import qualify_operations
from radio_production_daily_candidate import build_daily

def rehearse(raw,files,*,expected_sha):
    if digest(raw)!=expected_sha:
        raise ValueError("exact seed required")
    doc=strict_json(raw)
    day=strict_json(files["candidates.json"])["scanDate"]
    check_reports(files,sha=expected_sha,day=day)
    key=Ed25519PrivateKey.generate()
    pub=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    kid="radio-prod-"+digest(pub)[:24]
    p=dict(schema_version=1,catalog_id="grosses-ondes-radio",release_sequence=doc["release_sequence"],
           published_at=doc["generated_at"],content_sha256=expected_sha,content_length=len(raw),
           content_path="releases/"+expected_sha+".json")
    message=("GO-RADIO-CATALOG-POINTER-V1\n"+"".join(str(p[k])+"\n" for k in FIELDS)+kid+"\n").encode()
    p["signature"]=dict(algorithm="Ed25519",key_id=kid,signature_base64=base64.b64encode(key.sign(message)).decode())
    pointer=encode(p)
    anchor=dict(expected_sha=expected_sha,expected_sequence=doc["release_sequence"],
                public_key=base64.b64encode(pub).decode(),key_id=kid)
    names=dict(discovery="candidates.json",dossiers="qualification-dossiers.json",
               maintenance="maintenance-preview.json",repair="repair-preview.json",
               confirmation="repair-confirmation-preview.json",status="status-transition-preview.json",
               logo_maintenance="logo-maintenance-preview.json",missing_logo="missing-logo-preview.json")
    results,operations=qualify_operations(pointer,raw,anchor=anchor,day=day,allow_logo=False,
        **{k:strict_json(files[v]) for k,v in names.items()})
    candidate,report=build_daily(pointer,raw,anchor=anchor,day=day,operations=operations)
    return candidate,dict(report,strict_gate_results=results,ephemeral_test_signature=True,
        live_gate_invoked=True,production_signature_created=False,publication_allowed=False)
