"""Explicit offline cycle rehearsal, never a deployment entry point.

Only an in-memory fixture mailbox is supported. No live source, password,
network connection, scheduler or native parser is created here. The caller
must use a disposable private fixture state and synthetic attestations.
The progress checkpoint is separate from IMAP collection; replay uses the
existing idempotent referral/evidence stores, not a Publisher.
"""
import hmac
import json

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_reporting as reporting
from scripts import ondes_mail_evidence as evidence
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_bridge_common as gate
import email.policy
from email.parser import BytesParser

MAX_FIXTURE_MESSAGES=2000
MAX_FIXTURE_BYTES=32*1024*1024
MAX_WORK=10
MAX_ATTEMPTS=3
STATUSES={"done","held","deferred"}
TERMINAL_REASONS={"plain_block_required","message_held","receipt_held",
                  "wrong_application","calendar_only_required",
                  "no_relevant_calendar_events","stale_revision",
                  "conflicting_revision","calendar_identity_conflict"}
RETRY_REASONS={"provenance_held","receipt_unavailable","organizer_held"}
MARKER="ondes-mail-fixture-cycle-v1"


class FixtureSource:
    """Fixed in-memory fixture mailbox; no external source methods."""
    def __init__(self,epoch,messages,*,next_uid=None):
        gate.require(type(epoch) is int and 0<epoch<=collector.MAX_UID
                     and type(messages) is dict and len(messages)<=MAX_FIXTURE_MESSAGES,
                     "invalid_fixture")
        gate.require(all(type(uid) is int and 0<uid<collector.MAX_UID
                    and (raw is None or type(raw) is bytes and 0<len(raw)<=collector.MAX_BYTES)
                    for uid,raw in messages.items()),"invalid_fixture")
        gate.require(sum(len(raw) for raw in messages.values() if raw is not None)
                     <=MAX_FIXTURE_BYTES,"invalid_fixture")
        self.uidvalidity=epoch
        self.uidnext=max(messages,default=0)+1 if next_uid is None else next_uid
        gate.require(type(self.uidnext) is int and max(messages,default=0)<self.uidnext
                     <=collector.MAX_UID,"invalid_fixture")
        self._messages=dict(messages)

    def uids(self,first,last):
        return sorted(uid for uid in self._messages if first<=uid<=last)

    def read(self,uid):
        return self._messages[uid]


def initialize(db,app,key):
    """Explicit fixture-only setup on already initialized private test state."""
    organizers.binding(db,app,key)
    evidence.initialize(db,app,key)
    referrals.initialize(db,app,key)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS fixture_cycle_marker (marker TEXT PRIMARY KEY)")
        db.execute("INSERT OR IGNORE INTO fixture_cycle_marker VALUES (?)",(MARKER,))
        db.execute("CREATE TABLE IF NOT EXISTS fixture_cycle_progress (epoch INTEGER NOT NULL, uid INTEGER NOT NULL, digest TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL, due INTEGER NOT NULL, PRIMARY KEY(epoch,uid))")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("fixture_setup_held") from None


def preflight(db,app,key,now):
    organizers.binding(db,app,key)
    gate.require(db.execute("SELECT marker FROM fixture_cycle_marker").fetchall()==[(MARKER,)],
                 "fixture_setup_required")
    gate.require(reporting.snapshot(db,app,key,now=now)["status"]=="simulated",
                 "fixture_snapshot_held")


def pending(db,app,key,current):
    """Bounded replay list based on committed, retained receipts."""
    epoch=lifecycle.bound(db,app,key,current)
    return db.execute(
        "SELECT r.epoch,r.uid,r.digest,json_extract(o.hint,'$.classification'),"
        "COALESCE(p.attempts,0) FROM receipts r "
        "JOIN receipt_retention t ON r.epoch=t.epoch AND r.uid=t.uid "
        "JOIN observations o ON r.digest=o.digest "
        "JOIN observation_retention a ON o.digest=a.digest "
        "LEFT JOIN fixture_cycle_progress p ON r.epoch=p.epoch AND r.uid=p.uid "
        "WHERE r.epoch=? AND t.created<=? AND t.created>? AND a.created<=? AND a.created>? "
        "AND (p.uid IS NULL OR (p.status='deferred' AND p.due<=?)) "
        "AND (json_extract(o.hint,'$.classification') IN ('discovery_hint','unclassified') "
        "OR (json_extract(o.hint,'$.classification')='attachment_review' "
        "AND EXISTS (SELECT 1 FROM mail_review_queue q WHERE q.digest=r.digest AND q.status='reviewed'))) "
        "ORDER BY r.uid LIMIT ?",
        (epoch,current,current-lifecycle.RETENTION_SECONDS,current,
         current-lifecycle.RETENTION_SECONDS,current,MAX_WORK)).fetchall()


def checkpoint(db,app,key,*,epoch,uid,digest,status,attempts,due,current):
    """Mark progress only after the downstream private transaction commits."""
    try:
        db.execute("BEGIN IMMEDIATE")
        gate.require(lifecycle.bound(db,app,key,current)==epoch and status in STATUSES
                     and type(attempts) is int and 1<=attempts<=MAX_ATTEMPTS,
                     "fixture_progress_held")
        row=db.execute("SELECT digest FROM receipts WHERE epoch=? AND uid=?",
                       (epoch,uid)).fetchone()
        gate.require(row==(digest,),"fixture_progress_held")
        previous=db.execute("SELECT digest,attempts FROM fixture_cycle_progress WHERE epoch=? AND uid=?",
                            (epoch,uid)).fetchone()
        gate.require(previous is None and attempts==1 or
                     previous is not None and previous==(digest,attempts-1),
                     "fixture_progress_held")
        db.execute("INSERT INTO fixture_cycle_progress VALUES (?,?,?,?,?,?) "
                   "ON CONFLICT(epoch,uid) DO UPDATE SET status=excluded.status,"
                   "attempts=excluded.attempts,due=excluded.due",
                   (epoch,uid,digest,status,attempts,due))
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("fixture_progress_held") from None


def calendar_only(raw):
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    attached=[p for p in pipeline.parts(message) if pipeline.attached(p)]
    return bool(attached) and all(p.get_content_type()=="text/calendar" for p in attached)


def replay(db,app,key,source,*,now,attest_fixture):
    """Replay retained work. No real verifier or native parser invoked."""
    current=referrals.clock(now)
    gate.require(type(source) is FixtureSource,"invalid_fixture")
    totals={"processedReceipts":0,"newReferrals":0,"duplicateReferrals":0,
            "refreshedReferrals":0,"calendarIdentities":0,"calendarHigherRevisions":0,
            "calendarDuplicateReceipts":0,"documentReviewOnly":0,
            "held":0,"deferred":0}
    for epoch,uid,digest,classification,attempts in pending(db,app,key,current):
        gate.require(type(attempts) is int and 0<=attempts<MAX_ATTEMPTS,
                     "fixture_progress_held")
        attempts+=1
        status="held"
        reason="source_unavailable"
        try:
            raw=source.read(uid)
        except KeyError:
            raw=None
        if raw is not None and not hmac.compare_digest(
                digest,collector.fingerprint(key,app,b"message",raw)):
            reason="fingerprint_mismatch"
        elif raw is not None:
            if classification=="attachment_review" and not calendar_only(raw):
                # Native document isolation and nominative handoff remain
                # unfinished. A successful mock OCR does not yield a lead.
                status="done"
                totals["documentReviewOnly"]+=1
            else:
                attestation,verifier=attest_fixture(raw,app,key,now)
                if classification=="attachment_review":
                    result=evidence.record_calendar_mail(db,app,key,raw,now=now,
                              attestation=attestation,verify_attestation=verifier)
                    if result["status"] in {"recorded","duplicate"}:
                        status="done"
                        totals["calendarIdentities"]+=result["newIdentities"]
                        totals["calendarHigherRevisions"]+=result["higherRevisions"]
                        totals["calendarDuplicateReceipts"]+=result["duplicateReceipts"]
                    else:
                        reason=result["reason"]
                else:
                    result=referrals.enqueue(raw,db,app,key,now=now,
                              attestation=attestation,verify_attestation=verifier)
                    if result["status"]=="simulated":
                        status="done"
                        totals["newReferrals"]+=result["enqueued"]
                        totals["duplicateReferrals"]+=result["duplicates"]
                        totals["refreshedReferrals"]+=result["refreshed"]
                    else:
                        reason=result["reason"]
        if status!="done":
            if reason in RETRY_REASONS|{"source_unavailable"} and attempts<MAX_ATTEMPTS:
                status="deferred"
            elif reason not in TERMINAL_REASONS|RETRY_REASONS|{"source_unavailable","fingerprint_mismatch"}:
                # Unknown/integrity/capacity errors halt instead of silently
                # marking the message as handled.
                raise gate.Held("fixture_replay_held")
        checkpoint(db,app,key,epoch=epoch,uid=uid,digest=digest,status=status,
                   attempts=attempts,due=current+collector.REVIEW_DELAY*2**(attempts-1),
                   current=current)
        totals["processedReceipts"]+=1
        if status in {"held","deferred"}:
            totals[status]+=1
    return totals


def run(state_path,app,key,*,epoch,messages,now,bootstrap,attest_fixture,
        document_reader=None,next_uid=None,pdf_snapshots=None,pdf_today=None):
    """One explicit fixture cycle under the existing per-state local lock.

    Collection, optional mocked document review, replay and report are
    separately committed stages. A partial failure never claims completion.
    Per-invocation counters can be incomplete after a crash; the durable
    reporting snapshot is the source of queue stock, not a lifetime KPI.
    """
    base={"status":"held","stage":"setup","collection":None,"review":None,
          "replay":None,"pdf":None,"report":None,"simulationOnly":True,
          "publicationAllowed":False,"productionWrites":0}
    result=dict(base)
    db=None
    try:
        gate.require(callable(attest_fixture) and
                     (document_reader is None or callable(document_reader)
                      and document_reader is not pipeline.documents.isolated_text),
                     "invalid_fixture")
        pdf_enabled=pdf_snapshots is not None or pdf_today is not None
        if pdf_enabled:
            gate.require(document_reader is not None and pdf_snapshots is not None and
                         pdf_today is not None,"invalid_fixture")
            from scripts import ondes_mail_pdf_cycle as pdf_cycle
        source=FixtureSource(epoch,messages,next_uid=next_uid)
        current=referrals.clock(now)
        with collector.cycle_lock(state_path):
            db=collector.open_state(state_path,app,key)
            try:
                preflight(db,app,key,now)
                if pdf_enabled:
                    pdf_cycle.preflight(db,app,key,today=pdf_today,snapshots=pdf_snapshots)
                result["stage"]="collection"
                result["collection"]=collector.collect(source,db,app,key,
                                           bootstrap=bootstrap,observed_at=current)
                result["stage"]="review"
                if document_reader is not None:
                    result["review"]=lifecycle.retry(db,app,key,source,now=current,
                                                     document_reader=document_reader)
                    gate.require(result["review"]["status"]=="completed",
                                 "fixture_review_held")
                result["stage"]="replay"
                result["replay"]=replay(db,app,key,source,now=now,
                                         attest_fixture=attest_fixture)
                if pdf_enabled:
                    result["stage"]="pdf"
                    result["pdf"]=pdf_cycle.run_locked(db,app,key,source,now=now,today=pdf_today,
                                     snapshots=pdf_snapshots,attest_fixture=attest_fixture,
                                     document_reader=document_reader)
                    gate.require(result["pdf"]["status"]=="simulated","fixture_pdf_held")
                result["stage"]="report"
                result["report"]=reporting.snapshot(db,app,key,now=now)
                gate.require(result["report"]["status"]=="simulated","fixture_snapshot_held")
                return {**result,"status":"simulated","stage":"complete"}
            finally:
                db.close()
    except Exception:
        return {**result,"status":"partial" if result["collection"] is not None else "held"}
