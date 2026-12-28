"""Fail-closed aggregate production result contract; no raw private diagnostics."""
from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_batch_qualification import MAX_BATCH_IDS
from scripts import music_wikidata_rehearsal_report as rehearsal
from scripts import music_wikidata_protected_discovery as discovery
from scripts import music_wikidata_protected_names as names
from scripts import music_targeted_review_attempts as attempts
from scripts import music_logo_backfill as logo_backfill
from scripts import music_wikidata_protected_booking as booking
from scripts import music_wikidata_protected_wacken as wacken
from scripts import music_wikidata_protected_summer_breeze as summer_breeze

IDLE = {"held","not_due","other_lane","other_recovery","plan_changed",
        "pilot_not_qualified","would_recover","requires_separate_recovery"}
ACTIONS = {"none","private_recovery","reciprocal_recovery","archive_refresh",
           "batch_qualification","discovery","name_research","reciprocal_admission"}


def validate(report):
    scope.require(isinstance(report,dict) and rehearsal.BASE <= set(report)
                  and report["mode"]=="execute"
                  and isinstance(report["action"],str) and report["action"] in ACTIONS
                  and isinstance(report["status"],str))
    action,status = report["action"],report["status"]
    for flag in rehearsal.FLAGS:
        scope.require(type(report[flag]) is bool)
    scope.require(report["eventPublicationAllowed"] is False)
    extras = set()
    reserved,recovered,written,authenticated = (report[k] for k in
        ("reservationWritten","reservationRecovered","historyWritten","archiveAuthenticated"))
    scope.require(sum((reserved,recovered,written))<=1
                  or (action=="batch_qualification" and written and reserved and not recovered))
    if action=="none":
        scope.require(status in ("held","not_due") and not any((reserved,recovered,written,authenticated)))
    elif action in ("private_recovery","reciprocal_recovery"):
        scope.require(status in ("recovered","held") and recovered==(status=="recovered")
                      and not any((reserved,written,authenticated)))
    elif action=="archive_refresh":
        extras = {"changedFiles"}
        scope.require(status in ("held","no_refresh_candidates","unchanged","refreshed")
                      and not reserved and not recovered and written==(status=="refreshed")
                      and type(report.get("changedFiles")) is int and 0<=report["changedFiles"]<=2)
        scope.require((written and authenticated and report["changedFiles"]>0)
                      or (not written and report["changedFiles"]==0))
        if status=="unchanged":
            scope.require(authenticated)
    elif action=="batch_qualification":
        extras = {"candidateCount","qualifiedProofCount"}
        count,proof = report.get("candidateCount"),report.get("qualifiedProofCount")
        scope.require(status in ("held","completed","not_due","refresh_required")
                      and not recovered
                      and type(count) is int and type(proof) is int and 0<=proof<=count<=MAX_BATCH_IDS
                      and reserved==(count>0)
                      and (not reserved or authenticated)
                      and (status=="completed" or proof==0)
                      and (status!="completed" or reserved)
                      and (not reserved or status in ("held","completed")))
        if written:
            extras.add("changedFiles")
            scope.require(authenticated and type(report.get("changedFiles")) is int
                          and 1<=report["changedFiles"]<=2)
        if "durableAdmissionsAdded" in report:
            extras.add("durableAdmissionsAdded")
            admitted = report["durableAdmissionsAdded"]
            scope.require(type(admitted) is int and 0<=admitted<=proof
                          and reserved and (status=="completed" or admitted==0))
    elif action in ("discovery","name_research"):
        scope.require(status in IDLE|{"completed"} and reserved==(status=="completed")
                      and not any((recovered,written,authenticated)))
        if reserved and action=="discovery":
            extras = {"discoveryOutcome"}
            scope.require(report.get("discoveryOutcome") in discovery.OUTCOMES)
        if reserved and action=="name_research":
            if "bookingProfilesObserved" in report:
                extras = {"bookingProfilesObserved", "bookingSnapshotsAdded", "serviceHeld"}
                booking.validate_metrics(report)
            elif "wackenCardsObserved" in report:
                extras = {"wackenCardsObserved", "wackenSnapshotsAdded", "serviceHeld"}
                wacken.validate_metrics(report)
            elif "summerBreezeCardsObserved" in report:
                extras = {"summerBreezeCardsObserved", "summerBreezeSnapshotsAdded", "serviceHeld"}
                summer_breeze.validate_metrics(report)
            elif "logoBackfillChecked" in report:
                extras = {"logoBackfillChecked", "logoBackfillFound", "serviceHeld"}
                checked, found = report["logoBackfillChecked"], report.get("logoBackfillFound")
                scope.require(type(checked) is int and type(found) is int
                              and 0 <= found <= checked <= logo_backfill.LIMIT
                              and report.get("serviceHeld") is (checked == 0))
            elif "targetedOutcome" in report:
                extras = {"targetedOutcome","admissionsAdded","serviceHeld"}
                outcome = report["targetedOutcome"]
                scope.require(isinstance(outcome,str)
                              and outcome in attempts.OUTCOMES | {"admission_proposed","service_held"}
                              and type(report.get("admissionsAdded")) is int
                              and report["admissionsAdded"] == int(outcome=="admission_proposed")
                              and report.get("serviceHeld") is (outcome=="service_held"))
            else:
                extras = {"namesChecked","serviceHeld"}
                scope.require(type(report.get("namesChecked")) is int
                              and 0<=report["namesChecked"]<=names.MAX_NAMES
                              and type(report.get("serviceHeld")) is bool)
    else:
        scope.require(not any((recovered,written,authenticated))
                      and status in IDLE|{"accepted","unconfirmed","not_due_or_already_known"})
        if reserved:
            extras = {"admittedArtists","durableAdmissionsAdded"}
            scope.require(status in ("accepted","unconfirmed","held","pilot_not_qualified",
                                    "not_due_or_already_known")
                          and type(report.get("admittedArtists")) is int
                          and type(report.get("durableAdmissionsAdded")) is int
                          and report["durableAdmissionsAdded"]==int(status=="accepted")
                          and report["admittedArtists"]>=report["durableAdmissionsAdded"])
        else:
            scope.require(status in IDLE)
    scope.require(set(report)==rehearsal.BASE|extras)
    return dict(report)
