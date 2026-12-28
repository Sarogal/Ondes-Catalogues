"""Common controller for the two private regular Wikidata lanes.

Inactive until a trusted workflow holds both existing locks, drains legacy
writers and supplies clean authenticated checkouts with parent-only Git auth.
Preview by default. Never execute a fallback lane, restore a receipt, or
modify the public register. A recovery decision is terminal for this cycle.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_common_preview as preview
from scripts import music_wikidata_private_recovery as recovery
from scripts import music_wikidata_protected_discovery as discovery
from scripts import music_wikidata_protected_names as names
from scripts import music_wikidata_protected_targeted as targeted
from scripts import music_targeted_review_attempts as attempts
from scripts import music_wikidata_protected_logo_backfill as logos
from scripts import music_logo_backfill as logo_backfill
from scripts import music_wikidata_protected_booking as booking
from scripts import music_wikidata_protected_wacken as wacken
from scripts import music_wikidata_protected_summer_breeze as summer_breeze

LANES = ("discovery", "name_research")


def run(public_repo, public_base, private_repo, private_base, *,
        clock, mode="preview", expected_lane=None):
    scope.require(callable(clock) and mode in ("preview", "execute")
                  and (expected_lane is None or expected_lane in LANES))
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    now = recovery.gate.clock.timestamp(clock())
    result = {"status":"not_due", "lane":None, "recovery":None,
              "reservationWritten":False, "eventPublicationAllowed":False}

    def heads(base):
        preview.match.check_checkout(private, base)
        scope.require(recovery.remote.remote_head(public) == public_base
                      and recovery.remote.remote_head(private) == base)

    held = recovery.run(public, public_base, private, private_base, now=now, preview=True)
    scope.require(held["reservationCleared"] is False
                  and held["eventPublicationAllowed"] is False
                  and held["networkQualificationAllowed"] is False)
    if held["status"] in ("held","would_recover","requires_separate_recovery"):
        heads(private_base)
        return dict(result,status=held["status"],recovery=held["recovery"])
    scope.require(held["status"] == "not_due")
    plan = preview.run(public, public_base, private, private_base, now=now)
    scope.require(plan["reservationWritten"] is False
                  and plan["networkQualificationAllowed"] is False
                  and plan["eventPublicationAllowed"] is False
                  and plan["archiveAuthenticated"] is False)
    if plan["blockers"] or plan["status"] in ("held","recovery_only"):
        heads(private_base)
        return dict(result,status="held")
    scope.require(plan["status"] in ("not_due","would_select"))
    lane = plan["lane"]
    if plan["status"] != "would_select" or lane not in LANES:
        heads(private_base)
        return dict(result,status="other_lane" if lane is not None else "not_due",lane=lane)
    if expected_lane is not None and lane != expected_lane:
        heads(private_base)
        return dict(result,status="plan_changed")
    action = plan.get("nameAction") if lane == "name_research" else None
    if lane == "name_research":
        scope.require(action in ("directory", "targeted", "logo_backfill", "booking_roster", "wacken_ticket", "summer_breeze"))
    if mode == "preview":
        heads(private_base)
        return dict(result,status="would_execute",lane=lane)

    at = recovery.gate.clock.timestamp(clock())
    scope.require(at >= now)
    # Replan on the same committed heads before spending any budget, since
    # time-based lane preference may have changed.
    final = preview.run(public, public_base, private, private_base, now=at)
    scope.require(final["reservationWritten"] is False
                  and final["networkQualificationAllowed"] is False
                  and final["eventPublicationAllowed"] is False
                  and final["archiveAuthenticated"] is False)
    if (final["status"] != "would_select" or final["lane"] != lane or final["blockers"]
            or (lane == "name_research" and final.get("nameAction") != action)):
        heads(private_base)
        return dict(result,status="plan_changed")
    heads(private_base)
    receipt = recovery.remote.acquire(private, private_base, lane, now=at,
                                        external_hold_until=final["nextKnownAllowedAt"])
    if receipt is None:
        heads(private_base)
        return result
    scope.require(recovery.remote.remote_head(public) == public_base)
    adapter = (discovery if lane == "discovery" else targeted if action == "targeted"
               else logos if action == "logo_backfill" else booking if action == "booking_roster"
               else wacken if action == "wacken_ticket"
               else summer_breeze if action == "summer_breeze" else names)
    outcome = adapter.execute(receipt, public, public_base, clock=clock)
    scope.require(outcome["eventPublicationAllowed"] is False)
    if lane == "discovery":
        scope.require(outcome["status"] in discovery.OUTCOMES)
        metrics = {"discoveryOutcome":outcome["status"]}
    elif action == "booking_roster":
        booking.validate_metrics(outcome)
        metrics = {k: outcome[k] for k in ("bookingProfilesObserved", "bookingSnapshotsAdded", "serviceHeld")}
    elif action == "wacken_ticket":
        wacken.validate_metrics(outcome)
        scope.require(outcome["sourceAuthenticated"] is False
                      and type(outcome["admissionsAdded"]) is int and outcome["admissionsAdded"] == 0)
        metrics = {k: outcome[k] for k in ("wackenCardsObserved", "wackenSnapshotsAdded", "serviceHeld")}
    elif action == "summer_breeze":
        summer_breeze.validate_metrics(outcome)
        scope.require(outcome["sourceAuthenticated"] is False
                      and type(outcome["admissionsAdded"]) is int and outcome["admissionsAdded"] == 0)
        metrics = {k: outcome[k] for k in ("summerBreezeCardsObserved", "summerBreezeSnapshotsAdded", "serviceHeld")}
    elif action == "logo_backfill":
        checked, found = outcome["logoBackfillChecked"], outcome["logoBackfillFound"]
        scope.require(type(checked) is int and type(found) is int
                      and 0 <= found <= checked <= logo_backfill.LIMIT
                      and outcome["serviceHeld"] is (checked == 0))
        metrics = {k: outcome[k] for k in ("logoBackfillChecked", "logoBackfillFound", "serviceHeld")}
    elif action == "targeted":
        status = outcome["targetedOutcome"]
        scope.require(status in attempts.OUTCOMES | {"admission_proposed", "service_held"}
                      and type(outcome["admissionsAdded"]) is int
                      and outcome["admissionsAdded"] == int(status == "admission_proposed")
                      and outcome["serviceHeld"] is (status == "service_held"))
        metrics = {k: outcome[k] for k in ("targetedOutcome", "admissionsAdded", "serviceHeld")}
    else:
        scope.require(type(outcome["namesChecked"]) is int
                      and 0 <= outcome["namesChecked"] <= names.MAX_NAMES
                      and type(outcome["serviceHeld"]) is bool)
        metrics = {"namesChecked":outcome["namesChecked"],"serviceHeld":outcome["serviceHeld"]}
    head = recovery.remote.remote_head(private)
    heads(head)
    state, _ = recovery.preflight.shared.load(private,head)
    scope.require(head != private_base and state["reservation"] is None
                  and state["nextAllowedAt"] >= at+recovery.gate.COOLDOWN)
    return dict(result,status="completed",lane=lane,reservationWritten=True,**metrics)
