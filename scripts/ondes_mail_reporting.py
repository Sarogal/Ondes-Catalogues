"""Read-only aggregate activity report for the offline mail rehearsal.

Counts describe retained local records, not lifetime totals or actual motor
admissions. Missing evidence is represented by None, never by a fake zero.
No identity, raw field, fingerprint, UID, address, link or event leaves.
"""
import datetime as dt

from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_lifecycle as lifecycle

SCHEMA="ondes.mail.activity.private.simulation.v1"
RECEIPTS={"duplicate","oversized_held","discovery_hint","attachment_review",
          "unclassified","ignored","quarantined"}
OBSERVATIONS=RECEIPTS-{"duplicate","oversized_held"}
REVIEWS={"pending","reviewed","held"}
MAX_WINDOW_DAYS=30


def grouped(db,sql,args,allowed):
    result={name:0 for name in sorted(allowed)}
    for label,count in db.execute(sql,args):
        gate.require(label in allowed and type(count) is int and count>=0,
                     "report_integrity")
        result[label]=count
    return result


def unmeasured_routes(app):
    return {route:{"admissibleNewMailOnly":None,"admissibleUpdates":None,
                   "alreadyInCatalogue":None,"crossSourceDuplicatesAvoided":None,
                   "published":None}
            for route in sorted(referrals.ROUTES.get(app,{}).values())}


def snapshot(db,app,key,*,now,days=7):
    """Single SQLite snapshot of one account. No writes or external calls.

    Receipt and observation windows are based on collection timestamps,
    not event dates. Purged/legacy history is not reconstructed. Queue
    and organization counts describe the current snapshot, not the window.
    """
    base={"schema":SCHEMA,"app":app if app in referrals.ROUTES else None,
          "status":"held","simulationOnly":True,"publicationAllowed":False,
          "window":None,"activity":None,"organizations":None,"reviewQueue":None,
          "referrals":None,"fixtureDiagnostics":None,"fixturePDFQueue":None,"fixturePDFDiagnostics":None,"outcomesByMotor":unmeasured_routes(app),
          "attachmentFilesAnalyzed":None,"confirmedPrivacyIncidents":None,
          "motorOutcomesMeasured":False,"lifetimeTotalsMeasured":False}
    try:
        gate.require(type(days) is int and 1<=days<=MAX_WINDOW_DAYS,"invalid_window")
        current=referrals.clock(now)
        start=current-days*86400
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        referrals_report=referrals.audit_snapshot(db,app,key,current=current,state=state)
        receipt_counts=grouped(db,
            "SELECT r.status,count(*) FROM receipts r JOIN receipt_retention t "
            "ON r.epoch=t.epoch AND r.uid=t.uid WHERE t.created>? AND t.created<=? GROUP BY r.status",
            (start,current),RECEIPTS)
        observations=grouped(db,
            "SELECT json_extract(o.hint,'$.classification'),count(*) FROM observations o "
            "JOIN observation_retention t ON o.digest=t.digest "
            "WHERE t.created>? AND t.created<=? GROUP BY json_extract(o.hint,'$.classification')",
            (start,current),OBSERVATIONS)
        review=grouped(db,"SELECT status,count(*) FROM mail_review_queue "
            "WHERE created<=? AND created>? GROUP BY status",
            (current,current-lifecycle.RETENTION_SECONDS),REVIEWS)
        deferred=db.execute("SELECT count(*) FROM mail_review_queue WHERE status='pending' "
            "AND created<=? AND created>? AND due<=?",
            (current,current-lifecycle.RETENTION_SECONDS,current)).fetchone()[0]
        expired=db.execute("SELECT count(*) FROM mail_review_queue WHERE created<=?",
            (current-lifecycle.RETENTION_SECONDS,)).fetchone()[0]
        legacy=db.execute("SELECT count(*) FROM receipts r LEFT JOIN receipt_retention t "
            "ON r.epoch=t.epoch AND r.uid=t.uid WHERE t.uid IS NULL").fetchone()[0]
        tombstones=db.execute("SELECT count(*) FROM observations WHERE hint=?",
                              (lifecycle.TOMBSTONE,)).fetchone()[0]
        organizations={"registered":len(state),
            "identified":sum(not r["revoked"] and r["identityLevel"]==1 for r in state.values()),
            "candidate":sum(not r["revoked"] and r["identityLevel"]==0 for r in state.values()),
            "revoked":sum(r["revoked"] for r in state.values()),
            "authenticatedProfessionalSources":None}
        # These are observed records rather than delivery counts. A rescan
        # can count the same original mail as another receipt.
        activity={"retainedReceipts":sum(receipt_counts.values()),
            "receiptStatuses":receipt_counts,
            "uniqueNewObservations":sum(observations.values()),
            "observationStatuses":observations,
            "exactDuplicateReceipts":receipt_counts["duplicate"],
            "messagesWithUnqualifiedDiscoveryHints":observations["discovery_hint"],
            "messagesAwaitingAttachmentAnalysisAtCollection":observations["attachment_review"],
            "retainedLegacyReceiptsWithoutTimestamp":legacy,
            "deduplicationTombstones":tombstones}
        fixture_diagnostics=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixture_feedback'").fetchone():
            # Lazy import: reporting is also used by the fixture cycle.
            from scripts import ondes_mail_fixture_feedback as feedback
            fixture_diagnostics=feedback.audit_snapshot(db,app,key,current=current,state=state)
        pdf_queue=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixture_pdf_batches'").fetchone():
            from scripts import ondes_mail_pdf_queue as documents
            pdf_queue=documents.audit_snapshot(db,app,key,current=current,state=state)
        pdf_diagnostics=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixture_pdf_feedback'").fetchone():
            from scripts import ondes_mail_pdf_feedback as pdf_feedback
            pdf_diagnostics=pdf_feedback.audit_snapshot(db,app,key,current=current,state=state)
        gate.require(deferred<=review["pending"],"report_integrity")
        db.commit()
        return {**base,"status":"simulated",
                "window":{"startExclusiveUtc":dt.datetime.fromtimestamp(start,dt.timezone.utc).isoformat(),
                          "endInclusiveUtc":dt.datetime.fromtimestamp(current,dt.timezone.utc).isoformat(),
                          "days":days,"retainedRecordsOnly":True,
                          "completeHistoryGuaranteed":False},
                "activity":activity,"organizations":organizations,
                "fixtureDiagnostics":fixture_diagnostics,"fixturePDFQueue":pdf_queue,"fixturePDFDiagnostics":pdf_diagnostics,
                "reviewQueue":{**review,"due":deferred,"expiredAwaitingPurge":expired},
                "referrals":{"pending":referrals_report["pending"],
                             "expired":referrals_report["expired"],
                             "unavailable":referrals_report["unavailable"],
                             "revokedOrUnknown":referrals_report["revokedOrUnknown"],
                             "pendingByMotor":referrals_report["routes"]}}
    except Exception:
        db.rollback()
        return base


def consolidate(accounts,*,now,days=7):
    """Report each application independently; do not sum overlapping stages.

    accounts maps app to its own (db,key). Failure or missing setup is not
    replaced by zero. No cross-application record or identifier is exposed.
    """
    reports={}
    for app in referrals.ROUTES:
        account=accounts.get(app)
        if account is None:
            reports[app]={"status":"unavailable","app":app,
                          "outcomesByMotor":unmeasured_routes(app)}
        else:
            db,key=account
            reports[app]=snapshot(db,app,key,now=now,days=days)
    return {"schema":SCHEMA,"simulationOnly":True,"publicationAllowed":False,
            "status":"simulated" if all(r["status"]=="simulated" for r in reports.values())
                     else "partial",
            "applications":reports,"motorOutcomesMeasured":False}
