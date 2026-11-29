"""Local Git successor orchestration qualification with real V10/V11 bytes."""
import os,base64,zipfile,subprocess,tempfile
from pathlib import Path
from types import SimpleNamespace
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO
from radio_daily_v9_generator import digest
from radio_production_successor_controller import _sign_bytes
from radio_production_journal import Journal
from radio_production_local_publication import public_files
from radio_production_successor_stage import successor_files
from radio_production_successor_transaction import inspect,register,pending_from_context,verify_pending,finalize
from radio_production_public_acceptance import verify_public_distribution
from radio_production_github_readback import REF
from radio_production_trust import BASE

def reject(call,message):
    try:
        call()
    except ValueError as exc:
        assert message in str(exc),str(exc)
    else:
        raise AssertionError("unsafe successor accepted")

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
    a10=dict(pin,expected_sha=digest(old),expected_sequence=10)
    p10,_=_sign_bytes(old,a10,key)
    p11,a11=_sign_bytes(new,a10,key)
    objects=Path("radio-audit-source/objects/sha256")
    _,accepted,_=public_files(p10,old,objects,anchor=a10)
    _,visible=successor_files(accepted,p11,new,objects,old_anchor=a10,new_anchor=a11,
                              bootstrap_sequence=10,bootstrap_sha=digest(old))
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        def bare(name):
            path=root/name
            subprocess.run(["git","init","--bare",str(path)],check=True,capture_output=True)
            return LocalGitLabTransport(path)
        journal_source=bare("journal.git")
        source=bare("publication.git")
        def journal():
            return Journal(journal_source,**pin,bootstrap_sequence=10,bootstrap_sha=digest(old),simulation=True)
        j=journal()
        state=j.begin(ZERO,source,{},p10,old,objects,manifest_sha256="a"*64)
        initial=j.resume(state,ZERO)["pending"]
        source._git("update-ref",REF,initial["resource_commit"],ZERO)
        first=initial["release"]["commit"]
        source._git("update-ref",REF,first,initial["resource_commit"])
        def head():
            return source._git("rev-parse",REF).decode().strip()
        def receipt(p,ptr,body,anchor,files):
            source._verify_tree(p["release"]["commit"],files)
            def fetch(url,size):
                data=source._git("show",head()+":"+url.removeprefix(BASE))
                assert url.startswith(BASE) and len(data)<=size
                return SimpleNamespace(status=200,effective_url=url,body=data)
            return dict(verify_public_distribution(ptr,body,files,anchor=anchor,fetch=fetch),
                        remote_readback_verified=True,simulated=True,commit=head())
        state=j.accept(state,read_head=head,verify_independent=lambda *args:receipt(*args,accepted))
        class Adapter:
            def __init__(self):
                self.journal=journal()
                self.loaded=self.journal.head()
            def head(self):
                return self.journal.head()
            def persist(self,old,new):
                assert self.loaded==old and self.head()==new
                self.loaded=new
        def tree(commit):
            assert commit==first
            source._verify_tree(commit,accepted)
            return accepted
        def context(remote):
            return inspect(remote,source,read_head=head,read_tree=tree)
        remote=Adapter()
        ctx=context(remote)
        assert ctx["action"]=="collect"
        kw=dict(manifest_sha256="b"*64,read_head=head)
        state,pending,anchors=register(remote,source,ctx,p11,new,objects,**kw)
        assert head()==first and remote.loaded==state
        remote=Adapter()
        ctx=context(remote)
        assert ctx["action"]=="transfer"
        assert pending_from_context(remote,source,ctx,objects)[:2]==(p11,new)
        reject(lambda:register(remote,source,ctx,p11,new,objects,**dict(kw,manifest_sha256="c"*64)),
               "must be resumed")
        source._git("update-ref",REF,pending["resource_commit"],first)
        remote=Adapter()
        ctx=context(remote)
        assert ctx["action"]=="resume_transfer"
        assert pending_from_context(remote,source,ctx,objects)[0]==p11
        reject(lambda:verify_pending(remote,source,ctx,p11,new,objects,**kw),"not visible")
        final=pending["release"]["commit"]
        source._git("update-ref",REF,final,pending["resource_commit"])
        remote=Adapter()
        ctx=context(remote)
        assert ctx["action"]=="readback"
        assert verify_pending(remote,source,ctx,p11,new,objects,**kw)[0]==pending
        proof=receipt(pending,p11,new,a11,visible)
        proof.update(controller_run_id=123,reviewed_commit="d"*40,transaction_binding="b"*64,
                     pending_journal_commit=state,accepted_commit=first,resource_commit=pending["resource_commit"])
        fk=dict(kw,run_id=123,reviewed_commit="d"*40)
        reject(lambda:finalize(remote,source,ctx,p11,new,objects,dict(proof,controller_run_id=124),**fk),"run binding")
        reject(lambda:finalize(remote,source,ctx,p11,new,objects,dict(proof,public_bytes_verified=False),**fk),"acceptance incomplete")
        result=finalize(remote,source,ctx,p11,new,objects,proof,**fk)
        assert remote.journal.read(result)[0]["accepted"]["sequence"]==11
        remote=Adapter()
        assert finalize(remote,source,ctx,p11,new,objects,proof,**fk)==result
        def next_tree(commit):
            assert commit==final
            source._verify_tree(commit,visible)
            return visible
        assert inspect(remote,source,read_head=head,read_tree=next_tree)["action"]=="collect"
    print("RADIO_SUCCESSOR_TRANSACTION_LOCAL_OK",dict(journal_before_transfer=True,
          recovered_without_signing=True,exact_pending_bytes=True,wrong_receipt_blocked=True,
          finalization_idempotent=True,next_collection_ready=True,simulated=True,remote_writes=False))

if __name__=="__main__":
    main()
