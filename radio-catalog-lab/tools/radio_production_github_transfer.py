"""Initial production transport contract, with explicitly injected remote adapters.

No default writer, credentials, workflow or activation. Only the exact reviewed
resource root and its direct pointer child can be transferred. A lost push
acknowledgement is handled by readback, never by unconditional force.
"""
from radio_daily_git_lab_transport import LocalGitLabTransport, OID, ZERO
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_github_readback import REF
from radio_production_local_publication import public_files


def transfer_initial(source, pointer, body, objects, *, anchor, resource_commit,
                     final_commit, read_head, read_tree, execute, checkpoint=None):
    if not isinstance(source, LocalGitLabTransport):
        raise ValueError("local reviewed Git source required")
    if not all(callable(x) for x in (read_head,read_tree,execute)):
        raise ValueError("explicit remote adapters required")
    if any(not isinstance(x,str) or not OID.fullmatch(x) or x == ZERO
           for x in (resource_commit,final_commit)) or resource_commit == final_commit:
        raise ValueError("explicit distinct reviewed commits required")
    assets,visible,receipt=public_files(pointer,body,objects,anchor=anchor)
    checkpoint=checkpoint or (lambda phase:None)

    def local_verify():
        source._verify_tree(resource_commit,assets)
        source._verify_tree(final_commit,visible)
        if source._git("rev-list","--parents","-n","1",resource_commit).decode().split()!=[resource_commit]:
            raise ValueError("resource commit must be root")
        if source._git("rev-list","--parents","-n","1",final_commit).decode().split()!=[final_commit,resource_commit]:
            raise ValueError("pointer commit must be exact direct child")

    def head():
        result=read_head(DESTINATION,REF)
        if not isinstance(result,str) or not OID.fullmatch(result):
            raise ValueError("invalid remote head")
        return result

    def check(commit, files):
        if read_tree(DESTINATION,commit)!=files or head()!=commit:
            raise ValueError("production tree or ref readback mismatch")

    def push(old,new,files,phase):
        local_verify()
        checkpoint("before_"+phase)
        if head()!=old:
            raise ValueError("production concurrency conflict")
        lease=REF+":"+("" if old==ZERO else old)
        args=("-c","protocol.allow=never","-c","protocol.https.allow=always",
              "push","--porcelain","--atomic","--no-follow-tags","--no-verify",
              "--force-with-lease="+lease,"--",DESTINATION,new+":"+REF)
        try:
            execute(args)
        except (ValueError,OSError,RuntimeError):
            if head()!=new:
                raise ValueError("production lease rejected or transfer failed") from None
        checkpoint("after_"+phase)
        check(new,files)

    local_verify()
    current=head()
    resumed=current!=ZERO
    if current==final_commit:
        check(current,visible)
    elif current in (ZERO,resource_commit):
        if current==ZERO:
            push(ZERO,resource_commit,assets,"resources")
        else:
            check(resource_commit,assets)
        # The first readback must match every resource, with no pointer.
        push(resource_commit,final_commit,visible,"pointer")
    else:
        raise ValueError("production concurrency conflict")
    check(final_commit,visible)
    return dict(receipt,commit=final_commit,resource_commit=resource_commit,
                resumed=resumed,adapter_readback_verified=True,
                deployment_verified=False,publication_allowed=False)
