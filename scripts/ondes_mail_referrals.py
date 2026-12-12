"""Private, synthetic-only referral contract. No production handoff.

A durable reference is not an event approval. No raw fields, addresses,
event names, URLs, dates of performances or attachments are persisted.
The queue is local to the account-bound private state. No network or
Publisher access. A future adapter must independently re-read and qualify.
"""
import hmac
import json
import re

from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_provenance as provenance

SCHEMA="ondes.mail.private-referral.simulation.v1"
ROUTES={"grossesondes":{"concert":"concerts","festival":"festivals"},
        "ptitesondes":{"outing":"sorties","permanent_place":"lieux"}}
MAX_PENDING=10000
MAX_BATCH=40
HEX=re.compile(r"[0-9a-f]{64}")
FIELDS={"schema","app","route","reference","message","organization","claim","created","expires"}


def mac(key,app,purpose,value):
    return collector.fingerprint(key,app,purpose,organizers.canonical(value))


def initialize(db,app,key):
    try:
        db.execute("BEGIN IMMEDIATE")
        organizers.binding(db,app,key)
        organizers.load(db,app,key)
        db.execute("CREATE TABLE IF NOT EXISTS mail_referrals (id TEXT PRIMARY KEY, payload BLOB NOT NULL, tag TEXT NOT NULL, expires INTEGER NOT NULL)")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("referral_setup_held") from None


def clock(now):
    value=int(provenance.now_utc(now).timestamp())
    gate.require(0<=value<=collector.MAX_TIMESTAMP-lifecycle.RETENTION_SECONDS,
                 "invalid_clock")
    return value


def reference(db,app,key,digest,now,expected=None):
    """Derive a currently usable receipt, never accept UID supplied by mail."""
    epoch=lifecycle.bound(db,app,key,now)
    row=db.execute("SELECT hint FROM observations WHERE digest=?",(digest,)).fetchone()
    age=db.execute("SELECT created FROM observation_retention WHERE digest=?",(digest,)).fetchone()
    gate.require(row is not None and age is not None and
                 age[0]<=now<age[0]+lifecycle.RETENTION_SECONDS,"receipt_unavailable")
    hint=json.loads(row[0])
    # Explicit named blocks can be outside keyword-only discovery, but
    # never override ignored, restricted, or attachment-review observations.
    gate.require(hint.get("classification") in {"discovery_hint","unclassified"}
                 and hint.get("publicationAllowed") is False,"receipt_held")
    query=("SELECT r.uid,t.created FROM receipts r JOIN receipt_retention t "
           "ON r.epoch=t.epoch AND r.uid=t.uid WHERE r.epoch=? AND r.digest=? ")
    args=(epoch,digest)
    if expected is not None:
        gate.require(expected["uidValidity"]==epoch,"receipt_unavailable")
        query+="AND r.uid=? "
        args+=(expected["uid"],)
    receipt=db.execute(query+"ORDER BY r.uid DESC LIMIT 1",args).fetchone()
    gate.require(epoch>0 and receipt is not None and receipt[1]<=now<
                 receipt[1]+lifecycle.RETENTION_SECONDS,"receipt_unavailable")
    return {"uidValidity":epoch,"uid":receipt[0]},min(age[0],receipt[1])+lifecycle.RETENTION_SECONDS


def validate(payload,app,key,tag):
    gate.require(isinstance(payload,bytes) and len(payload)<=2048
                 and isinstance(tag,str) and bool(HEX.fullmatch(tag))
                 and hmac.compare_digest(tag,collector.fingerprint(key,app,b"referral-row",payload)),
                 "referral_integrity")
    value=json.loads(payload)
    gate.require(isinstance(value,dict) and set(value)==FIELDS and
                 organizers.canonical(value)==payload and value["schema"]==SCHEMA
                 and value["app"]==app and value["route"] in ROUTES[app].values(),
                 "referral_integrity")
    for field in ("message","organization","claim"):
        gate.require(isinstance(value[field],str) and bool(HEX.fullmatch(value[field])),
                     "referral_integrity")
    ref=value["reference"]
    gate.require(isinstance(ref,dict) and set(ref)=={"uidValidity","uid"}
                 and all(type(v) is int and 0<v<=collector.MAX_UID for v in ref.values())
                 and type(value["created"]) is int and type(value["expires"]) is int
                 and 0<=value["created"]<value["expires"]<=collector.MAX_TIMESTAMP,
                 "referral_integrity")
    return value


def row_id(key,app,value):
    # Scoped to organization + route + exact substantive claim. It is not
    # a cross-source event ID and cannot authorize merging two events.
    return mac(key,app,b"referral-id",
               [value["organization"],value["route"],value["claim"]])


def enqueue(raw,db,app,key,*,now,attestation,verify_attestation):
    base={"status":"held","reason":None,"enqueued":0,"duplicates":0,"refreshed":0,
          "routes":{r:0 for r in sorted(ROUTES.get(app,{}).values())},
          "publicationAllowed":False,"senderAuthenticated":False,
          "publicUseVerified":False,"simulationOnly":True,"productionWrites":0}
    try:
        current=clock(now)
        candidates,oid=gate.parse_bound(raw,app,key,db,now=now,attestation=attestation,
                                       verify_attestation=verify_attestation)
        gate.require(0<len(candidates)<=MAX_BATCH,"referral_limit")
        digest=collector.fingerprint(key,app,b"message",raw)
        owner=mac(key,app,b"referral-organization",oid)
        db.execute("BEGIN IMMEDIATE")
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        ref,expires=reference(db,app,key,digest,current)
        pending=[]
        duplicates=0
        refreshed=0
        replacements=[]
        counts=dict(base["routes"])
        for row in candidates:
            gate.require(row["app"]==app and row["kind"] in ROUTES[app],"wrong_application")
            route=ROUTES[app][row["kind"]]
            claim=mac(key,app,b"referral-claim",row)
            value={"schema":SCHEMA,"app":app,"route":route,"reference":ref,
                   "message":digest,"organization":owner,"claim":claim,
                   "created":current,"expires":expires}
            identifier=row_id(key,app,value)
            old=db.execute("SELECT payload,tag,expires FROM mail_referrals WHERE id=?",
                           (identifier,)).fetchone()
            if old:
                previous=validate(old[0],app,key,old[1])
                gate.require(row_id(key,app,previous)==identifier and previous["expires"]==old[2],
                             "referral_integrity")
                duplicates+=1
                try:
                    _,old_until=reference(db,app,key,previous["message"],current,
                                          expected=previous["reference"])
                    gate.require(previous["expires"]>current and previous["expires"]<=old_until,
                                 "receipt_unavailable")
                except gate.Held:
                    # Renew only after freshly bound simulated provenance and
                    # the exact same scoped claim. Never create a second lead.
                    payload=organizers.canonical(value)
                    tag=collector.fingerprint(key,app,b"referral-row",payload)
                    replacements.append((payload,tag,expires,identifier))
                    refreshed+=1
                continue
            payload=organizers.canonical(value)
            tag=collector.fingerprint(key,app,b"referral-row",payload)
            pending.append((identifier,payload,tag,expires))
            counts[route]+=1
        gate.require(db.execute("SELECT count(*) FROM mail_referrals").fetchone()[0]+len(pending)<=MAX_PENDING,
                     "referral_limit")
        db.executemany("INSERT INTO mail_referrals VALUES (?,?,?,?)",pending)
        db.executemany("UPDATE mail_referrals SET payload=?,tag=?,expires=? WHERE id=?",replacements)
        db.commit()
        return {**base,"status":"simulated","enqueued":len(pending),
                "duplicates":duplicates,"refreshed":refreshed,"routes":counts}
    except gate.Held as exc:
        db.rollback()
        reasons={"invalid_clock","provenance_held","plain_block_required","message_held",
                 "referral_limit","receipt_unavailable","receipt_held","wrong_application",
                 "referral_integrity"}
        return {**base,"reason":str(exc) if str(exc) in reasons else "referral_held"}
    except Exception:
        db.rollback()
        return {**base,"reason":"referral_held"}


def audit_base(app):
    return {"status":"held","pending":0,"expired":0,"unavailable":0,"revokedOrUnknown":0,
            "routes":{r:0 for r in sorted(ROUTES.get(app,{}).values())},
            "publicationAllowed":False,"simulationOnly":True}


def audit_snapshot(db,app,key,*,current,state):
    """Reuse the referral checks inside an already bound read transaction.

    The caller must load the registry from this same transaction. No
    transaction management or writes here; an invalid row aborts the report.
    """
    gate.require(db.in_transaction,"referral_integrity")
    organizers.binding(db,app,key)
    base=audit_base(app)
    owners={mac(key,app,b"referral-organization",oid)
            for oid,row in state.items() if not row["revoked"] and row["identityLevel"]==1}
    counts=dict(base["routes"])
    expired=unavailable=revoked=pending=0
    for n,(identifier,payload,tag,expires) in enumerate(db.execute(
            "SELECT id,payload,tag,expires FROM mail_referrals"),1):
        gate.require(n<=MAX_PENDING,"referral_limit")
        row=validate(payload,app,key,tag)
        gate.require(row_id(key,app,row)==identifier and expires==row["expires"],"referral_integrity")
        if expires<=current:
            expired+=1
            continue
        if row["organization"] not in owners:
            revoked+=1
            continue
        try:
            ref,available_until=reference(db,app,key,row["message"],current,expected=row["reference"])
            gate.require(ref==row["reference"] and expires<=available_until,"receipt_unavailable")
        except gate.Held:
            unavailable+=1
            continue
        pending+=1
        counts[row["route"]]+=1
    return {**base,"status":"simulated","pending":pending,"expired":expired,
            "unavailable":unavailable,"revokedOrUnknown":revoked,"routes":counts}


def audit(db,app,key,*,now):
    """Count eligible references, never hand fields or messages to a motor."""
    try:
        current=clock(now)
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        result=audit_snapshot(db,app,key,current=current,state=state)
        db.commit()
        return result
    except Exception:
        db.rollback()
        return audit_base(app)


def purge(db,app,key,*,now):
    """Remove expired local reference rows only; never mail or evidence.

    No permanent new claim tombstones: subsequent rediscovery can occur
    and must be checked against the existing motors. Original message
    fingerprint tombstones are maintained by the collector lifecycle.
    """
    base={"status":"held","expiredReferencesRemoved":0,"mailDeleted":0,
          "publicationAllowed":False,"simulationOnly":True}
    try:
        current=clock(now)
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        organizers.binding(db,app,key)
        expired=db.execute("SELECT id,payload,tag,expires FROM mail_referrals WHERE expires<=? "
                           "ORDER BY expires,id LIMIT ?",(current,lifecycle.MAX_PURGE)).fetchall()
        for identifier,payload,tag,expires in expired:
            row=validate(payload,app,key,tag)
            gate.require(row_id(key,app,row)==identifier and expires==row["expires"],
                         "referral_integrity")
            db.execute("DELETE FROM mail_referrals WHERE id=?",(identifier,))
        db.commit()
        return {**base,"status":"simulated","expiredReferencesRemoved":len(expired)}
    except Exception:
        db.rollback()
        return base
