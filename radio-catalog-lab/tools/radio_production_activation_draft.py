"""Prepare exact V11 retention receipt and disabled activation draft.

No credentials, authorization, signature or repository writes. The owner
requested retaining the existing artwork; this is not legal clearance.
"""
import os,zipfile
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_cutover_guard import retention_scope,RETAIN_SOURCE,RETAIN_CANDIDATE
from radio_production_controller import artwork_preflight

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    archive=root/"radio-activation-v11.zip"
    zip_sha="58d36b744ae6512c932cec5178ee8991024ef12e193a623d2199393b4a8ffcdf"
    if digest(archive.read_bytes())!=zip_sha:
        raise ValueError("unreviewed candidate artifact")
    with zipfile.ZipFile(archive) as z:
        body=z.read("unsigned-candidate.json")
        report=strict_json(z.read("report.json"))
    doc=strict_json(body)
    if digest(body)!=RETAIN_CANDIDATE or report["baseline_sha256"]!=RETAIN_SOURCE or report["candidate_sequence"]!=11:
        raise ValueError("unreviewed exact candidate")
    assert artwork_preflight(body,Path("radio-audit-source/objects/sha256"))==187
    scope=retention_scope(doc)
    assert len(scope)==187 and sum(len(r["station_ids"]) for r in scope)==263
    receipt=dict(schema_version=2,candidate_sha256=RETAIN_CANDIDATE,reviewer="Sarogal - requested retention of existing artwork; no legal clearance",
        policy="retain_existing_artwork_pending_review",rights_verified=False,records=scope)
    raw=encode(receipt)
    pin=strict_json(Path("radio-catalog-lab/production-public-pin.json").read_bytes())
    out=root/"radio-activation-draft"
    out.mkdir()
    (out/"production-rights.json").write_bytes(raw)
    config=dict(activation_enabled=False,reviewed_commit=os.environ["GITHUB_SHA"],source_sha=RETAIN_SOURCE,
          approved_sha=RETAIN_CANDIDATE,approved_rights_sha=digest(raw),public_key=pin["public_key_base64"],
          key_id=pin["key_id"],expected_sequence=11,published_at=doc["generated_at"],candidate_artifact_id=15298939110,
          candidate_zip_sha256=zip_sha,rights_commit=None,artwork_commit="85704d48a7f669de79265ff45b39027b55fe27af")
    marker=dict(schema_version=2,reviewed_commit=config["reviewed_commit"],source_sha256=RETAIN_SOURCE,
          candidate_sha256=RETAIN_CANDIDATE,rights_sha256=digest(raw),key_fingerprint=pin["public_key_sha256"],
          authorize_initial_production=False,retain_existing_artwork_pending_review=True)
    (out/"initial-config.disabled.json").write_bytes(encode(config))
    (out/"initial-marker.disabled.json").write_bytes(encode(marker))
    print("RADIO_ACTIVATION_DRAFT",dict(candidate_sha256=RETAIN_CANDIDATE,generated_at=doc["generated_at"],
          rights_sha256=digest(raw),images=187,references=263,activation_enabled=False,authorization=False))
    # Log only the public image/station scope, in bounded chunks for repository
    # preparation. No secrets or evidence/permission claims.
    for row in scope:
        print("RADIO_RETENTION_SCOPE",row["sha256"],",".join(row["station_ids"]))
if __name__=="__main__":
    main()
