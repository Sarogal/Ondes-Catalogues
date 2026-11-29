"""Real V10/V11 durable journal restart rehearsal, local only."""
import base64,os,subprocess,tempfile,zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO
from radio_daily_v9_generator import digest
from radio_production_successor_controller import _sign_bytes
from radio_production_local_publication import public_files
from radio_production_successor_stage import successor_files
from radio_production_journal import Journal

def reject(callback,message):
    try:
        callback()
    except ValueError as exc:
        if message not in str(exc):
            raise
    else:
        raise AssertionError("journal did not fail closed")

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    old=(root/"radio-seed/unsigned-catalogue.json").read_bytes()
    with zipfile.ZipFile(root/"radio-controller-v11.zip") as z:
        new=z.read("unsigned-candidate.json")
    assert digest(old)=="170386cc58f81e711e41f2526759a06693294e2226dfe115ce930a39ce5f1a5c"
    assert digest(new)=="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"
    key=Ed25519PrivateKey.generate()
    pub=key.public_key().public_bytes_raw()
    pin=dict(public_key=base64.b64encode(pub).decode(),key_id="radio-prod-"+digest(pub)[:24])
    anchor=dict(pin,expected_sha=digest(old),expected_sequence=10)
    p10,_=_sign_bytes(old,anchor,key)
    p11,a11=_sign_bytes(new,anchor,key)
    objects=Path("radio-audit-source/objects/sha256")
    _,accepted,_=public_files(p10,old,objects,anchor=anchor)
    with tempfile.TemporaryDirectory() as temp:
        paths=[Path(temp)/n for n in ("journal.git","public.git")]
        for path in paths:
            subprocess.run(["git","init","--bare",str(path)],check=True,capture_output=True)
        source=LocalGitLabTransport(paths[1])
        def reopen():
            return Journal(LocalGitLabTransport(paths[0]),**pin,bootstrap_sequence=10,bootstrap_sha=digest(old))
        journal=reopen()
        m="1"*64
        state=journal.begin(ZERO,source,{},p10,old,objects,manifest_sha256=m)
        journal=reopen()
        pending=journal.resume(state,ZERO)
        assert pending["action"]=="transfer" and pending["pointer"]==p10
        first=pending["pending"]["release"]["commit"]
        # Local-only acceptance adapter exercises the journal contract. Never
        # used as remote evidence or attached to a production run.
        def simulated(p,ptr,body,anchor):
            return dict(remote_readback_verified=True,public_bytes_verified=True,signature_verified=True,
                        commit=p["release"]["commit"],sha256=digest(body),sequence=anchor["expected_sequence"],
                        length=len(body),public_key_sha256=digest(pub))
        reject(lambda:journal.accept(state,read_head=lambda:first,verify_independent=lambda *a:{}),"acceptance incomplete")
        state=journal.accept(state,read_head=lambda:first,verify_independent=simulated)
        journal=reopen()
        assert journal.accepted_snapshot(state,accepted,source)==(anchor,first)
        assert journal.resume(state,first)["action"]=="collect"
        previous=state
        state=journal.begin(state,source,accepted,p11,new,objects,manifest_sha256=m)
        journal=reopen()
        p=journal.resume(state,first)["pending"]
        assert journal.resume(state,p["resource_commit"])["action"]=="resume_transfer"
        final=p["release"]["commit"]
        assert journal.resume(state,final)["action"]=="readback"
        assert journal.resume(state,final)["body"]==new
        assert journal.begin(state,source,accepted,p11,new,objects,manifest_sha256=m)==state
        reject(lambda:journal.begin(state,source,accepted,p11,new,objects,manifest_sha256="2"*64),"must be resumed")
        reject(lambda:journal.resume(previous,first),"concurrency conflict")
        reject(lambda:journal.resume(state,"f"*40),"unknown production head")
        reject(lambda:journal.accept(state,read_head=lambda:p["resource_commit"],verify_independent=simulated),"final ref not visible")
        reject(lambda:journal.accept(state,read_head=lambda:final,verify_independent=lambda *a:dict(simulated(*a),public_bytes_verified=False)),"acceptance incomplete")
        state=journal.accept(state,read_head=lambda:final,verify_independent=simulated)
        journal=reopen()
        _,snapshot=successor_files(accepted,p11,new,objects,old_anchor=anchor,new_anchor=a11,
                                  bootstrap_sequence=10,bootstrap_sha=digest(old))
        assert journal.accepted_snapshot(state,snapshot,source)==(a11,final)
        assert journal.resume(state,final)["action"]=="collect"
        assert journal.source._git("rev-list","--count",state).strip()==b"4"
    print("RADIO_DURABLE_JOURNAL_LOCAL_OK",dict(restart=True,exact_pending_bytes=True,
          cas_conflict_blocked=True,unknown_head_blocked=True,incomplete_acceptance_blocked=True,
          accepted_sequence=11,simulated_acceptance=True,remote_writes=False))

if __name__=="__main__":
    main()
