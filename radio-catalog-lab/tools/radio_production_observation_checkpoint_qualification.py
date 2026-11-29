"""Durability qualification with the exact real collection archive, no remote writes."""
import os,zipfile,tempfile,subprocess
from pathlib import Path
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_observation_checkpoint import Checkpoint,select_checkpoint,REF

def reject(fn,message):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc),str(exc)
    else:
        raise AssertionError("unsafe checkpoint accepted")

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    with zipfile.ZipFile(root/"successor-state.zip") as z:
        assert len(z.namelist())==len(set(z.namelist())) and set(z.namelist())==set(NAMES)|{MANIFEST}
        files={n:z.read(n) for n in NAMES}
        raw=z.read(MANIFEST)
    assert digest(raw)=="30d4ce9b9ccb6bdee008fcd0641d9944fb30a1ddc9dfda89ab4db48b26b70507"
    m=strict_json(raw)
    day=m["scan_date"]
    code=m["code_sha"]
    sha=m["baseline_sha256"]
    run=m["source_run_id"]
    kw=dict(day=day,baseline_sha=sha,run_id=run,code_sha=code)
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"observations.git"
        subprocess.run(["git","init","--bare",str(path)],check=True,capture_output=True)
        def reopen(simulation=True):
            return Checkpoint(LocalGitLabTransport(path),allowed_shas=[code],simulation=simulation)
        store=reopen()
        state=store.save(ZERO,files,raw,**kw)
        # Fresh process/repository instance, no Actions archive dependency.
        store=reopen()
        selected,manifest=select_checkpoint(store,state,day="2026-12-30",
                      latest_successful=dict(id=run,head_sha=code),baseline_sha=sha)
        assert selected==files and manifest==m
        assert store.save(state,files,raw,**kw)==state
        reject(lambda:store.read(ZERO,day=day),"concurrency conflict")
        reject(lambda:reopen(False).read(state,day=day),"identity or mode mismatch")
        reject(lambda:select_checkpoint(store,state,day=day,latest_successful=dict(id=run+1,head_sha=code),
                  baseline_sha=sha),"differs from latest")
        reject(lambda:store.save(state,dict(files,**{"ledger.json":b"tampered"}),raw,**kw),"damaged")
        next_raw=encode(dict(m,source_run_id=run+1))
        next_state=store.save(state,files,next_raw,**dict(kw,run_id=run+1))
        reject(lambda:store.save(next_state,files,raw,**kw),"rollback")
        assert store.source._git("rev-list","--count",next_state).strip()==b"2"
    print("RADIO_OBSERVATION_CHECKPOINT_LOCAL_OK",dict(reports=len(files),manifest_sha256=digest(raw),
           restored_after_31_days=True,exact_bytes=True,stale_checkpoint_blocked=True,rollback_blocked=True,
           simulation_isolated=True,remote_writes=False))

if __name__=="__main__":
    main()
