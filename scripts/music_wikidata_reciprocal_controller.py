"""Scheduled reciprocal admission and its isolated recovery.

Trusted caller holds both intake and Publisher locks, drains legacy writers
and uses clean authenticated checkouts with parent-only Git credentials.
Preview is the default. Only the existing protected reciprocal adapter may
write the public admission memory. No event publication or fallback lane.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_common_preview as preview
from scripts import music_wikidata_private_recovery as recovery
from scripts import music_wikidata_protected_reciprocal as adapter

scheduler, remote = adapter.scheduler, adapter.remote


def durable_admissions_added(before, after, status):
    """Count only new committed references; never infer progress from a total."""
    old, new = before["artists"], after["artists"]
    scope.require(all(k in new and new[k] == v for k,v in old.items())
                  and {k:v for k,v in before.items() if k != "artists"}
                      == {k:v for k,v in after.items() if k != "artists"})
    added = len(new.keys() - old.keys())
    scope.require(added == int(status == "accepted"))
    return added


def run(public_repo, public_base, private_repo, private_base, *, clock, mode="preview"):
    scope.require(callable(clock) and mode in ("preview", "execute"))
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    now = scheduler.timestamp(clock())
    result = {"status":"not_due", "reservationWritten":False,
              "reservationRecovered":False, "eventPublicationAllowed":False}

    def check_heads(pub, priv):
        preview.match.check_checkout(private, priv)
        adapter.publisher.load(public, pub)
        scope.require(remote.remote_head(public) == pub and remote.remote_head(private) == priv)

    def finish(status, **fields):
        check_heads(public_base, private_base)
        return dict(result,status=status,**fields)

    held = recovery.run(public, public_base, private, private_base, now=now, preview=True)
    scope.require(held["reservationCleared"] is False
                  and held["eventPublicationAllowed"] is False
                  and held["networkQualificationAllowed"] is False)
    if held["status"] == "requires_separate_recovery":
        scope.require(held["recovery"] == "reciprocal_pair")
        if mode == "preview":
            return finish("would_recover")
        check_heads(public_base, private_base)
        recovered = adapter.recover(public,public_base,private,private_base,now=now)
        scope.require(recovered["status"] == "recovered"
                      and recovered["networkQualificationAllowed"] is False
                      and recovered["eventPublicationAllowed"] is False)
        pub, priv = remote.remote_head(public), remote.remote_head(private)
        check_heads(pub,priv)
        state = adapter.publisher.load(public,pub)
        shared = recovery.preflight.shared.load(private,priv)[0]
        scope.require(pub != public_base and state["reservation"] is None
                      and state["nextAllowedAt"] >= now+scheduler.SERVICE_COOLDOWN
                      and shared["reservation"] is None)
        return dict(result,status="recovered",reservationRecovered=True)
    if held["status"] in ("held","would_recover"):
        return finish("held" if held["status"] == "held" else "other_recovery")
    scope.require(held["status"] == "not_due")

    def selection(at):
        plan = preview.run(public,public_base,private,private_base,now=at)
        scope.require(plan["reservationWritten"] is False
                      and plan["networkQualificationAllowed"] is False
                      and plan["eventPublicationAllowed"] is False
                      and plan["archiveAuthenticated"] is False)
        if plan["status"] in ("held","recovery_only") or plan["blockers"]:
            return "held", None, plan
        scope.require(plan["status"] in ("would_select","not_due"))
        if plan["status"] != "would_select" or plan["lane"] != "reciprocal_admission":
            return "other_lane" if plan["lane"] is not None else "not_due",None,plan
        state = adapter.publisher.load(public,public_base)
        pairs, qualified = preview.handoff.committed(private,private_base,state,now=at,
                                                     public=public,public_base=public_base)
        if not state["admissions"]["artists"] and not qualified:
            return "pilot_not_qualified",None,plan
        _, ticket = scheduler.reserve(state,pairs,now=at)
        if ticket is None:
            return "not_due",None,plan
        check_heads(public_base,private_base)
        return "ready",pairs,plan

    status,pairs,plan = selection(now)
    if status != "ready":
        return finish(status)
    if mode == "preview":
        return finish("would_execute")
    at = scheduler.timestamp(clock())
    scope.require(at >= now)
    status,pairs,plan = selection(at)
    if status != "ready":
        return finish("plan_changed")
    before = adapter.publisher.load(public,public_base)["admissions"]
    receipt = remote.acquire(private,private_base,"reciprocal_admission",now=at,
                             external_hold_until=plan["nextKnownAllowedAt"])
    if receipt is None:
        return finish("not_due")
    scope.require(remote.remote_head(public) == public_base)
    outcome = adapter.execute(receipt,public,public_base,pairs,clock=clock,scheduled=True)
    scope.require(outcome["status"] in ("accepted","held","unconfirmed",
                      "pilot_not_qualified","not_due_or_already_known")
                  and outcome["eventPublicationAllowed"] is False)
    pub,priv = remote.remote_head(public),remote.remote_head(private)
    check_heads(pub,priv)
    state = adapter.publisher.load(public,pub)
    shared = recovery.preflight.shared.load(private,priv)[0]
    scope.require(priv != private_base and shared["reservation"] is None
                  and shared["nextAllowedAt"] >= at+recovery.gate.COOLDOWN
                  and state["reservation"] is None)
    if outcome["status"] in ("accepted","held","unconfirmed"):
        scope.require(pub != public_base and type(outcome["admittedArtists"]) is int
                      and outcome["admittedArtists"] == len(state["admissions"]["artists"]))
    else:
        scope.require(pub == public_base)
    return dict(result,status=outcome["status"],reservationWritten=True,
                admittedArtists=len(state["admissions"]["artists"]),
                durableAdmissionsAdded=durable_admissions_added(
                    before,state["admissions"],outcome["status"]))
