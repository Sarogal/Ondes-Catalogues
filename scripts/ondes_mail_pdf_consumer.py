"""Read-only, route-specific consumption of durable fixture PDF batches.

Exact extraction and every claim must match before any diagnostic.
No acknowledgement, admission, native parser, production source or writes.
"""
import datetime as dt
import hmac

from scripts import ondes_mail_pdf_queue as queue
from scripts import ondes_mail_pdf_bridge as bridge
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_referral_consumer as consumer

MAX_BATCHES=5


def select(db,app,key,*,route,current,offset):
    """Bounded batch pagination, not a durable cursor or coverage guarantee."""
    try:
        db.execute("BEGIN")
        queue.marker(db)
        state,_,_=organizers.load(db,app,key)
        owners={queue.mac(key,app,b"referral-organization",oid)
                for oid,row in state.items() if not row["revoked"] and row["identityLevel"]==1}
        count=db.execute("SELECT count(*) FROM fixture_pdf_batches").fetchone()[0]
        gate.require(count<=queue.MAX_BATCHES,"pdf_queue_limit")
        fetched=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches "
                           "ORDER BY id LIMIT ? OFFSET ?",(MAX_BATCHES,offset)).fetchall()
        selected=[]
        skipped={"otherRoute":0,"expired":0,"revokedOrUnknown":0,"unavailable":0}
        for record in fetched:
            row=queue.decode(record,app,key)
            if not any(c["route"]==route for c in row["claims"]):
                skipped["otherRoute"]+=1
            elif row["expires"]<=current:
                skipped["expired"]+=1
            elif row["owner"] not in owners:
                skipped["revokedOrUnknown"]+=1
            else:
                try:
                    receipt=queue.available(db,app,key,row,current)
                except gate.Held:
                    skipped["unavailable"]+=1
                    continue
                selected.append((record,row,receipt))
        db.commit()
        return selected,skipped,len(fetched),count
    except Exception:
        db.rollback()
        raise gate.Held("pdf_snapshot_held") from None


def exact(db,app,key,source,item,*,route,now,attest_fixture,document_reader):
    record,row,saved=item
    uid=row["reference"]["uid"]
    raw=source.read(uid)
    gate.require(type(raw) is bytes and hmac.compare_digest(row["message"],
                 collector.fingerprint(key,app,b"message",raw)),"claim_binding_held")
    attestation,verifier=attest_fixture(raw,app,key,now)
    decision=gate.provenance.evaluate(raw,app,key,db,now=now,attestation=attestation,
                                     verify_attestation=verifier)
    gate.require(decision["simulatedPolicyPassed"] is True,"provenance_held")
    oid=decision["organizationId"]
    gate.require(hmac.compare_digest(row["owner"],queue.mac(key,app,b"referral-organization",oid)),
                 "claim_binding_held")
    captured=[]
    def read(mime,data):
        gate.require(not captured,"pdf_binding_held")
        result=document_reader(mime,data)
        gate.require(type(result) is str,"pdf_binding_held")
        captured.append(queue.mac(key,app,b"fixture-pdf-extraction",[queue.PROFILE,result]))
        return result
    candidates,attachment=bridge.parse(raw,app,key,read)
    gate.require(len(captured)==1 and hmac.compare_digest(captured[0],row["extraction"])
                 and hmac.compare_digest(attachment,row["attachment"]),"pdf_extraction_conflict")
    actual={}
    for candidate in candidates:
        gate.require(candidate["app"]==app and candidate["kind"] in refs.ROUTES[app],"wrong_application")
        claim=(refs.ROUTES[app][candidate["kind"]],queue.mac(key,app,b"referral-claim",candidate))
        gate.require(claim not in actual,"claim_binding_held")
        actual[claim]=candidate
    expected=[(c["route"],c["claim"]) for c in row["claims"]]
    gate.require(sorted(actual)==expected,"claim_binding_held")
    return [actual[c] for c in expected if c[0]==route],oid,raw


def recheck(db,app,key,source,item,*,oid,raw,current):
    record,row,saved=item
    gate.require(source.uidvalidity==row["reference"]["uidValidity"] and
                 source.read(row["reference"]["uid"])==raw,"reference_changed")
    try:
        db.execute("BEGIN")
        queue.marker(db)
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        actual=db.execute("SELECT id,payload,tag,expires FROM fixture_pdf_batches WHERE id=?",
                          (record[0],)).fetchone()
        gate.require(actual==record and queue.available(db,app,key,row,current)==saved,
                     "reference_changed")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("reference_changed") from None


def preview(db,app,key,source,*,route,now,today,snapshots,attest_fixture,document_reader,offset=0):
    """Diagnose only one route; discard all its batch metrics on any failure."""
    base={"status":"held","route":route if route in refs.ROUTES.get(app,{}).values() else None,
          "examinedBatches":0,"diagnosedBatches":0,"diagnosedClaims":0,"heldBatches":0,
          "heldClaims":0,"nextOffset":None,"skipped":None,"diagnostics":None,
          "simulationOnly":True,"publicationAllowed":False,"senderAuthenticated":False,
          "publicUseVerified":False,"productionWrites":0,"motorOutcomesMeasured":False,
          "snapshotCoverageGuaranteed":False}
    try:
        gate.require(type(source) is fixture.FixtureSource and type(today) is dt.date
                     and route in refs.ROUTES[app].values() and type(snapshots) is dict
                     and callable(attest_fixture) and callable(document_reader)
                     and document_reader is not pipeline.documents.isolated_text
                     and type(offset) is int and 0<=offset<=queue.MAX_BATCHES,"invalid_context")
        current=refs.clock(now)
        fixture.preflight(db,app,key,now)
        gate.require(source.uidvalidity==lifecycle.bound(db,app,key,current),"receipt_unavailable")
        ctx=consumer.context(app,snapshots,today)
        selected,skipped,examined,count=select(db,app,key,route=route,current=current,offset=offset)
        empty=consumer.go.empty_report if app==consumer.go.APP else consumer.po.empty_report
        totals=empty()
        batches=diagnosed=held=held_claims=0
        for item in selected:
            expected=sum(c["route"]==route for c in item[1]["claims"])
            try:
                candidates,oid,raw=exact(db,app,key,source,item,route=route,now=now,
                                         attest_fixture=attest_fixture,document_reader=document_reader)
                gate.require(len(candidates)==expected and expected>0,"claim_binding_held")
                part=empty()
                for candidate in candidates:
                    consumer.merge_counts(part,consumer.diagnostic(app,candidate,ctx,today))
                recheck(db,app,key,source,item,oid=oid,raw=raw,current=current)
                consumer.merge_counts(totals,part)
                batches+=1
                diagnosed+=expected
            except (gate.Held,KeyError):
                held+=1
                held_claims+=expected
        return {**base,"status":"simulated","examinedBatches":examined,
                "diagnosedBatches":batches,"diagnosedClaims":diagnosed,"heldBatches":held,
                "heldClaims":held_claims,"nextOffset":offset+examined if offset+examined<count else None,
                "skipped":skipped,"diagnostics":{k:v for k,v in totals.items()
                                                if type(v) is int or isinstance(v,dict)}}
    except Exception:
        db.rollback()
        return base
