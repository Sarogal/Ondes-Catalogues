"""One-time private seed archival, never a production release or qualification.

Preserve exact previously qualified unsigned V10 observations for the first
V11 collection only. A newer checkpoint is never overwritten.
"""
import datetime,os,sys,zipfile
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_production_controller import REPO,REPO_ID,CODE_REF
from radio_production_dynamic_collection_cli import SEED_CODE,SEED_RUN,SEED_MANIFEST,SEED_DIGEST
from radio_production_observation_remote import PrivateCheckpoint,REPO_ID as OBS_ID
from radio_production_observation_checkpoint import validate_archive
from radio_production_collection_archive import NAMES,MANIFEST

def main():
    if (os.environ["GITHUB_REPOSITORY"]!=REPO or int(os.environ["GITHUB_REPOSITORY_ID"])!=REPO_ID
        or os.environ["GITHUB_REF"]!=CODE_REF or os.environ["GITHUB_EVENT_NAME"]!="push"):
        raise ValueError("unexpected seed archival context")
    if sys.argv[1:] not in (["write"],["readback"]):
        raise ValueError("explicit seed archival role required")
    write=sys.argv[1]=="write"
    role="radio-prod-observations-write" if write else "radio-prod-observations-read"
    if os.environ.get("RADIO_PROD_ROLE_ENV")!=role:
        raise ValueError("unexpected seed archival environment")
    path=Path(os.environ["RUNNER_TEMP"])/"seed-observations.zip"
    if not 0<path.stat().st_size<=32*1024*1024 or "sha256:"+digest(path.read_bytes())!=SEED_DIGEST:
        raise ValueError("unreviewed seed archive")
    with zipfile.ZipFile(path) as z:
        if len(z.namelist())!=len(set(z.namelist())) or set(z.namelist())!=set(NAMES)|{MANIFEST}:
            raise ValueError("seed archive inventory mismatch")
        if any(not 0<z.getinfo(n).file_size<=12*1024*1024 for n in z.namelist()):
            raise ValueError("seed archive entry budget")
        raw=z.read(MANIFEST)
        files={n:z.read(n) for n in NAMES}
    if digest(raw)!=SEED_MANIFEST:
        raise ValueError("unreviewed seed manifest")
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    m=validate_archive(files,raw,day=day,allowed_shas={SEED_CODE})
    if (m["source_run_id"]!=SEED_RUN or m["baseline_sha256"]!="170386cc58f81e711e41f2526759a06693294e2226dfe115ce930a39ce5f1a5c"):
        raise ValueError("seed source identity mismatch")
    token=os.environ.pop("RADIO_OBSERVATIONS_SEED_TOKEN")
    with PrivateCheckpoint(repo_id=OBS_ID,read_token=token,write_token=token if write else None,
                           authorized=write,allowed_shas={SEED_CODE},day=day) as remote:
        meta,prior,prior_raw=remote.store.read(remote.loaded,day=day)
        if meta is not None and (meta["source_run_id"]!=SEED_RUN or prior_raw!=raw or prior!=files):
            raise ValueError("existing checkpoint is not the exact seed")
        if write:
            # Exact existing seed is idempotent. Never create a replacement
            # commit after a successful push followed by failed verification.
            result=remote.save(files,raw,baseline_sha=m["baseline_sha256"],run_id=SEED_RUN,code_sha=SEED_CODE)
            print("RADIO_PRIVATE_SEED_SAVED",result["commit"],digest(raw),len(files))
        else:
            if meta is None or remote.head()!=remote.loaded:
                raise ValueError("private seed missing or changed")
            print("RADIO_PRIVATE_SEED_INDEPENDENT_OK",remote.loaded,digest(raw),len(files))

if __name__=="__main__":
    main()
