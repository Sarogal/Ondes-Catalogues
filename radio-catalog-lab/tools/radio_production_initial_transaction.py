"""Initial transaction orchestration, separate from network credential lookup.

All callbacks must be provided by the reviewed workflow. The journal is public;
only the already authorized signed body and non-sensitive receipts are stored.
"""
from radio_daily_git_lab_transport import ZERO
from radio_daily_v9_generator import digest,encode
from radio_production_deterministic_stage import stage_initial

def binding(config,marker):
    return digest(encode(dict(config=config,marker=marker)))

def match(journal,expected,source,pointer,body,objects,*,anchor,manifest_sha256):
    doc,files=journal.read(expected)
    resource,final=stage_initial(source,pointer,body,objects,anchor=anchor)
    record=dict(sequence=anchor["expected_sequence"],sha256=anchor["expected_sha"],
                commit=final,pointer_sha256=digest(pointer))
    if doc["accepted"] is not None:
        raise ValueError("initial production already accepted; use successor controller")
    pending=doc["pending"]
    if (pending is None or pending!=dict(release=record,parent=ZERO,
        resource_commit=resource,manifest_sha256=manifest_sha256)
        or files["pending/pointer.json"]!=pointer or files["pending/body.json"]!=body):
        raise ValueError("initial pending transaction mismatch")
    return pending

def register(remote,source,pointer,body,objects,*,anchor,manifest_sha256,read_head):
    old=remote.loaded
    doc,_=remote.journal.read(old)
    if doc["accepted"] is not None:
        raise ValueError("initial production already accepted; use successor controller")
    if doc["pending"] is None and read_head()!=ZERO:
        raise ValueError("production exists without pending journal")
    new=remote.journal.begin(old,source,{},pointer,body,objects,manifest_sha256=manifest_sha256)
    pending=match(remote.journal,new,source,pointer,body,objects,anchor=anchor,
                  manifest_sha256=manifest_sha256)
    action=remote.journal.resume(new,read_head())["action"]
    if action not in ("transfer","resume_transfer","readback"):
        raise ValueError("invalid initial recovery phase")
    if new!=old:
        remote.persist(old,new)
    if remote.head()!=new:
        raise ValueError("journal changed before transport")
    return new,pending

def verify_pending(remote,source,pointer,body,objects,*,anchor,manifest_sha256,read_head):
    expected=remote.loaded
    pending=match(remote.journal,expected,source,pointer,body,objects,anchor=anchor,
                  manifest_sha256=manifest_sha256)
    if read_head()!=pending["release"]["commit"] or remote.head()!=expected:
        raise ValueError("initial transfer not independently visible")
    return expected,pending

def finalize(remote,source,pointer,body,objects,receipt,*,anchor,manifest_sha256,
             run_id,reviewed_commit,read_head):
    expected=remote.loaded
    doc,_=remote.journal.read(expected)
    if (receipt.get("controller_run_id")!=run_id or receipt.get("reviewed_commit")!=reviewed_commit
        or receipt.get("transaction_binding")!=manifest_sha256):
        raise ValueError("acceptance receipt does not bind reviewed workflow run")
    if doc["pending"] is None and doc["accepted"] is not None:
        record=doc["accepted"]
        _,final=stage_initial(source,pointer,body,objects,anchor=anchor)
        if (record["commit"]!=final or record["pointer_sha256"]!=digest(pointer)
            or record["sha256"]!=digest(body) or doc["accepted_receipt"]!=receipt
            or read_head()!=final or remote.head()!=expected):
            raise ValueError("accepted initial transaction mismatch")
        return expected
    pending_commit,pending=verify_pending(remote,source,pointer,body,objects,anchor=anchor,
        manifest_sha256=manifest_sha256,read_head=read_head)
    if receipt.get("pending_journal_commit")!=pending_commit:
        raise ValueError("acceptance receipt journal mismatch")
    # The independent read-only job performs the actual Git + HTTPS readback.
    # This writer only validates its exact same-run artifact, then checks the ref.
    new=remote.journal.accept(expected,read_head=read_head,
        verify_independent=lambda p,ptr,b,a: receipt)
    remote.persist(expected,new)
    if read_head()!=pending["release"]["commit"] or remote.head()!=new:
        raise ValueError("production changed during state persistence")
    return new
