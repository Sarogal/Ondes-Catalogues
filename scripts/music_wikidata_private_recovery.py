"""Private-only recovery entrypoint for the common Wikidata orchestrator.

Trusted caller holds BOTH existing intake and Publisher concurrency locks,
uses clean authenticated committed checkouts, and drains legacy writers.
No directory requests, archive downloads, new reservations or public writes.
A recovery run never falls through to qualification. Reciprocal recovery,
which may modify the public admission memory, is deliberately separate.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_common_planner as planner
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_protected_batch as batch
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_shared_gate as gate


def run(public_repo, public_base, private_repo, private_base, *, now, preview=True):
    scope.require(type(preview) is bool)
    now = gate.clock.timestamp(now)
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    audit = preflight.committed_report(public,public_base,private,private_base,now=now)
    shared,_ = preflight.shared.load(private,private_base)
    envelope,_ = preflight.batch.load(private,private_base)
    reciprocal = preflight.publisher.load(public,public_base)
    result = planner.plan(audit,shared,envelope["pilot"],reciprocal,
                          {lane:False for lane in gate.LANES},now=now,archive_authenticated=False)
    scope.require(remote.remote_head(public)==public_base and remote.remote_head(private)==private_base)
    kind = result["recovery"]
    output = {"status":"not_due","recovery":None,"reservationCleared":False,
              "nextKnownAllowedAt":result["nextKnownAllowedAt"],
              "networkQualificationAllowed":False,"eventPublicationAllowed":False}
    if result["status"] != "recovery_only":
        if shared["reservation"] or envelope["pilot"]["reservation"] or reciprocal["reservation"]:
            output["status"] = "held"
        return output
    scope.require(kind in ("batch_pair","shared_only","reciprocal_pair"))
    if kind == "reciprocal_pair":
        return dict(output,status="requires_separate_recovery",recovery=kind)
    scope.require(reciprocal["reservation"] is None)
    if kind == "shared_only":
        scope.require(envelope["pilot"]["reservation"] is None
                      and shared["reservation"]["lane"] != "batch_qualification")
    if preview:
        return dict(output,status="would_recover",recovery=kind)
    head = (batch.recover(private,private_base,now=now) if kind=="batch_pair"
            else remote.recover(private,private_base,now=now))
    final,_ = preflight.shared.load(private,head)
    final_batch,_ = preflight.batch.load(private,head)
    scope.require(remote.remote_head(public)==public_base
                  and remote.remote_head(private)==head
                  and final["reservation"] is None and final_batch["pilot"]["reservation"] is None
                  and final["nextAllowedAt"] >= now+gate.COOLDOWN)
    return dict(output,status="recovered",recovery=kind,reservationCleared=True,
                nextKnownAllowedAt=max(output["nextKnownAllowedAt"],final["nextAllowedAt"],
                                       final_batch["pilot"]["nextAllowedAt"]))
