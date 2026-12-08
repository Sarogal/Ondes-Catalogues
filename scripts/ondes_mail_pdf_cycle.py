"""Opt-in PDF orchestration inside the locked offline fixture cycle.

Independent rotating sweeps revisit previously reviewed receipts and
diagnostic pages. No real mailbox, native parser, scheduler or Publisher.
Progress is committed after downstream idempotent transactions.
"""
import datetime as dt
import email.policy
from email.parser import BytesParser
import hmac
import json

from scripts import ondes_mail_pdf_queue as queue
from scripts import ondes_mail_pdf_feedback as feedback
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_referral_consumer as consumer

SCHEMA="ondes.mail.pdf-sweep.fixture.v1"
MAX_SCAN=5
EXPECTED_HELD={"provenance_held","receipt_unavailable","review_required",
               "pdf_only_required","message_held","pdf_extraction_conflict",
               "claim_binding_held","wrong_application"}


def encode(app,key,value):
    raw=organizers.canonical(value)
    return raw,collector.fingerprint(key,app,b"fixture-pdf-sweep",raw)


def initial(app,epoch=0):
    return {"schema":SCHEMA,"app":app,"epoch":epoch,"lastUid":0,
            "offsets":{route:0 for route in sorted(refs.ROUTES[app].values())}}


def load(db,app,key):
    queue.marker(db)
    organizers.binding(db,app,key)
    records=db.execute("SELECT payload,tag FROM fixture_pdf_sweep").fetchall()
    gate.require(len(records)==1,"pdf_sweep_integrity")
    raw,tag=records[0]
    gate.require(type(raw) is bytes and 0<len(raw)<=2048 and queue.valid_hex(tag)
                 and hmac.compare_digest(tag,collector.fingerprint(key,app,b"fixture-pdf-sweep",raw)),
                 "pdf_sweep_integrity")
    value=json.loads(raw)
    gate.require(type(value) is dict and set(value)==set(initial(app))
                 and organizers.canonical(value)==raw and value["schema"]==SCHEMA
                 and value["app"]==app
                 and all(type(value[k]) is int and 0<=value[k]<=collector.MAX_UID
                         for k in ("epoch","lastUid"))
                 and type(value["offsets"]) is dict
                 and set(value["offsets"])==set(refs.ROUTES[app].values())
                 and all(type(v) is int and 0<=v<=queue.MAX_BATCHES
                         for v in value["offsets"].values()),"pdf_sweep_integrity")
    return (raw,tag),value


def initialize(db,app,key):
    """Explicit fixture setup; never invoked automatically by a cycle."""
    queue.initialize(db,app,key)
    feedback.initialize(db,app,key)
    try:
        db.execute("BEGIN IMMEDIATE")
        queue.marker(db)
        organizers.binding(db,app,key)
        db.execute("CREATE TABLE IF NOT EXISTS fixture_pdf_sweep (id INTEGER PRIMARY KEY CHECK(id=1), payload BLOB NOT NULL, tag TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO fixture_pdf_sweep VALUES (1,?,?)",encode(app,key,initial(app)))
        load(db,app,key)
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("pdf_sweep_setup_held") from None


def preflight(db,app,key,*,today,snapshots):
    gate.require(type(today) is dt.date and type(snapshots) is dict,"invalid_context")
    load(db,app,key)
    # Validate the editorial context before collecting anything in opt-in mode.
    feedback.feedback.snapshot_fingerprint(app,key,snapshots,today)
    consumer.context(app,snapshots,today)
    for table in ("fixture_pdf_batches","fixture_pdf_feedback"):
        gate.require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                (table,)).fetchone() is not None,"pdf_sweep_setup_required")


def checkpoint(db,app,key,*,expected,value,current):
    try:
        db.execute("BEGIN IMMEDIATE")
        actual,_=load(db,app,key)
        gate.require(actual==expected and value["epoch"]==lifecycle.bound(db,app,key,current),
                     "pdf_sweep_changed")
        db.execute("UPDATE fixture_pdf_sweep SET payload=?,tag=? WHERE id=1",encode(app,key,value))
        load(db,app,key)
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("pdf_sweep_checkpoint_held") from None


def pending(db,app,key,*,epoch,current,last_uid):
    gate.require(epoch>0 and epoch==lifecycle.bound(db,app,key,current),"receipt_unavailable")
    # The latest receipt per message in the current epoch; old replay progress
    # is intentionally irrelevant, including legacy documentReviewOnly rows.
    return db.execute(
        "SELECT r.uid,r.digest FROM receipts r "
        "JOIN receipt_retention t ON r.epoch=t.epoch AND r.uid=t.uid "
        "JOIN observations o ON r.digest=o.digest "
        "JOIN observation_retention a ON r.digest=a.digest "
        "JOIN mail_review_queue q ON r.digest=q.digest "
        "WHERE r.epoch=? AND r.uid>? AND t.created<=? AND t.created>? "
        "AND a.created<=? AND a.created>? AND q.created<=? AND q.created>? "
        "AND json_extract(o.hint,'$.classification')='attachment_review' "
        "AND q.status='reviewed' AND q.reason='private_review_only' "
        "AND r.uid=(SELECT max(x.uid) FROM receipts x WHERE x.epoch=r.epoch AND x.digest=r.digest) "
        "ORDER BY r.uid LIMIT ?",
        (epoch,last_uid,current,current-lifecycle.RETENTION_SECONDS,
         current,current-lifecycle.RETENTION_SECONDS,current,current-lifecycle.RETENTION_SECONDS,
         MAX_SCAN)).fetchall()


def pdf_only(raw):
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    leaves=pipeline.parts(message)
    attachments=[p for p in leaves if pipeline.attached(p)]
    body=[p for p in leaves if not pipeline.attached(p)]
    return (len(attachments)==1 and attachments[0].get_content_type()=="application/pdf"
            and len(body)<=1 and all(p.get_content_type()=="text/plain" for p in body))


def run_locked(db,app,key,source,*,now,today,snapshots,attest_fixture,document_reader):
    """Internal opt-in stage called under fixture.run's existing state lock."""
    base={"status":"held","scan":None,"diagnosticsByMotor":None,
          "receiptSweepWrapped":False,"simulationOnly":True,
          "publicationAllowed":False,"productionWrites":0,
          "snapshotCoverageGuaranteed":False,"motorOutcomesMeasured":False}
    result=dict(base)
    try:
        gate.require(type(source) is fixture.FixtureSource and callable(attest_fixture)
                     and callable(document_reader) and document_reader is not pipeline.documents.isolated_text,
                     "invalid_context")
        preflight(db,app,key,today=today,snapshots=snapshots)
        current=refs.clock(now)
        fixture.preflight(db,app,key,now)
        epoch=lifecycle.bound(db,app,key,current)
        gate.require(epoch==source.uidvalidity,"receipt_unavailable")
        expected,value=load(db,app,key)
        if value["epoch"]!=epoch:
            value=initial(app,epoch)
        rows=pending(db,app,key,epoch=epoch,current=current,last_uid=value["lastUid"])
        counts={"examinedReceipts":0,"otherDocuments":0,"unavailable":0,
                "held":0,"newBatches":0,"newClaims":0,"duplicateBatches":0,"refreshedBatches":0}
        result["scan"]=counts
        for uid,digest in rows:
            counts["examinedReceipts"]+=1
            try:
                raw=source.read(uid)
            except KeyError:
                raw=None
            if (type(raw) is not bytes or not hmac.compare_digest(digest,
                    collector.fingerprint(key,app,b"message",raw))):
                counts["unavailable"]+=1
                continue
            if not pdf_only(raw):
                counts["otherDocuments"]+=1
                continue
            report=queue.enqueue(db,app,key,source,uid=uid,now=now,attest_fixture=attest_fixture,
                                 document_reader=document_reader)
            if report["status"]=="simulated":
                for field in ("newBatches","newClaims","duplicateBatches","refreshedBatches"):
                    counts[field]+=report[field]
            else:
                gate.require(report["reason"] in EXPECTED_HELD,"pdf_sweep_enqueue_held")
                counts["held"]+=1
        wrapped=len(rows)<MAX_SCAN
        value["lastUid"]=0 if wrapped else rows[-1][0]
        result["receiptSweepWrapped"]=wrapped
        result["diagnosticsByMotor"]={}
        for route in sorted(refs.ROUTES[app].values()):
            report=feedback.evaluate(db,app,key,source,route=route,now=now,today=today,
                       snapshots=snapshots,attest_fixture=attest_fixture,document_reader=document_reader,
                       offset=value["offsets"][route])
            result["diagnosticsByMotor"][route]=report
            gate.require(report["status"]=="simulated","pdf_sweep_diagnostic_held")
            value["offsets"][route]=report["nextOffset"] or 0
        # A crash before this commit replays the page; queue and feedback
        # writes are idempotent. Offsets can shift, so repeated sweeps are
        # required and no stable coverage or production outcomes are claimed.
        checkpoint(db,app,key,expected=expected,value=value,current=current)
        return {**result,"status":"simulated"}
    except Exception:
        db.rollback()
        return {**result,"status":"partial" if result["scan"] is not None else "held"}
