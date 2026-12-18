"""Durable fixture-only feedback from existing editorial diagnostics.

A diagnostic is not an admission, attribution of discovery, or confirmation
of publication. No caller-supplied admission/outcome is accepted. Results
are derived from a re-read bound message and current fixture snapshots.
Local MAC tags detect row corruption, not database rollback or key compromise.
"""
import datetime as dt
import hmac
import json

from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle

SCHEMA="ondes.mail.diagnostic-feedback.fixture.v1"
MAX_ROWS=10000
OUTCOMES={"past","editorial_held","potential_existing","identity_review","research_needed"}
FIELDS={"schema","app","route","referral","referenceTag","snapshot","day","outcome","checked","expires"}


def initialize(db,app,key):
    """Explicit fixture setup only."""
    try:
        db.execute("BEGIN IMMEDIATE")
        organizers.binding(db,app,key)
        gate.require(db.execute("SELECT marker FROM fixture_cycle_marker").fetchall()==[(fixture.MARKER,)],
                     "fixture_setup_required")
        db.execute("CREATE TABLE IF NOT EXISTS fixture_feedback (id TEXT PRIMARY KEY, payload BLOB NOT NULL, tag TEXT NOT NULL, expires INTEGER NOT NULL)")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("feedback_setup_held") from None


def snapshot_fingerprint(app,key,snapshots,today):
    # The callable is not serializable and is not an authority. This pin
    # identifies only the data inputs and date, not the runtime's code.
    values={k:v for k,v in snapshots.items() if k!="genre_attested"}
    payload=organizers.canonical({"data":values,"day":today.isoformat()})
    gate.require(len(payload)<=32*1024*1024,"snapshot_held")
    return collector.fingerprint(key,app,b"fixture-feedback-snapshot",payload)


def classify(route,metrics):
    """One conservative disposition per individually evaluated claim."""
    if route=="concerts":
        if metrics["pastCandidates"]:
            return "past"
        if metrics["concertExactBillSlotHints"]:
            return "potential_existing"
        if (metrics["concertSlotReview"] or metrics["venueConflict"] or
                metrics["ambiguousVenue"] or metrics["artistStatuses"]["ambiguous"]):
            return "identity_review"
    elif route=="festivals":
        if metrics["pastCandidates"]:
            return "past"
        if (metrics["festivalEditionAmbiguous"] or metrics["festivalDateConflict"]
                or metrics["festivalLineupChangeReview"] or metrics["festivalPartialLineupHeld"]
                or any(metrics.get(k,0) for k in ("festivalIncompleteLocationHint",
                    "festivalLocationConflict","festivalMissingDateHint",
                    "festivalMissingEndDateHint","festivalIncompleteEditionReview",
                    "festivalUndatedFamilyReview"))
                or metrics.get("artistStatuses",{}).get("ambiguous",0)
                or metrics.get("festivalDailyNewDateReview",0) or metrics.get("festivalDailyConflict",0)
                or metrics.get("festivalDailyAdditionsReview",0) or metrics.get("festivalDailyPartialHint",0)):
            return "identity_review"
        if metrics["festivalExistingEditionHint"]:
            return "potential_existing"
    elif route=="sorties":
        if metrics["pastOutings"]:
            return "past"
        if metrics["adultAgeHeld"] or metrics["editorialHeld"]:
            return "editorial_held"
        if metrics["outingSameSessionHints"]:
            return "potential_existing"
        if metrics["outingIdentityReview"]:
            return "identity_review"
    elif route=="lieux":
        if metrics["adultAgeHeld"]:
            return "editorial_held"
        if metrics["permanentPlaceAddressConflict"] or metrics["permanentPlaceAmbiguous"]:
            return "identity_review"
        if metrics["permanentPlaceExistingHints"]:
            return "potential_existing"
    else:
        raise gate.Held("wrong_application")
    return "research_needed"


def decode(dbrow,app,key,identifier):
    payload,tag,expires=dbrow
    gate.require(type(payload) is bytes and len(payload)<=2048
                 and type(tag) is str and hmac.compare_digest(tag,
                     collector.fingerprint(key,app,b"fixture-feedback-row",payload)),
                 "feedback_integrity")
    value=json.loads(payload)
    gate.require(type(value) is dict and set(value)==FIELDS
                 and organizers.canonical(value)==payload
                 and value["schema"]==SCHEMA and value["app"]==app
                 and value["route"] in referrals.ROUTES[app].values()
                 and value["outcome"] in OUTCOMES and value["referral"]==identifier
                 and type(identifier) is str and referrals.HEX.fullmatch(identifier)
                 and all(type(value[k]) is str and referrals.HEX.fullmatch(value[k])
                         for k in ("referenceTag","snapshot"))
                 and type(value["checked"]) is int and type(expires) is int
                 and 0<=value["checked"]<expires==value["expires"]<=collector.MAX_TIMESTAMP
                 and dt.date.fromisoformat(value["day"]).isoformat()==value["day"],
                 "feedback_integrity")
    return value


def store(db,app,key,item,*,oid,pin,day,outcome,current):
    """Recheck bound reference and identity inside the same write transaction."""
    identifier,payload,tag,expires,row=item
    try:
        db.execute("BEGIN IMMEDIATE")
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        actual=db.execute("SELECT payload,tag,expires FROM mail_referrals WHERE id=?",
                          (identifier,)).fetchone()
        gate.require(actual==(payload,tag,expires),"reference_changed")
        ref,until=referrals.reference(db,app,key,row["message"],current,
                                      expected=row["reference"])
        gate.require(ref==row["reference"] and current<expires<=until,"reference_changed")
        old=db.execute("SELECT payload,tag,expires FROM fixture_feedback WHERE id=?",
                       (identifier,)).fetchone()
        if old is not None:
            prior=decode(old,app,key,identifier)
            gate.require(prior["route"]==row["route"] and prior["checked"]<=current,
                         "feedback_integrity")
            if (prior["referenceTag"]==tag and prior["snapshot"]==pin
                    and prior["day"]==day and prior["outcome"]==outcome):
                db.commit()
                return "unchanged"
        else:
            gate.require(db.execute("SELECT count(*) FROM fixture_feedback").fetchone()[0]<MAX_ROWS,
                         "feedback_limit")
        value={"schema":SCHEMA,"app":app,"route":row["route"],"referral":identifier,"referenceTag":tag,
               "snapshot":pin,"day":day,"outcome":outcome,"checked":current,"expires":expires}
        encoded=organizers.canonical(value)
        mac=collector.fingerprint(key,app,b"fixture-feedback-row",encoded)
        db.execute("INSERT INTO fixture_feedback VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE "
                   "SET payload=excluded.payload,tag=excluded.tag,expires=excluded.expires",
                   (identifier,encoded,mac,expires))
        db.commit()
        return "recorded" if old is None else "revised"
    except Exception:
        db.rollback()
        raise gate.Held("feedback_write_held") from None


def evaluate(db,app,key,source,*,now,today,snapshots,attest_fixture,offset=0):
    """Bounded fixture feedback, not production motor acknowledgement."""
    base={"status":"held","examined":0,"recorded":0,"revised":0,"unchanged":0,
          "held":0,"nextOffset":None,"publicationAllowed":False,
          "motorOutcomesMeasured":False,"simulationOnly":True,"productionWrites":0}
    result=dict(base)
    try:
        gate.require(type(source) is fixture.FixtureSource and type(today) is dt.date
                     and callable(attest_fixture) and isinstance(snapshots,dict)
                     and type(offset) is int and 0<=offset<=referrals.MAX_PENDING,
                     "invalid_context")
        current=referrals.clock(now)
        fixture.preflight(db,app,key,now)
        gate.require(source.uidvalidity==lifecycle.bound(db,app,key,current),"receipt_unavailable")
        gate.require(db.execute("SELECT count(*) FROM fixture_feedback").fetchone()[0]<=MAX_ROWS,
                     "feedback_limit")
        pin=snapshot_fingerprint(app,key,snapshots,today)
        ctx=consumer.context(app,snapshots,today)
        selected,skipped,examined,count=consumer.select(db,app,key,current=current,offset=offset)
        result["examined"]=examined
        for item in selected:
            row=item[-1]
            try:
                raw=source.read(row["reference"]["uid"])
                gate.require(type(raw) is bytes and hmac.compare_digest(row["message"],
                    collector.fingerprint(key,app,b"message",raw)),"claim_binding_held")
                candidate,oid=consumer.exact_candidate(row,raw,app,key,db,now=now,
                                                         attest_fixture=attest_fixture)
                metrics=consumer.diagnostic(app,candidate,ctx,today)
                outcome=classify(row["route"],metrics)
                result[store(db,app,key,item,oid=oid,pin=pin,day=today.isoformat(),
                             outcome=outcome,current=current)]+=1
            except (gate.Held,KeyError):
                result["held"]+=1
        return {**result,"status":"simulated","nextOffset":offset+examined
                if offset+examined<count else None,"skipped":skipped}
    except Exception:
        db.rollback()
        return {**result,"status":"partial" if result["recorded"] or result["revised"] else "held"}


def audit_snapshot(db,app,key,*,current,state):
    """Count current retained diagnostics only, never actual motor outcomes."""
    gate.require(db.in_transaction,"feedback_integrity")
    organizers.binding(db,app,key)
    owners={referrals.mac(key,app,b"referral-organization",oid)
            for oid,row in state.items() if not row["revoked"] and row["identityLevel"]==1}
    counts={route:{outcome:0 for outcome in sorted(OUTCOMES)}
            for route in sorted(referrals.ROUTES[app].values())}
    stale=0
    for n,(identifier,payload,tag,expires) in enumerate(db.execute(
            "SELECT id,payload,tag,expires FROM fixture_feedback"),1):
        gate.require(n<=MAX_ROWS,"feedback_limit")
        value=decode((payload,tag,expires),app,key,identifier)
        current_row=db.execute("SELECT payload,tag,expires FROM mail_referrals WHERE id=?",
                               (identifier,)).fetchone()
        if (expires<=current or value["checked"]>current or current_row is None
                or current_row[1]!=value["referenceTag"]):
            stale+=1
            continue
        row=referrals.validate(current_row[0],app,key,current_row[1])
        gate.require(referrals.row_id(key,app,row)==identifier and row["route"]==value["route"]
                     and row["expires"]==expires==current_row[2],"feedback_integrity")
        if row["organization"] not in owners:
            stale+=1
            continue
        try:
            ref,until=referrals.reference(db,app,key,row["message"],current,
                                           expected=row["reference"])
            gate.require(ref==row["reference"] and expires<=until,"reference_changed")
        except gate.Held:
            stale+=1
            continue
        counts[row["route"]][value["outcome"]]+=1
    return {"status":"simulated","byMotor":counts,"staleOrUnavailable":stale,
            "snapshotFreshnessGuaranteed":False,"motorOutcomesMeasured":False}


def audit(db,app,key,*,now):
    try:
        current=referrals.clock(now)
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        result=audit_snapshot(db,app,key,current=current,state=state)
        db.commit()
        return result
    except Exception:
        db.rollback()
        return {"status":"held","byMotor":None,"motorOutcomesMeasured":False}


def purge(db,app,key,*,now):
    base={"status":"held","expiredDiagnosticsRemoved":0,"publicationAllowed":False,
          "simulationOnly":True}
    try:
        current=referrals.clock(now)
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        organizers.binding(db,app,key)
        expired=db.execute("SELECT id,payload,tag,expires FROM fixture_feedback WHERE expires<=? "
                           "ORDER BY expires,id LIMIT ?",(current,lifecycle.MAX_PURGE)).fetchall()
        for identifier,payload,tag,expires in expired:
            decode((payload,tag,expires),app,key,identifier)
            db.execute("DELETE FROM fixture_feedback WHERE id=?",(identifier,))
        db.commit()
        return {**base,"status":"simulated","expiredDiagnosticsRemoved":len(expired)}
    except Exception:
        db.rollback()
        return base
