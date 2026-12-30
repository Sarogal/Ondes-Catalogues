"""Local synthetic-only review and retention rehearsal, no mailbox mutations.

The source is injected by the offline test caller. Never invoke a native
document parser here; an independently validated worker and deployment
boundary are prerequisites for real mail. No release to any Publisher.
"""
import hmac
import json

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_mime_pipeline as pipeline

RETENTION_SECONDS=30*24*3600
MAX_ATTEMPTS=3
MAX_REVIEWS=10
MAX_PURGE=200
TOMBSTONE=json.dumps({"classification":"expired","publicationAllowed":False},
                     sort_keys=True)
TEMPORARY={"document_worker_held","document_text_unavailable"}
SAFE_REASONS=pipeline.REASONS|{"attachment_limit","attachment_encoding",
    "attachment_size","attachment_mime_conflict","message_size","invalid_binding",
    "message_held","document_held","mime_analysis_held","structured_held"}


class Held(ValueError):
    pass


def require(ok,reason="lifecycle_held"):
    if not ok:
        raise Held(reason)


def bound(db,app,key,now):
    require(app in collector.ACCOUNTS and isinstance(key,bytes) and len(key)>=32
            and type(now) is int and 0<=now<=collector.MAX_TIMESTAMP-86400)
    meta=dict(db.execute("SELECT name,value FROM meta"))
    require(meta.get("app")==app and hmac.compare_digest(meta.get("binding",""),
            collector.fingerprint(key,app,b"state",b"v1")))
    return int(meta["epoch"])


def retry(db,app,key,source,*,now,document_reader):
    """Review due attachment-only hints using an injected offline source.

    An expired or restricted observation cannot be automatically released.
    Only a receipt from the current committed UIDVALIDITY is used, and the
    exact raw message fingerprint is checked again. Results are counts only.
    All rechecked items remain private; the original observation is unchanged.
    """
    base={"status":"held","reviewed":0,"deferred":0,"terminalHeld":0,
          "publicationAllowed":False,"simulationOnly":True}
    try:
        # Never pass the production native parser through this entry point.
        require(callable(document_reader) and document_reader is not pipeline.documents.isolated_text)
        require(not isinstance(source,collector.ImapSource),"offline_only")
        db.execute("BEGIN IMMEDIATE")
        epoch=bound(db,app,key,now)
        if epoch==0 or type(source.uidvalidity) is not int or source.uidvalidity!=epoch:
            db.rollback()
            return {**base,"status":"epoch_not_ready"}
        due=db.execute(
            "SELECT digest,created,attempts FROM mail_review_queue "
            "WHERE status='pending' AND due<=? AND created>? ORDER BY due,digest LIMIT ?",
            (now,now-RETENTION_SECONDS,MAX_REVIEWS)).fetchall()
        counts={"reviewed":0,"deferred":0,"terminalHeld":0}
        for digest,created,attempts in due:
            require(type(attempts) is int and 0<=attempts<MAX_ATTEMPTS)
            observation=db.execute("SELECT hint FROM observations WHERE digest=?",(digest,)).fetchone()
            require(observation is not None)
            hint=json.loads(observation[0])
            require(hint.get("classification")=="attachment_review")
            receipt=db.execute(
                "SELECT uid FROM receipts WHERE epoch=? AND digest=? ORDER BY uid DESC LIMIT 1",
                (epoch,digest)).fetchone()
            attempts+=1
            reason="reference_unavailable"
            status="pending"
            if receipt is not None:
                try:
                    raw=source.read(receipt[0])
                except Exception:
                    raw=None
                    reason="source_temporarily_unavailable"
                if raw is not None:
                    if (not isinstance(raw,bytes) or not 0<len(raw)<=collector.MAX_BYTES
                            or not hmac.compare_digest(digest,
                              collector.fingerprint(key,app,b"message",raw))):
                        status,reason="held","message_fingerprint_mismatch"
                    else:
                        result=pipeline.analyze(raw,app,key,document_reader=document_reader)
                        if result["classification"]=="private_review":
                            status,reason="reviewed","private_review_only"
                        else:
                            reason=result.get("quarantineReason")
                            reason=reason if reason in SAFE_REASONS else "message_held"
                            status="pending" if reason in TEMPORARY else "held"
            if status=="pending" and attempts>=MAX_ATTEMPTS:
                status,reason="held","retry_limit"
            delay=collector.REVIEW_DELAY*2**attempts
            db.execute("UPDATE mail_review_queue SET attempts=?,due=?,status=?,reason=? WHERE digest=?",
                       (attempts,now+delay,status,reason,digest))
            counts[{"reviewed":"reviewed","pending":"deferred","held":"terminalHeld"}[status]]+=1
        db.commit()
        return {**base,**counts,"status":"completed"}
    except Exception:
        db.rollback()
        return base


def purge(db,app,key,*,now):
    """Bounded logical deletion of expired technical detail, not mail.

    Retain exact message fingerprint tombstones, checkpoint and epochs.
    Never touch organizer/evidence tables. Legacy rows without an explicit
    lifecycle timestamp remain held for a migration decision.
    """
    base={"status":"held","expiredObservations":0,"expiredReceipts":0,
          "expiredReviewRows":0,"mailDeleted":0,"publicationAllowed":False,
          "simulationOnly":True}
    try:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        bound(db,app,key,now)
        cutoff=now-RETENTION_SECONDS
        digests=db.execute("SELECT digest FROM observation_retention WHERE created<=? "
                           "ORDER BY created,digest LIMIT ?",(cutoff,MAX_PURGE)).fetchall()
        review=0
        for (digest,) in digests:
            require(db.execute("SELECT 1 FROM observations WHERE digest=?",(digest,)).fetchone()
                    is not None)
            review+=db.execute("DELETE FROM mail_review_queue WHERE digest=?",(digest,)).rowcount
            db.execute("UPDATE observations SET hint=? WHERE digest=?",(TOMBSTONE,digest))
            db.execute("DELETE FROM observation_retention WHERE digest=?",(digest,))
        receipts=db.execute("SELECT epoch,uid FROM receipt_retention WHERE created<=? "
                            "ORDER BY created,epoch,uid LIMIT ?",(cutoff,MAX_PURGE)).fetchall()
        for epoch,uid in receipts:
            require(db.execute("DELETE FROM receipts WHERE epoch=? AND uid=?",
                               (epoch,uid)).rowcount==1)
            db.execute("DELETE FROM receipt_retention WHERE epoch=? AND uid=?",(epoch,uid))
        db.commit()
        return {**base,"status":"completed","expiredObservations":len(digests),
                "expiredReceipts":len(receipts),"expiredReviewRows":review}
    except Exception:
        db.rollback()
        return base
