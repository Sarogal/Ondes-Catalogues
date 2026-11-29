"""Operational rehearsal of the successor controller with real catalogue bytes.

A temporary test key is used exclusively in memory; never the owner's key.
Fresh network qualification may hold a proposal; no fabricated success.
"""
import os,zipfile,subprocess,tempfile,base64
from pathlib import Path
from unittest.mock import Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_successor_controller import qualify,_sign_bytes,accepted_release,sign_successor
from radio_production_deterministic_stage import stage_initial
from radio_production_local_publication import public_files
from radio_production_successor_stage import stage_successor,successor_files
from radio_production_successor_transfer import transfer_successor
from radio_daily_git_lab_transport import LocalGitLabTransport
from radio_production_github_readback import REF

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    old=(root/"radio-seed/unsigned-catalogue.json").read_bytes()
    sha="170386cc58f81e711e41f2526759a06693294e2226dfe115ce930a39ce5f1a5c"
    assert digest(old)==sha
    key=Ed25519PrivateKey.generate()
    pub=key.public_key().public_bytes_raw()
    anchor=dict(public_key=base64.b64encode(pub).decode(),key_id="radio-prod-"+digest(pub)[:24],
                expected_sha=sha,expected_sequence=10)
    p10,a10=_sign_bytes(old,anchor,key)
    assert a10==anchor
    objects=Path("radio-audit-source/objects/sha256")
    _,accepted,_=public_files(p10,old,objects,anchor=anchor)
    assert accepted_release(accepted,anchor=anchor,bootstrap_sequence=10,bootstrap_sha=sha)==(p10,old)
    loader=Mock(side_effect=AssertionError("owner key forbidden"))
    try:
        sign_successor(accepted,None,objects,{},b"",anchor=anchor,bootstrap_sequence=10,
                       bootstrap_sha=sha,accepted_commit="a"*40,config={},context={},load_key=loader)
    except ValueError as exc:
        assert str(exc)=="unattended successors disabled"
    else:
        raise AssertionError("disabled successor failed open")
    loader.assert_not_called()
    with zipfile.ZipFile(root/"successor-state.zip") as z:
        assert len(z.namelist())==len(set(z.namelist())) and set(z.namelist())==set(NAMES)|{MANIFEST}
        assert all(0<z.getinfo(n).file_size<=12*1024*1024 for n in z.namelist())
        reports={n:z.read(n) for n in NAMES}
        manifest=z.read(MANIFEST)
    kw=dict(anchor=anchor,day=strict_json(manifest)["scan_date"],
            expected_manifest_sha="30d4ce9b9ccb6bdee008fcd0641d9944fb30a1ddc9dfda89ab4db48b26b70507",
            expected_run_id=46233950095,expected_code_sha="534a1ec9a6c1caaa5789825dbd4858985dfd99c4")
    candidate,report=qualify(p10,old,reports,manifest,**kw)
    print("RADIO_SUCCESSOR_FRESH_QUALIFICATION",report)
    # Exercise transfer of previously qualified exact V11 even if the fresh
    # network check defers today's proposal. This is local evidence only.
    with zipfile.ZipFile(root/"radio-controller-v11.zip") as z:
        new=z.read("unsigned-candidate.json")
    assert digest(new)=="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"
    p11,a11=_sign_bytes(new,anchor,key)
    with tempfile.TemporaryDirectory() as temp:
        bare=Path(temp)/"source.git"
        subprocess.run(["git","init","--bare",str(bare)],check=True,capture_output=True)
        source=LocalGitLabTransport(bare)
        _,start=stage_initial(source,p10,old,objects,anchor=anchor)
        source._git("update-ref",REF,start)
        anchors=dict(old_anchor=anchor,new_anchor=a11,bootstrap_sequence=10,bootstrap_sha=sha)
        res,end=stage_successor(source,start,accepted,p11,new,objects,**anchors)
        resources,final=successor_files(accepted,p11,new,objects,**anchors)
        snapshots={start:accepted,res:resources,end:final}
        def head(d,r):
            return source._git("rev-parse",REF).decode().strip()
        def tree(d,c):
            source._verify_tree(c,snapshots[c])
            return snapshots[c]
        def execute(args):
            target=args[-1].split(":")[0]
            source._git("update-ref",REF,target,head(None,None))
        def checkpoint(phase):
            if phase=="after_resources":
                raise RuntimeError("intentional interruption")
        params=dict(accepted_commit=start,resource_commit=res,final_commit=end,
                    read_head=head,read_tree=tree,execute=execute,**anchors)
        try:
            transfer_successor(source,accepted,p11,new,objects,checkpoint=checkpoint,**params)
        except RuntimeError as exc:
            assert str(exc)=="intentional interruption"
        else:
            raise AssertionError("interruption not exercised")
        assert head(None,None)==res and source._git("show",res+":pointer.json")==p10
        receipt=transfer_successor(source,accepted,p11,new,objects,**params)
        assert receipt["resumed"] and head(None,None)==end
        assert transfer_successor(source,accepted,p11,new,objects,**params)["commit"]==end
        assert source._git("show",end+":history/10.json")==p10
    print("RADIO_SUCCESSOR_CONTROLLER_LOCAL_OK",dict(fresh_candidate=report["candidate_sha256"],
          exact_v11_retry=True,history_preserved=True,owner_key_access=False,remote_writes=False))

if __name__=="__main__":
    main()
