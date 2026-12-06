"""Validate aggregate common-cycle rehearsal reports before public logging.

No artist names, identities, paths, raw exceptions, timestamps from private
records, or arbitrary strings are permitted. Independent of controller I/O.
"""
from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_batch_qualification import MAX_BATCH_IDS

STATUSES = {
    "none": {"held","not_due"},
    "private_recovery": {"would_recover"},
    "reciprocal_recovery": {"held","would_recover"},
    "archive": {"would_prepare_archive"},
    "archive_refresh": {"held","no_refresh_candidates","refresh_required","unchanged"},
    "batch_qualification": {"held","not_due","refresh_required","would_qualify"},
    "discovery": {"held","not_due","other_lane","would_recover","requires_separate_recovery",
                  "plan_changed","would_execute"},
    "name_research": {"held","not_due","other_lane","would_recover","requires_separate_recovery",
                      "plan_changed","would_execute"},
    "reciprocal_admission": {"held","not_due","other_lane","other_recovery",
                            "pilot_not_qualified","would_execute"},
}
FLAGS = ("archiveAuthenticated","reservationWritten","historyWritten",
         "reservationRecovered","eventPublicationAllowed")
BASE = {"mode","action","status",*FLAGS}
OPTIONAL = {
    "archive": {"candidateCount"},
    "archive_refresh": {"changedFiles"},
    "batch_qualification": {"candidateCount","qualifiedProofCount"},
}


def validate(report):
    scope.require(isinstance(report,dict) and BASE <= set(report)
                  and report["mode"] == "preview"
                  and isinstance(report["action"],str) and report["action"] in STATUSES)
    action = report["action"]
    scope.require(isinstance(report["status"],str) and report["status"] in STATUSES[action]
                  and set(report) == BASE | OPTIONAL.get(action,set()))
    for flag in FLAGS:
        scope.require(type(report[flag]) is bool)
        if flag != "archiveAuthenticated":
            scope.require(report[flag] is False)
    scope.require(not report["archiveAuthenticated"] or action in
                  ("archive_refresh","batch_qualification"))
    if "candidateCount" in report:
        scope.require(type(report["candidateCount"]) is int and 0<=report["candidateCount"]<=MAX_BATCH_IDS)
    if "qualifiedProofCount" in report:
        scope.require(type(report["qualifiedProofCount"]) is int and report["qualifiedProofCount"]==0)
    if "changedFiles" in report:
        scope.require(type(report["changedFiles"]) is int and 0<=report["changedFiles"]<=2)
    if report["status"] in ("would_qualify","refresh_required","unchanged"):
        scope.require(report["archiveAuthenticated"] is True)
    if report["status"] == "would_qualify":
        scope.require(report["candidateCount"]>0)
    return dict(report)
