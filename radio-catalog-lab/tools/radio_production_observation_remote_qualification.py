"""Real bare-to-bare private checkpoint contract rehearsal. No GitHub write."""
import os,zipfile,tempfile,subprocess
from pathlib import Path
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_observation_checkpoint import Checkpoint,REF
from radio_production_observation_remote import REPO,check_identity,persist,exact_args

def reject(fn,message):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc),str(exc)
    else:
        raise AssertionError("unsafe private checkpoint accepted")

def main():
    identity=dict(id=123,full_name=REPO,private=True,visibility="private",fork=False,archived=False,
                  permissions=dict(push=True))
    check_identity(identity,123,write=True)
    for bad in (dict(identity,private=False),dict(identity,visibility="public"),dict(identity,id=124),
                dict(identity,fork=True),dict(identity,full_name="Sarogal/Ondes-Catalogues")):
        reject(lambda:check_identity(bad,123,write=True),"identity mismatch")
    reject(lambda:check_identity(dict(identity,permissions={"push":False}),123,write=True),"permission absent")
    root=Path(os.environ["RUNNER_TEMP"])
    with zipfile.ZipFile(root/"successor-state.zip") as z:
        files={n:z.read(n) for n in NAMES}
        raw=z.read(MANIFEST)
    assert digest(raw)=="30d4ce9b9ccb6bdee008fcd0641d9944fb30a1ddc9dfda89ab4db48b26b70507"
    m=strict_json(raw)
    day=m["scan_date"]
    with tempfile.TemporaryDirectory() as tmp:
        def store(name):
            path=Path(tmp)/name
            subprocess.run(["git","init","--bare",str(path)],check=True,capture_output=True)
            return Checkpoint(LocalGitLabTransport(path),allowed_shas=[m["code_sha"]],simulation=True)
        local,remote=store("local.git"),store("remote.git")
        new=local.save(ZERO,files,raw,day=day,baseline_sha=m["baseline_sha256"],
                       run_id=m["source_run_id"],code_sha=m["code_sha"])
        attempts=[]
        def push(args):
            assert args==exact_args(ZERO,new)
            local.source._git("push","--atomic","--force-with-lease="+REF+":",
                              str(remote.source.repository),new+":"+REF)
            attempts.append(1)
            raise RuntimeError("lost acknowledgement")
        kw=dict(day=day,read_head=remote.head,read_snapshot=lambda commit:remote.read(commit,day=day),execute=push)
        assert persist(local,ZERO,new,**kw)["commit"]==new
        assert persist(local,ZERO,new,**kw)["resumed"]
        assert len(attempts)==1
        restored=store("fresh.git")
        restored.source._git("fetch","--no-tags",str(remote.source.repository),REF+":"+REF)
        assert restored.read(new,day="2026-12-30")[1]==files
        reject(lambda:persist(local,ZERO,new,**dict(kw,read_head=lambda:"a"*40)),"concurrency conflict")
        reject(lambda:persist(local,ZERO,new,**dict(kw,read_snapshot=lambda c:(None,{},None))),"readback mismatch")
    print("RADIO_PRIVATE_CHECKPOINT_LOCAL_OK",dict(reports=len(files),public_destination_refused=True,
          wrong_identity_refused=True,lost_ack_recovered=True,restored_after_retention=True,remote_writes=False))

if __name__=="__main__":
    main()
