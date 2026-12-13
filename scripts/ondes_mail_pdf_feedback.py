"""Durable per-claim PDF fixture diagnostics, never actual motor outcomes.

Only authenticated local metadata is stored. The fixture reader and
snapshot fingerprints are not production attestations.
"""
import datetime as dt
import json
import hmac

from scripts import ondes_mail_pdf_queue as queue
from scripts import ondes_mail_pdf_consumer as pdf
from scripts import ondes_mail_fixture_feedback as feedback
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_referral_consumer as consumer

SCHEMA="ondes.mail.pdf-diagnostic.fixture.v1"
MAX_ROWS=10000
OUTCOMES=feedback.OUTCOMES|{"potential_enrichment"}
FIELDS={"schema","app","batch","batchTag","route","claim","snapshot","day","outcome","checked","expires"}


def initialize(db,app,key):
    try:
        db.execute("BEGIN IMMEDIATE")
        queue.marker(db)
        organizers.load(db,app,key)
        gate.require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixture_pdf_batches'").fetchone() is not None,
                     "pdf_queue_setup_required")
        db.execute("CREATE TABLE IF NOT EXISTS fixture_pdf_feedback (id TEXT PRIMARY KEY, payload BLOB NOT NULL, tag TEXT NOT NULL, expires INTEGER NOT NULL)")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("pdf_feedback_setup_held") from None


def identifier(key,app,batch,route,claim):
    return queue.mac(key,app,b"fixture-pdf-feedback-id",[batch,route,claim])


def tag(key,app,payload):
    return collector.fingerprint(key,app,b"fixture-pdf-feedback-row",payload)


def classify(route,metrics):
    # A generic changed lineup is not proof of an addition. Only the
    # specific daily review signals without conflicting/partial signals
    # support a potential enrichment (still not an approved change).
    if (route=="festivals" and metrics["festivalExistingEditionHint"]==1
            and (metrics["festivalDailyNewDateReview"] or metrics["festivalDailyAdditionsReview"])
            and not any(metrics[k] for k in ("pastCandidates","festivalEditionAmbiguous",
                     "festivalDateConflict","festivalDailyConflict","festivalPartialLineupHeld",
                     "festivalLineupChangeReview","festivalDailyPartialHint"))):
        return "potential_enrichment"
    return feedback.classify(route,metrics)


def decode(record,app,key):
    ident,payload,seal,expires=record
    gate.require(type(payload) is bytes and 0<len(payload)<=2048
                 and queue.valid_hex(seal) and hmac.compare_digest(seal,tag(key,app,payload)),
                 "pdf_feedback_integrity")
    value=json.loads(payload)
    gate.require(type(value) is dict and set(value)==FIELDS
                 and organizers.canonical(value)==payload and value["schema"]==SCHEMA
                 and value["app"]==app and value["route"] in refs.ROUTES[app].values()
                 and value["outcome"] in OUTCOMES
                 and all(queue.valid_hex(value[k]) for k in ("batch","batchTag","claim","snapshot"))
                 and ident==identifier(key,app,value["batch"],value["route"],value["claim"])
                 and type(value["checked"]) is int and type(expires) is int
                 and type(value["expires"]) is int
                 and 0<=value["checked"]<expires==value["expires"]<=collector.MAX_TIMESTAMP
                 and type(value["day"]) is str
                 and dt.date.fromisoformat(value["day"]).isoformat()==value["day"],
                 "pdf_feedback_integrity")
    return value


def store(db,app,key,source,item,*,oid,raw,route,outcomes,pin,day,current):
    """Atomic per-route batch update, after every diagnostic has succeeded."""
    record,row,saved=item
    try:
        gate.require(source.uidvalidity==row["reference"]["uidValidity"] and
                     source.read(row["reference"]["uid"])==raw,"reference_changed")
        expected={c["claim"] for c in row["claims"] if c["route"]==route}
        gate.require(expected and set(outcomes)==expected and
                     all(v in OUTCOMES for v in outcomes.values()),"claim_binding_held")
        db.execute("BEGIN IMMEDIATE")
        queue.marker(db)
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        actual=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches WHERE id=?",
                          (record[0],)).fetchone()
        gate.require(actual==record and queue.available(db,app,key,row,current)==saved,
                     "reference_changed")
        counts={"recorded":0,"revised":0,"unchanged":0}
        writes=[]
        for claim,outcome in sorted(outcomes.items()):
            ident=identifier(key,app,record[0],route,claim)
            old=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_feedback WHERE id=?",
                           (ident,)).fetchone()
            if old:
                prior=decode(old,app,key)
                gate.require(prior["checked"]<=current,"pdf_feedback_integrity")
                if (prior["batchTag"],prior["snapshot"],prior["day"],prior["outcome"])==(record[2],pin,day,outcome):
                    counts["unchanged"]+=1
                    continue
            value={"schema":SCHEMA,"app":app,"batch":record[0],"batchTag":record[2],
                   "route":route,"claim":claim,"snapshot":pin,"day":day,"outcome":outcome,
                   "checked":current,"expires":row["expires"]}
            encoded=organizers.canonical(value)
            seal=tag(key,app,encoded)
            decode((ident,encoded,seal,row["expires"]),app,key)
            writes.append((ident,encoded,seal,row["expires"]))
            counts["revised" if old else "recorded"]+=1
        gate.require(db.execute("SELECT count(*) FROM fixture_pdf_feedback").fetchone()[0]
                     +counts["recorded"]<=MAX_ROWS,"pdf_feedback_limit")
        db.executemany("INSERT INTO fixture_pdf_feedback VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE "
                       "SET payload=excluded.payload,tag=excluded.tag,expires=excluded.expires",writes)
        db.commit()
        return counts
    except Exception:
        db.rollback()
        raise gate.Held("pdf_feedback_write_held") from None


def evaluate(db,app,key,source,*,route,now,today,snapshots,attest_fixture,document_reader,offset=0):
    base={"status":"held","examinedBatches":0,"recorded":0,"revised":0,"unchanged":0,
          "heldBatches":0,"heldClaims":0,"nextOffset":None,"skipped":None,
          "simulationOnly":True,"publicationAllowed":False,"productionWrites":0,
          "motorOutcomesMeasured":False,"snapshotCoverageGuaranteed":False}
    result=dict(base)
    try:
        gate.require(type(source) is fixture.FixtureSource and type(today) is dt.date
                     and route in refs.ROUTES[app].values() and type(snapshots) is dict
                     and callable(attest_fixture) and callable(document_reader)
                     and document_reader is not pipeline.documents.isolated_text
                     and type(offset) is int and 0<=offset<=queue.MAX_BATCHES,"invalid_context")
        current=refs.clock(now)
        fixture.preflight(db,app,key,now)
        gate.require(source.uidvalidity==lifecycle.bound(db,app,key,current),"receipt_unavailable")
        gate.require(db.execute("SELECT count(*) FROM fixture_pdf_feedback").fetchone()[0]<=MAX_ROWS,
                     "pdf_feedback_limit")
        pin=feedback.snapshot_fingerprint(app,key,snapshots,today)
        ctx=consumer.context(app,snapshots,today)
        selected,skipped,examined,count=pdf.select(db,app,key,route=route,current=current,offset=offset)
        result["examinedBatches"]=examined
        for item in selected:
            expected=sum(c["route"]==route for c in item[1]["claims"])
            try:
                candidates,oid,raw=pdf.exact(db,app,key,source,item,route=route,now=now,
                                            attest_fixture=attest_fixture,document_reader=document_reader)
                gate.require(len(candidates)==expected and expected>0,"claim_binding_held")
                outcomes={}
                for candidate in candidates:
                    claim=queue.mac(key,app,b"referral-claim",candidate)
                    gate.require(claim not in outcomes,"claim_binding_held")
                    outcomes[claim]=classify(route,consumer.diagnostic(app,candidate,ctx,today))
                gate.require(feedback.snapshot_fingerprint(app,key,snapshots,today)==pin,
                             "snapshot_changed")
                counts=store(db,app,key,source,item,oid=oid,raw=raw,route=route,
                             outcomes=outcomes,pin=pin,day=today.isoformat(),current=current)
                for k,v in counts.items():
                    result[k]+=v
            except (gate.Held,KeyError):
                result["heldBatches"]+=1
                result["heldClaims"]+=expected
        return {**result,"status":"simulated","nextOffset":offset+examined if offset+examined<count else None,
                "skipped":skipped}
    except Exception:
        db.rollback()
        return {**result,"status":"partial" if result["recorded"] or result["revised"] else "held"}


def audit_snapshot(db,app,key,*,current,state):
    gate.require(db.in_transaction,"pdf_feedback_integrity")
    queue.marker(db)
    organizers.binding(db,app,key)
    owners={queue.mac(key,app,b"referral-organization",oid)
            for oid,row in state.items() if not row["revoked"] and row["identityLevel"]==1}
    counts={route:{outcome:0 for outcome in sorted(OUTCOMES)}
            for route in sorted(refs.ROUTES[app].values())}
    stale=0
    for n,record in enumerate(db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_feedback"),1):
        gate.require(n<=MAX_ROWS,"pdf_feedback_limit")
        value=decode(record,app,key)
        batch=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches WHERE id=?",
                         (value["batch"],)).fetchone()
        if batch is not None:
            row=queue.decode(batch,app,key)
        if (value["expires"]<=current or value["checked"]>current or batch is None
                or batch[2]!=value["batchTag"]):
            stale+=1
            continue
        gate.require(value["expires"]==row["expires"] and
                     {"route":value["route"],"claim":value["claim"]} in row["claims"],
                     "pdf_feedback_integrity")
        if row["owner"] not in owners:
            stale+=1
            continue
        try:
            queue.available(db,app,key,row,current)
        except gate.Held:
            stale+=1
            continue
        counts[value["route"]][value["outcome"]]+=1
    return {"status":"simulated","byMotor":counts,"staleOrUnavailable":stale,
            "snapshotFreshnessGuaranteed":False,"motorOutcomesMeasured":False}


def audit(db,app,key,*,now):
    try:
        current=refs.clock(now)
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        result=audit_snapshot(db,app,key,current=current,state=state)
        db.commit()
        return result
    except Exception:
        db.rollback()
        return {"status":"held","byMotor":None,"motorOutcomesMeasured":False}


def purge(db,app,key,*,now):
    base={"status":"held","expiredDiagnosticsRemoved":0,"publicationAllowed":False,"simulationOnly":True}
    try:
        current=refs.clock(now)
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        queue.marker(db)
        organizers.binding(db,app,key)
        expired=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_feedback WHERE expires<=? "
                           "ORDER BY expires,id LIMIT ?",(current,lifecycle.MAX_PURGE)).fetchall()
        for record in expired:
            decode(record,app,key)
            db.execute("DELETE FROM fixture_pdf_feedback WHERE id=?",(record[0],))
        db.commit()
        return {**base,"status":"simulated","expiredDiagnosticsRemoved":len(expired)}
    except Exception:
        db.rollback()
        return base
