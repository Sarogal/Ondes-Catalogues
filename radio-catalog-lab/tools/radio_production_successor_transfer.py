"""Exact successor transfer contract. Adapters only; no credentials or activation."""
from radio_daily_git_lab_transport import LocalGitLabTransport,OID,ZERO
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_github_readback import REF
from radio_production_successor_stage import successor_files,stage_successor
from radio_production_github_executor import exact_args


def transfer_successor(source,accepted,pointer,body,objects,*,accepted_commit,resource_commit,
                       final_commit,read_head,read_tree,execute,checkpoint=None,**anchors):
    if not isinstance(source,LocalGitLabTransport) or not all(callable(x) for x in (read_head,read_tree,execute)):
        raise ValueError("explicit reviewed source and remote adapters required")
    commits=(accepted_commit,resource_commit,final_commit)
    if any(not isinstance(x,str) or not OID.fullmatch(x) or x==ZERO for x in commits) or len(set(commits))!=3:
        raise ValueError("explicit distinct successor commits required")
    resources,final=successor_files(accepted,pointer,body,objects,**anchors)
    checkpoint=checkpoint or (lambda phase:None)

    def local_verify():
        source._verify_tree(accepted_commit,accepted)
        source._verify_tree(resource_commit,resources)
        source._verify_tree(final_commit,final)
        for child,parent in ((resource_commit,accepted_commit),(final_commit,resource_commit)):
            if source._git("rev-list","--parents","-n","1",child).decode().split()!=[child,parent]:
                raise ValueError("successor ancestry mismatch")

    def head():
        value=read_head(DESTINATION,REF)
        if not isinstance(value,str) or not OID.fullmatch(value):
            raise ValueError("invalid remote head")
        return value

    def check(commit,files):
        if head()!=commit or read_tree(DESTINATION,commit)!=files or head()!=commit:
            raise ValueError("successor remote readback mismatch")

    def push(old,new,old_files,new_files,phase):
        local_verify()
        checkpoint("before_"+phase)
        check(old,old_files)
        try:
            execute(exact_args(old,new))
        except (ValueError,OSError,RuntimeError):
            if head()!=new:
                raise ValueError("successor lease rejected or transfer failed") from None
        checkpoint("after_"+phase)
        check(new,new_files)

    local_verify()
    current=head()
    if current==accepted_commit:
        push(accepted_commit,resource_commit,accepted,resources,"resources")
        push(resource_commit,final_commit,resources,final,"pointer")
    elif current==resource_commit:
        check(resource_commit,resources)
        push(resource_commit,final_commit,resources,final,"pointer")
    elif current!=final_commit:
        raise ValueError("successor concurrency conflict")
    check(final_commit,final)
    return dict(sequence=anchors["new_anchor"]["expected_sequence"],
                sha256=anchors["new_anchor"]["expected_sha"],commit=final_commit,
                resource_commit=resource_commit,accepted_commit=accepted_commit,
                resumed=current!=accepted_commit,adapter_readback_verified=True,
                deployment_verified=False,publication_allowed=False)
