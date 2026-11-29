"""Read-only independent verification of the current collection checkpoint."""
import datetime,os
from pathlib import Path
from radio_daily_v9_generator import digest
from radio_production_controller_cli import bounded
from radio_production_dynamic_collection_cli import config,SEED_CODE
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_observation_remote import PrivateCheckpoint,REPO_ID
from radio_daily_baseline_verify import strict_json

def main():
    c=config()
    token=os.environ.pop("RADIO_OBSERVATIONS_READ_TOKEN")
    root=Path(os.environ["RUNNER_TEMP"])/"collection-checkpoint"
    if root.is_symlink() or {p.name for p in root.iterdir()}!=set(NAMES)|{MANIFEST}:
        raise ValueError("unexpected collection checkpoint inventory")
    files={n:bounded(root/n,12*1024*1024) for n in NAMES}
    raw=bounded(root/MANIFEST,65536)
    m=strict_json(raw)
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if m["source_run_id"]!=int(os.environ["GITHUB_RUN_ID"]) or m["code_sha"]!=c["reviewed_commit"]:
        raise ValueError("readback source run mismatch")
    with PrivateCheckpoint(repo_id=REPO_ID,read_token=token,allowed_shas={c["reviewed_commit"],*c["reviewed_previous_shas"],SEED_CODE},day=day) as remote:
        meta,stored,manifest=remote.store.read(remote.loaded,day=day)
        if meta is None or files!=stored or raw!=manifest or remote.head()!=remote.loaded:
            raise ValueError("independent observation checkpoint readback mismatch")
        print("RADIO_PRIVATE_OBSERVATIONS_INDEPENDENT_OK",remote.loaded,digest(raw),len(files))

if __name__=="__main__":
    main()
