"""Read-only common lane planning. Never creates a reservation or runs I/O.

Readiness flags are evidence supplied by a trusted orchestrator, not
workflow inputs. A batch needs independently authenticated archive bytes.
Reserve one daily batch opportunity when it is actually ready; alternate
the other lanes by UTC hour. Prefer already-qualified reciprocal work on
alternate two-hour slots, reserving one of six slots for a ready directory
backlog when appropriate. No readiness or quota checks are changed.
"""
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_shared_gate as gate
from scripts import music_wikidata_lane_preflight as preflight
from scripts import musicbrainz_batch_pilot as batch
from scripts import music_international_admission_scheduler as reciprocal

REGULAR = ("discovery", "name_research", "reciprocal_admission")


def plan(report, state, batch_state, reciprocal_state, readiness, *,
         now, archive_authenticated, scheduled=True, qualified_bootstrap=False,
         priority_directory=False, priority_logo=False, priority_booking=False,
         priority_wacken=False, priority_summer_breeze=False):
    gate.validate(state)
    batch.validate(batch_state)
    reciprocal.validate(reciprocal_state)
    now = gate.clock.timestamp(now)
    scope.require(type(archive_authenticated) is bool and type(scheduled) is bool
                  and type(qualified_bootstrap) is bool
                  and type(priority_directory) is bool and type(priority_logo) is bool
                  and type(priority_booking) is bool and type(priority_wacken) is bool
                  and type(priority_summer_breeze) is bool
                  and isinstance(readiness, dict) and set(readiness) == gate.LANES
                  and all(type(v) is bool for v in readiness.values()))
    observed = preflight.decision(report, "discovery", now=now)
    day = gate.clock.day_for(now).isoformat()
    scope.require(now >= state["lastTransitionAt"]
                  and all(s["day"] is None or s["day"] <= day
                          for s in (state, batch_state, reciprocal_state)))
    output = {"status": "held", "lane": None, "recovery": None,
              "nextKnownAllowedAt": max(report["nextKnownAllowedAt"],
                  state["nextAllowedAt"], batch_state["nextAllowedAt"],
                  reciprocal_state["nextAllowedAt"]),
              "networkQualificationAllowed": False, "eventPublicationAllowed": False}
    lease = state["reservation"]
    bt = batch_state["reservation"]
    rt = reciprocal_state["reservation"]
    if bt is not None:
        # Never recover half of a paired batch reservation.
        if (lease is not None and lease["lane"] == "batch_qualification"
                and lease["reservedAt"] == bt["reservedAt"] and rt is None
                and now >= bt["reservedAt"]+max(gate.TTL,batch.RESERVATION_TTL)):
            output.update(status="recovery_only", recovery="batch_pair")
        return output
    if rt is not None:
        if (lease is not None and (lease["lane"] != "reciprocal_admission"
                or not lease["reservedAt"] <= rt["reservedAt"] < lease["reservedAt"]+gate.TTL)):
            return output
        if (now >= reciprocal_state["attempts"][rt["key"]]["retryAt"]
                and (lease is None or now >= lease["reservedAt"]+gate.TTL)):
            output.update(status="recovery_only", recovery="reciprocal_pair")
        return output
    if lease is not None:
        if lease["lane"] != "batch_qualification" and now >= lease["reservedAt"]+gate.TTL:
            output.update(status="recovery_only", recovery="shared_only")
        return output
    if observed["status"] != "would_acquire" or now < output["nextKnownAllowedAt"]:
        return output
    ready = dict(readiness)
    ready["batch_qualification"] &= (archive_authenticated
        and not (state["day"] == day and state["batchOperations"] >= gate.BATCH_DAILY_LIMIT)
        and not (batch_state["day"] == day and batch_state["dailyRequests"] >= batch.DAILY_LIMIT))
    ready["reciprocal_admission"] &= (
        (not scheduled or bool(reciprocal_state["admissions"]["artists"]) or qualified_bootstrap)
        and not (reciprocal_state["day"] == day
                 and reciprocal_state["dailyAttempts"] >= reciprocal.DAILY_LIMIT))
    offset = dt.datetime.fromtimestamp(now, dt.timezone.utc).hour % len(REGULAR)
    regular = REGULAR[offset:] + REGULAR[:offset]
    # The cron runs every two hours; hour parity alone would never rotate.
    # Give qualified, currently reservable pairs half the nominal slots
    # while preserving the original rotation on the other half. Archive
    # qualification remains first when its authenticated opportunity is due.
    slot = now // 7200
    if (priority_logo or priority_booking or priority_wacken or priority_summer_breeze) and ready["name_research"]:
        regular = ("name_research",) + tuple(
            lane for lane in regular if lane != "name_research")
    elif priority_directory and ready["name_research"] and slot % 6 == 0:
        # One additional directory slot per 12-hour nominal rotation.
        # This even slot preserves directory rather than targeted-review
        # selection and leaves the other five slots' preferences untouched.
        regular = ("name_research",) + tuple(
            lane for lane in regular if lane != "name_research")
    elif qualified_bootstrap and slot % 2 == 0:
        regular = ("reciprocal_admission",) + tuple(
            lane for lane in regular if lane != "reciprocal_admission")
    order = ("batch_qualification",) + regular
    selected = next((lane for lane in order if ready[lane]), None)
    output.update(status="would_select" if selected else "not_due", lane=selected)
    return output
