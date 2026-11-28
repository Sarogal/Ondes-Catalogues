"""End-to-end initial publisher rehearsal: real Git objects, simulated public endpoint.

Never invokes HTTPS push, production secrets, or a deployment API.
"""
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

from radio_daily_git_lab_transport import LocalGitLabTransport, ZERO
from radio_production_deterministic_stage import stage_initial
from radio_production_github_transfer import transfer_initial
from radio_production_github_readback import REF
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_public_acceptance import verify_public_distribution
from radio_production_local_publication import public_files
from radio_production_trust import BASE


def rehearse_pipeline(pointer,body,objects,*,anchor):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        source_path=root/"source.git"
        receiver_path=root/"receiver.git"
        for path in (source_path,receiver_path):
            subprocess.run(["git","init","--bare","--object-format=sha1",str(path)],
                check=True,capture_output=True,timeout=30)
        source=LocalGitLabTransport(source_path)
        receiver=LocalGitLabTransport(receiver_path)
        resource,final=stage_initial(source,pointer,body,objects,anchor=anchor)
        assets,visible,_=public_files(pointer,body,objects,anchor=anchor)
        events=[]
        def read_head(destination,ref):
            if (destination,ref)!=(DESTINATION,REF):
                raise ValueError("unexpected rehearsal ref")
            raw=receiver._git("rev-parse","--verify","--quiet",REF,allow_missing=True)
            return ZERO if raw is None else raw.decode().strip()
        def read_tree(destination,commit):
            if destination!=DESTINATION or commit not in (resource,final):
                raise ValueError("unexpected rehearsal tree")
            expected=assets if commit==resource else visible
            receiver._verify_tree(commit,expected)
            return {path:receiver._git("show",commit+":"+path) for path in expected}
        def execute(args):
            old=read_head(DESTINATION,REF)
            new=args[-1].split(":")[0]
            if new not in (resource,final):
                raise ValueError("unexpected rehearsal commit")
            # Exercise actual local Git push with the same exact CAS lease;
            # never pass the production HTTPS endpoint to Git.
            lease=REF+":"+("" if old==ZERO else old)
            if "--force-with-lease="+lease not in args:
                raise ValueError("unexpected rehearsal lease")
            source._git("-c","protocol.allow=never","-c","protocol.file.allow=always",
                "push","--atomic","--force-with-lease="+lease,"--",
                str(receiver_path),new+":"+REF)
            events.append(new)
        kw=dict(anchor=anchor,resource_commit=resource,final_commit=final,
                read_head=read_head,read_tree=read_tree,execute=execute)
        def interrupt(phase):
            if phase=="after_resources":
                raise RuntimeError("intentional rehearsal interruption")
        try:
            transfer_initial(source,pointer,body,objects,checkpoint=interrupt,**kw)
        except RuntimeError as e:
            if str(e)!="intentional rehearsal interruption":
                raise
        else:
            raise ValueError("interruption not exercised")
        if read_head(DESTINATION,REF)!=resource or "pointer.json" in read_tree(DESTINATION,resource):
            raise ValueError("pointer became visible before resources")
        result=transfer_initial(source,pointer,body,objects,**kw)
        retry=transfer_initial(source,pointer,body,objects,**kw)
        if events!=[resource,final] or not result["resumed"] or not retry["resumed"]:
            raise ValueError("non-idempotent rehearsal")
        final_files=read_tree(DESTINATION,final)
        def fetch(url,size):
            if not url.startswith(BASE):
                raise ValueError("unexpected public URL")
            data=receiver._git("show",read_head(DESTINATION,REF)+":"+url.removeprefix(BASE))
            if len(data)>size:
                raise ValueError("public size limit")
            return SimpleNamespace(status=200,effective_url=url,body=data)
        receipt=verify_public_distribution(pointer,body,final_files,anchor=anchor,fetch=fetch)
        if read_head(DESTINATION,REF)!=final:
            raise ValueError("rehearsal ref changed")
        return dict(receipt,simulated=True,remote_readback_verified=False,
                    public_bytes_verified=False,local_public_adapter_verified=True,
                    local_git_transfer_verified=True,interruption_recovery_verified=True,
                    publication_allowed=False)
