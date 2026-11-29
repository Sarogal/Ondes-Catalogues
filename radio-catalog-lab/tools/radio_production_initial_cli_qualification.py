"""Positive initial CLI qualification on real V11 bytes with an ephemeral key.

All attestations are in-memory/temporary CI fixtures, not actual legal
evidence or owner authorization. No protected environment or network write.
"""
import base64,os,subprocess,sys,tempfile,zipfile
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat,PrivateFormat,BestAvailableEncryption
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_controller import REPO,REPO_ID,CODE_REF
from radio_production_controller_cli import main as controller_main
from radio_production_trust import verify_release
from radio_production_cutover_guard import check_authorization

def git(path,*args):
    return subprocess.check_output(["git","-C",str(path),*args],stderr=subprocess.PIPE,timeout=30).decode().strip()

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    archive=root/"radio-controller-v11.zip"
    artwork=Path("radio-audit-source").resolve()
    with zipfile.ZipFile(archive) as z:
        body=z.read("unsigned-candidate.json")
        report=strict_json(z.read("report.json"))
    doc=strict_json(body)
    sha=digest(body)
    assert sha=="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"
    assert report["candidate_sha256"]==sha and report["candidate_sequence"]==11
    assert report["publication_allowed"] is False
    key=Ed25519PrivateKey.generate()
    pub=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    public=base64.b64encode(pub).decode()
    fingerprint=digest(pub)
    kid="radio-prod-"+fingerprint[:24]
    assert fingerprint!="34731a702ab84930cea41e40cd07d8ac5dd563e1ff9a81345b3b77df1e7b9edd"
    groups={}
    for station in doc["stations"]:
        if station["logo"] is not None:
            groups.setdefault(station["logo"]["sha256"],[]).append(station["go_station_id"])
    assert len(groups)==187
    # Syntactic test fixtures only. Never uploaded or accepted as rights evidence.
    rights=encode(dict(schema_version=1,candidate_sha256=sha,reviewer="SIMULATION ONLY — NO LEGAL APPROVAL",
        records=[dict(sha256=h,station_ids=sorted(ids),basis="documented_license",
                      evidence_sha256=digest(("synthetic fixture "+h).encode()),
                      evidence_reference="synthetic CI fixture, NOT evidence") for h,ids in sorted(groups.items())]))
    with tempfile.TemporaryDirectory() as tmp:
        t=Path(tmp)
        rightsdir=t/"rights"
        rightsdir.mkdir()
        git(rightsdir,"init","-q")
        path=rightsdir/"radio-catalog-lab/activation/production-rights.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(rights)
        git(rightsdir,"add",".")
        git(rightsdir,"-c","user.name=CI fixture","-c","user.email=fixture@example.invalid","commit","-qm","Synthetic test only")
        c=dict(activation_enabled=True,reviewed_commit=os.environ["GITHUB_SHA"],source_sha=report["baseline_sha256"],
            approved_sha=sha,approved_rights_sha=digest(rights),public_key=public,key_id=kid,
            expected_sequence=11,published_at=doc["generated_at"],candidate_artifact_id=15298939110,
            candidate_zip_sha256=digest(archive.read_bytes()),rights_commit=git(rightsdir,"rev-parse","HEAD"),
            artwork_commit=git(artwork,"rev-parse","HEAD"))
        marker=dict(schema_version=1,reviewed_commit=c["reviewed_commit"],source_sha256=c["source_sha"],
            candidate_sha256=sha,rights_sha256=digest(rights),key_fingerprint=fingerprint,authorize_initial_production=True)
        env=dict(RADIO_PROD_INITIAL_CONFIG=encode(c).decode(),RADIO_PROD_INITIAL_MARKER=encode(marker).decode(),
            GITHUB_REPOSITORY=REPO,GITHUB_REPOSITORY_ID=str(REPO_ID),GITHUB_REF=CODE_REF,GITHUB_EVENT_NAME="workflow_dispatch",
            RADIO_PROD_ROLE_ENV="")
        args=["--unsigned",str(t/"unsigned"),"--artwork-source",str(artwork)]
        def invoke(role,extra=()):
            with patch.object(sys,"argv",["controller",role,*args,*extra]):
                controller_main()
        with patch.dict(os.environ,env),patch("radio_production_controller.FINGERPRINT",fingerprint):
            invoke("prepare",["--archive",str(archive),"--rights-source",str(rightsdir)])
            assert (t/"unsigned/body.json").read_bytes()==body
            os.environ["RADIO_PROD_ROLE_ENV"]="radio-prod-signing"
            with patch("radio_production_controller_cli.encrypted_key_loader",side_effect=AssertionError("no key during preflight")):
                invoke("check-sign")
            password=b"ephemeral CI password, not owner material"
            os.environ["RADIO_PROD_ENCRYPTED_KEY"]=key.private_bytes(Encoding.PEM,PrivateFormat.PKCS8,BestAvailableEncryption(password)).decode()
            os.environ["RADIO_PROD_PASSPHRASE"]=password.decode()
            invoke("sign",["--signed",str(t/"signed")])
            pointer=(t/"signed/pointer.json").read_bytes()
            receipt=verify_release(pointer,body,public_key=public,key_id=kid,expected_sha=sha,expected_sequence=11)
            assert receipt["signature_verified"] is True and receipt["publication_allowed"] is False
            assert "RADIO_PROD_ENCRYPTED_KEY" not in os.environ and "RADIO_PROD_PASSPHRASE" not in os.environ
        # Real production public pin was never substituted in persisted code.
        from radio_production_controller import FINGERPRINT
        assert FINGERPRINT!=fingerprint
    print("RADIO_INITIAL_CLI_POSITIVE_SIMULATION_OK",dict(sequence=11,artworks=187,real_candidate_sha256=sha,
          ephemeral_key=True,synthetic_rights_only=True,owner_authorization=False,remote_writes=False))

if __name__=="__main__":
    main()
