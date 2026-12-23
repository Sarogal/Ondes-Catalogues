"""Separate durable PDF claim batches for offline fixture rehearsal only.

No raw text, fields, attachment bytes, names, source IDs or production
authority are stored. No automatic cycle entry point. The reader profile
is an explicit fixture contract, not certification of the extractor.
"""
import hmac
import json

from scripts import ondes_mail_pdf_bridge as bridge
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as refs

SCHEMA="ondes.mail.pdf-batch.fixture.v1"
PROFILE="explicit-single-page-pdf-fixture-v1"
MAX_BATCHES=10000
MAX_PAYLOAD=16384
FIELDS={"schema","profile","app","message","attachment","extraction","owner",
        "reference","claims","created","expires"}


def mac(key,app,purpose,value):
    return refs.mac(key,app,purpose,value)


def marker(db):
    gate.require(db.execute("SELECT marker FROM fixture_cycle_marker").fetchall()==[(fixture.MARKER,)],
                 "fixture_setup_required")


def initialize(db,app,key):
    try:
        db.execute("BEGIN IMMEDIATE")
        organizers.binding(db,app,key)
        organizers.load(db,app,key)
        marker(db)
        db.execute("CREATE TABLE IF NOT EXISTS fixture_pdf_batches (id TEXT PRIMARY KEY, payload BLOB NOT NULL, tag TEXT NOT NULL, expires INTEGER NOT NULL)")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("pdf_queue_setup_held") from None


def identifier(key,app,message):
    return mac(key,app,b"fixture-pdf-batch-id",message)


def tag(key,app,payload):
    return collector.fingerprint(key,app,b"fixture-pdf-batch-row",payload)


def valid_hex(value):
    return type(value) is str and bool(refs.HEX.fullmatch(value))


def decode(dbrow,app,key):
    ident,payload,seal,expires=dbrow
    gate.require(type(payload) is bytes and 0<len(payload)<=MAX_PAYLOAD
                 and valid_hex(seal) and hmac.compare_digest(seal,tag(key,app,payload)),
                 "pdf_queue_integrity")
    value=json.loads(payload)
    gate.require(type(value) is dict and set(value)==FIELDS
                 and organizers.canonical(value)==payload and value["schema"]==SCHEMA
                 and value["profile"]==PROFILE and value["app"]==app
                 and all(valid_hex(value[k]) for k in ("message","attachment","extraction","owner"))
                 and ident==identifier(key,app,value["message"]),"pdf_queue_integrity")
    ref=value["reference"]
    gate.require(type(ref) is dict and set(ref)=={"uidValidity","uid"}
                 and all(type(v) is int and 0<v<=collector.MAX_UID for v in ref.values())
                 and type(value["created"]) is int and type(expires) is int
                 and type(value["expires"]) is int
                 and 0<=value["created"]<expires==value["expires"]<=collector.MAX_TIMESTAMP,
                 "pdf_queue_integrity")
    claims=value["claims"]
    gate.require(type(claims) is list and 0<len(claims)<=refs.MAX_BATCH
                 and all(type(c) is dict and set(c)=={"route","claim"} and
                         c["route"] in refs.ROUTES[app].values() and valid_hex(c["claim"])
                         for c in claims),"pdf_queue_integrity")
    order=[(c["route"],c["claim"]) for c in claims]
    gate.require(order==sorted(set(order)),"pdf_queue_integrity")
    return value


def available(db,app,key,value,current):
    ref=value["reference"]
    row=bridge.receipt(db,app,key,ref["uidValidity"],ref["uid"],current)
    gate.require(hmac.compare_digest(row[0],value["message"])
                 and value["created"]<=current<value["expires"]<=
                 min(row[1],row[2],row[7])+lifecycle.RETENTION_SECONDS,
                 "receipt_unavailable")
    return row


def enqueue(db,app,key,source,*,uid,now,attest_fixture,document_reader):
    base={"status":"held","reason":None,"newBatches":0,"newClaims":0,"duplicateBatches":0,
          "refreshedBatches":0,"simulationOnly":True,"publicationAllowed":False,
          "senderAuthenticated":False,"publicUseVerified":False,"productionWrites":0}
    try:
        gate.require(type(source) is fixture.FixtureSource and type(uid) is int
                     and 0<uid<=collector.MAX_UID and callable(attest_fixture)
                     and callable(document_reader) and document_reader is not pipeline.documents.isolated_text,
                     "invalid_context")
        current=refs.clock(now)
        fixture.preflight(db,app,key,now)
        saved=bridge.receipt(db,app,key,source.uidvalidity,uid,current)
        raw=source.read(uid)
        gate.require(type(raw) is bytes and hmac.compare_digest(saved[0],
                     collector.fingerprint(key,app,b"message",raw)),"receipt_unavailable")
        attestation,verifier=attest_fixture(raw,app,key,now)
        decision=gate.provenance.evaluate(raw,app,key,db,now=now,attestation=attestation,
                                         verify_attestation=verifier)
        gate.require(decision["simulatedPolicyPassed"] is True,"provenance_held")
        oid=decision["organizationId"]
        captured=[]
        def read(mime,data):
            gate.require(not captured,"pdf_binding_held")
            result=document_reader(mime,data)
            gate.require(type(result) is str,"pdf_binding_held")
            captured.append(mac(key,app,b"fixture-pdf-extraction",[PROFILE,result]))
            return result
        rows,attachment=bridge.parse(raw,app,key,read)
        gate.require(len(captured)==1,"pdf_binding_held")
        claims=[]
        for row in rows:
            gate.require(row["app"]==app and row["kind"] in refs.ROUTES[app],"wrong_application")
            claims.append({"route":refs.ROUTES[app][row["kind"]],
                           "claim":mac(key,app,b"referral-claim",row)})
        claims.sort(key=lambda c:(c["route"],c["claim"]))
        gate.require(len({(c["route"],c["claim"]) for c in claims})==len(claims),"claim_binding_held")
        owner=mac(key,app,b"referral-organization",oid)
        value={"schema":SCHEMA,"profile":PROFILE,"app":app,"message":saved[0],
               "attachment":attachment,"extraction":captured[0],"owner":owner,
               "reference":{"uidValidity":source.uidvalidity,"uid":uid},"claims":claims,
               "created":current,"expires":min(saved[1],saved[2],saved[7])+lifecycle.RETENTION_SECONDS}
        ident=identifier(key,app,saved[0])
        gate.require(source.read(uid)==raw,"receipt_unavailable")
        db.execute("BEGIN IMMEDIATE")
        marker(db)
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        gate.require(available(db,app,key,value,current)==saved,"receipt_unavailable")
        old=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches WHERE id=?",(ident,)).fetchone()
        refresh=False
        if old is not None:
            prior=decode(old,app,key)
            # Never silently replace the extraction for the same message,
            # even if the altered output would produce the same event rows.
            gate.require(all(prior[k]==value[k] for k in
                             ("owner","profile","attachment","extraction","claims")),
                         "pdf_extraction_conflict")
            try:
                available(db,app,key,prior,current)
            except gate.Held:
                refresh=True
            if not refresh:
                db.commit()
                return {**base,"status":"simulated","duplicateBatches":1}
        else:
            gate.require(db.execute("SELECT count(*) FROM fixture_pdf_batches").fetchone()[0]<MAX_BATCHES,
                         "pdf_queue_limit")
        payload=organizers.canonical(value)
        seal=tag(key,app,payload)
        decode((ident,payload,seal,value["expires"]),app,key)
        db.execute("INSERT INTO fixture_pdf_batches VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE "
                   "SET payload=excluded.payload,tag=excluded.tag,expires=excluded.expires",
                   (ident,payload,seal,value["expires"]))
        db.commit()
        return {**base,"status":"simulated","newBatches":int(not refresh),
                "newClaims":len(claims) if not refresh else 0,"refreshedBatches":int(refresh)}
    except gate.Held as exc:
        db.rollback()
        reasons={"invalid_context","receipt_unavailable","review_required","provenance_held",
                 "pdf_only_required","pdf_binding_held","message_held","wrong_application",
                 "claim_binding_held","pdf_extraction_conflict","pdf_queue_integrity","pdf_queue_limit"}
        return {**base,"reason":str(exc) if str(exc) in reasons else "pdf_queue_held"}
    except Exception:
        db.rollback()
        return {**base,"reason":"pdf_queue_held"}


def audit_snapshot(db,app,key,*,current,state):
    gate.require(db.in_transaction,"pdf_queue_integrity")
    marker(db)
    organizers.binding(db,app,key)
    owners={mac(key,app,b"referral-organization",oid)
            for oid,row in state.items() if not row["revoked"] and row["identityLevel"]==1}
    routes={r:0 for r in sorted(refs.ROUTES[app].values())}
    counts={"pendingBatches":0,"expiredBatches":0,"unavailableBatches":0,
            "revokedOrUnknownBatches":0}
    for n,record in enumerate(db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches"),1):
        gate.require(n<=MAX_BATCHES,"pdf_queue_limit")
        row=decode(record,app,key)
        if row["expires"]<=current:
            counts["expiredBatches"]+=1
        elif row["owner"] not in owners:
            counts["revokedOrUnknownBatches"]+=1
        else:
            try:
                available(db,app,key,row,current)
            except gate.Held:
                counts["unavailableBatches"]+=1
                continue
            counts["pendingBatches"]+=1
            for claim in row["claims"]:
                routes[claim["route"]]+=1
    return {"status":"simulated",**counts,"pendingClaimsByMotor":routes,
            "pendingClaims":sum(routes.values()),"publicationAllowed":False,
            "simulationOnly":True,"motorOutcomesMeasured":False}


def audit(db,app,key,*,now):
    try:
        current=refs.clock(now)
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        report=audit_snapshot(db,app,key,current=current,state=state)
        db.commit()
        return report
    except Exception:
        db.rollback()
        return {"status":"held","pendingClaims":None,"publicationAllowed":False,"simulationOnly":True}


def purge(db,app,key,*,now):
    base={"status":"held","expiredBatchesRemoved":0,"mailDeleted":0,"publicationAllowed":False}
    try:
        current=refs.clock(now)
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        marker(db)
        organizers.binding(db,app,key)
        records=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches WHERE expires<=? "
                           "ORDER BY expires,id LIMIT ?",(current,lifecycle.MAX_PURGE)).fetchall()
        for record in records:
            decode(record,app,key)
            db.execute("DELETE FROM fixture_pdf_batches WHERE id=?",(record[0],))
        db.commit()
        return {**base,"status":"simulated","expiredBatchesRemoved":len(records)}
    except Exception:
        db.rollback()
        return base
