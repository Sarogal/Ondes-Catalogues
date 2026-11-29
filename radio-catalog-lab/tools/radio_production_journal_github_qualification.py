"""Exercise actual bare-to-bare Git journal CAS, no production network."""
import base64,os,subprocess,tempfile,zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_git_lab_transport import LocalGitLabTransport,ZERO
from radio_daily_v9_generator import digest
from radio_production_successor_controller import _sign_bytes
from radio_production_journal import Journal
from radio_production_journal_github import compare_and_swap,exact_args
from radio_production_state import STATE_REF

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
        tmp=Path(tmp)
        def bare(name):
            path=tmp/name
            subprocess.run(["git","init","--bare",str(path)],check=True,capture_output=True)
            return LocalGitLabTransport(path)
        def journal(source):
            return Journal(source,**pin,bootstrap_sequence=11,bootstrap_sha=digest(body),simulation=True)
        local=journal(bare("local.git"))
        remote=journal(bare("remote.git"))
        publication=bare("publication.git")
        staged=local.begin(ZERO,publication,{},pointer,body,objects,manifest_sha256="a"*64)
        def read_snapshot(commit):
            return remote.read(commit)[1]
        calls=[]
        def push(args):
            assert args==exact_args(ZERO,staged)
            local.source._git("-c","protocol.allow=never","-c","protocol.file.allow=always",
                "push","--atomic","--force-with-lease="+STATE_REF+":","--",
                str(remote.source.repository),staged+":"+STATE_REF)
            calls.append(1)
            raise RuntimeError("simulate lost acknowledgement")
        kw=dict(read_head=remote.head,read_snapshot=read_snapshot,execute=push)
        assert compare_and_swap(local,ZERO,staged,**kw)["commit"]==staged
        assert compare_and_swap(local,ZERO,staged,**kw)["resumed"]
        assert len(calls)==1
        reopened=journal(bare("reopened.git"))
        reopened.source._git("fetch","--no-tags",str(remote.source.repository),STATE_REF+":"+STATE_REF)
        resumed=reopened.resume(staged,ZERO)
        assert resumed["pointer"]==pointer and resumed["body"]==body and resumed["action"]=="transfer"
        for override,message in ((dict(read_head=lambda:"b"*40),"concurrency conflict"),
                                 (dict(read_snapshot=lambda commit:{}),"readback mismatch")):
            try:
                compare_and_swap(local,ZERO,staged,**dict(kw,**override))
            except ValueError as exc:
                assert message in str(exc)
            else:
                raise AssertionError("journal accepted unsafe remote")
        assert len(calls)==1
    print("RADIO_JOURNAL_REMOTE_CONTRACT_LOCAL_OK",dict(exact_v11=True,lost_ack_recovered=True,
          independent_fetch=True,concurrency_blocked=True,wrong_tree_blocked=True,remote_writes=False))

if __name__=="__main__":
    main()
