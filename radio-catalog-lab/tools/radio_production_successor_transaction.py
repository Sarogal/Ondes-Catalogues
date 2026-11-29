"""Successor journal orchestration; pure contracts, no credentials or network.

The journal, rather than an artifact or current pointer, identifies the last
accepted release. Recovery consumes exact pending bytes without re-signing.
"""
from radio_daily_v9_generator import digest,encode
from radio_daily_baseline_verify import strict_json
from radio_production_successor_stage import history,stage_successor
from radio_production_trust import verify_release
from radio_production_cutover_guard import require_sha,OID

def accepted_material(remote,source,*,read_tree):
    doc,_=remote.journal.read(remote.loaded)
    record=doc["accepted"]
    if record is None:
        raise ValueError("initial publication not accepted")
    files=read_tree(record["commit"])
    anchor,commit=remote.journal.accepted_snapshot(remote.loaded,files,source)
    if remote.head()!=remote.loaded:
        raise ValueError("journal changed while reading accepted predecessor")
    return files,anchor,commit

def inspect(remote,source,*,read_head,read_tree):
    files,old,parent=accepted_material(remote,source,read_tree=read_tree)
    action=remote.journal.resume(remote.loaded,read_head())
    if remote.head()!=remote.loaded:
        raise ValueError("journal changed during recovery inspection")
    return dict(action,accepted_files=files,old_anchor=old,accepted_commit=parent,
                journal_commit=remote.loaded)

def anchors(remote,old,body):
    doc=strict_json(body)
    if doc["release_sequence"]!=old["expected_sequence"]+1:
        raise ValueError("immediate successor required")
    return dict(old_anchor=old,new_anchor=dict(old,expected_sequence=doc["release_sequence"],
                   expected_sha=digest(body)),bootstrap_sequence=remote.journal.bootstrap_sequence,
                   bootstrap_sha=remote.journal.bootstrap_sha)

def match(remote,source,context,pointer,body,objects,*,manifest_sha256):
    expected=remote.loaded
    doc,files=remote.journal.read(expected)
    require_sha(manifest_sha256)
    old=context["old_anchor"]
    parent=context["accepted_commit"]
    if doc["accepted"] is None or doc["accepted"]["commit"]!=parent or remote.journal.anchor(doc["accepted"])!=old:
        raise ValueError("accepted predecessor changed")
    a=anchors(remote,old,body)
    resource,final=stage_successor(source,parent,context["accepted_files"],pointer,body,objects,**a)
    record=dict(sequence=a["new_anchor"]["expected_sequence"],sha256=digest(body),
                commit=final,pointer_sha256=digest(pointer))
    pending=dict(release=record,parent=parent,resource_commit=resource,manifest_sha256=manifest_sha256)
    if doc["pending"]!=pending or files.get("pending/pointer.json")!=pointer or files.get("pending/body.json")!=body:
        raise ValueError("successor pending bytes or binding mismatch")
    return pending,a

def register(remote,source,context,pointer,body,objects,*,manifest_sha256,read_head):
    old=remote.loaded
    if context["journal_commit"]!=old:
        raise ValueError("stale successor journal context")
    doc,_=remote.journal.read(old)
    if doc["pending"] is None and (context["action"]!="collect" or read_head()!=context["accepted_commit"]):
        raise ValueError("production changed before successor registration")
    new=remote.journal.begin(old,source,context["accepted_files"],pointer,body,objects,
                             manifest_sha256=manifest_sha256)
    if new!=old:
        remote.persist(old,new)
    pending,a=match(remote,source,context,pointer,body,objects,manifest_sha256=manifest_sha256)
    action=remote.journal.resume(new,read_head())["action"]
    if action not in ("transfer","resume_transfer","readback") or remote.head()!=new:
        raise ValueError("successor journal changed before transport")
    return new,pending,a

def pending_from_context(remote,source,context,objects):
    if context["action"] not in ("transfer","resume_transfer","readback"):
        raise ValueError("no pending successor to recover")
    p=context["pending"]
    pointer,body=context["pointer"],context["body"]
    pending,a=match(remote,source,context,pointer,body,objects,manifest_sha256=p["manifest_sha256"])
    return pointer,body,pending,a

def verify_pending(remote,source,context,pointer,body,objects,*,manifest_sha256,read_head):
    pending,a=match(remote,source,context,pointer,body,objects,manifest_sha256=manifest_sha256)
    if read_head()!=pending["release"]["commit"] or remote.head()!=remote.loaded:
        raise ValueError("successor final commit not visible")
    return pending,a

def finalize(remote,source,context,pointer,body,objects,receipt,*,manifest_sha256,
             run_id,reviewed_commit,read_head):
    expected=remote.loaded
    if (receipt.get("controller_run_id")!=run_id or receipt.get("reviewed_commit")!=reviewed_commit
        or receipt.get("transaction_binding")!=manifest_sha256):
        raise ValueError("successor acceptance receipt run binding mismatch")
    doc,_=remote.journal.read(expected)
    if doc["pending"] is None:
        record=doc["accepted"]
        if (record is None or record["sha256"]!=digest(body) or record["pointer_sha256"]!=digest(pointer)
            or record["commit"]!=receipt.get("commit") or doc["accepted_receipt"]!=receipt
            or read_head()!=record["commit"] or remote.head()!=expected):
            raise ValueError("accepted successor mismatch")
        verify_release(pointer,body,**remote.journal.anchor(record))
        return expected
    pending,_=verify_pending(remote,source,context,pointer,body,objects,
                             manifest_sha256=manifest_sha256,read_head=read_head)
    if (receipt.get("pending_journal_commit")!=expected or receipt.get("accepted_commit")!=pending["parent"]
        or receipt.get("resource_commit")!=pending["resource_commit"]):
        raise ValueError("successor acceptance journal binding mismatch")
    new=remote.journal.accept(expected,read_head=read_head,verify_independent=lambda *args:receipt)
    remote.persist(expected,new)
    if read_head()!=pending["release"]["commit"] or remote.head()!=new:
        raise ValueError("successor changed during finalization")
    return new
