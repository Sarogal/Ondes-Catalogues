"""Initial transaction orchestration rehearsal with real V11 and local Git only."""
import base64,os,subprocess,tempfile,zipfile
from pathlib import Path
from types import SimpleNamespace
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO
from radio_daily_v9_generator import digest
from radio_production_successor_controller import _sign_bytes
from radio_production_journal import Journal
from radio_production_journal_github import compare_and_swap,exact_args
from radio_production_initial_transaction import register,verify_pending,finalize
from radio_production_local_publication import public_files
from radio_production_public_acceptance import verify_public_distribution
from radio_production_github_readback import REF
from radio_production_state import STATE_REF
from radio_production_trust import BASE

def reject(callback,message):
    try:
        callback()
    except ValueError as exc:
        assert message in str(exc),str(exc)
    else:
        raise AssertionError("unsafe transaction accepted")

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    with zipfile.ZipFile(root/"radio-controller-v11.zip") as z:
        body=z.read("unsigned-candidate.json")
    assert digest(body)=="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"
    key=Ed25519PrivateKey.generate()
    pub=key.public_key().public_bytes_raw()
    pin=dict(public_key=base64.b64encode(pub).decode(),key_id="radio-prod-"+digest(pub)[:24])
    pointer,anchor=_sign_bytes(body,dict(pin,expected_sequence=11,expected_sha=digest(body)),key)
    objects=Path("radio-audit-source/objects/sha256")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        def bare(name):
            path=root/name
            subprocess.run(["git","init","--bare",str(path)],check=True,capture_output=True)
            return LocalGitLabTransport(path)
        def journal(source):
            return Journal(source,**pin,bootstrap_sequence=11,bootstrap_sha=digest(body),simulation=True)
        remote=journal(bare("remote.git"))
        publication=bare("public.git")
        def head():
            value=publication._git("rev-parse","--verify","--quiet",REF,allow_missing=True)
            return ZERO if value is None else value.decode().strip()
        class Adapter:
            def __init__(self,name):
                self.journal=journal(bare(name))
                self.loaded=remote.head()
                if self.loaded!=ZERO:
                    self.journal.source._git("fetch","--no-tags",str(remote.source.repository),
                                             STATE_REF+":"+STATE_REF)
            def head(self):
                return remote.head()
            def persist(self,old,new):
                assert old==self.loaded
                def push(args):
                    assert args==exact_args(old,new)
                    lease=STATE_REF+":"+("" if old==ZERO else old)
                    self.journal.source._git("push","--atomic","--force-with-lease="+lease,
                         str(remote.source.repository),new+":"+STATE_REF)
                compare_and_swap(self.journal,old,new,read_head=remote.head,
                                  read_snapshot=lambda c:remote.read(c)[1],execute=push)
                self.loaded=new
        kw=dict(anchor=anchor,manifest_sha256="a"*64,read_head=head)
        first=Adapter("first.git")
        reject(lambda:register(first,publication,pointer,body,objects,**dict(kw,read_head=lambda:"b"*40)),
               "production exists without pending journal")
        assert remote.head()==ZERO
        state,pending=register(first,publication,pointer,body,objects,**kw)
        assert remote.head()==state and head()==ZERO
        # A fresh runner recovers the exact transaction, before any publication.
        retry=Adapter("retry.git")
        assert register(retry,publication,pointer,body,objects,**kw)==(state,pending)
        reject(lambda:verify_pending(retry,publication,pointer,body,objects,**kw),"not independently visible")
        publication._git("update-ref",REF,pending["resource_commit"],ZERO)
        third=Adapter("third.git")
        assert register(third,publication,pointer,body,objects,**kw)==(state,pending)
        assert head()==pending["resource_commit"] and remote.head()==state
        final=pending["release"]["commit"]
        publication._git("update-ref",REF,final,pending["resource_commit"])
        reader=Adapter("reader.git")
        assert verify_pending(reader,publication,pointer,body,objects,**kw)==(state,pending)
        _,snapshot,_=public_files(pointer,body,objects,anchor=anchor)
        publication._verify_tree(final,snapshot)
        def fetch(url,size):
            assert url.startswith(BASE)
            data=publication._git("show",head()+":"+url.removeprefix(BASE))
            assert len(data)<=size
            return SimpleNamespace(status=200,effective_url=url,body=data)
        receipt=verify_public_distribution(pointer,body,snapshot,anchor=anchor,fetch=fetch)
        receipt.update(commit=final,remote_readback_verified=True,simulated=True,
                      pending_journal_commit=state,transaction_binding="a"*64,
                      controller_run_id=123,reviewed_commit="d"*40)
        writer=Adapter("writer.git")
        final_kw=dict(kw,run_id=123,reviewed_commit="d"*40)
        reject(lambda:finalize(writer,publication,pointer,body,objects,
               dict(receipt,controller_run_id=124),**final_kw),"reviewed workflow run")
        reject(lambda:finalize(writer,publication,pointer,body,objects,
               dict(receipt,public_bytes_verified=False),**final_kw),"acceptance incomplete")
        assert remote.head()==state
        accepted=finalize(writer,publication,pointer,body,objects,receipt,**final_kw)
        assert remote.head()==accepted and remote.read(accepted)[0]["accepted"]["sequence"]==11
        restart=Adapter("restart.git")
        assert finalize(restart,publication,pointer,body,objects,receipt,**final_kw)==accepted
        reject(lambda:register(restart,publication,pointer,body,objects,**kw),"already accepted")
    print("RADIO_INITIAL_TRANSACTION_LOCAL_OK",dict(journal_before_transfer=True,
          recovery=True,wrong_run_blocked=True,incomplete_receipt_blocked=True,
          idempotent_finalize=True,accepted_sequence=11,simulated=True,remote_writes=False))

if __name__=="__main__":
    main()
