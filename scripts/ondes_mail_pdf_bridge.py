"""Read-only rehearsal of PDF claims bound to a retained fixture receipt.

No native reader, durable referral, real source or Publisher. Only counts
leave this module. The injected reader is trusted fixture code, not a proof
of the PDF's visible layout or a production extraction attestation.
"""
import datetime as dt
import email.policy
from email.parser import BytesParser
import hmac
import json

from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_pdf_research as pdf
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_referrals as referrals


def receipt(db,app,key,epoch,uid,current):
    gate.require(epoch>0 and epoch==lifecycle.bound(db,app,key,current),
                 "receipt_unavailable")
    row=db.execute(
        "SELECT r.digest,t.created,a.created,o.hint,q.status,q.reason,q.attempts,q.created "
        "FROM receipts r JOIN receipt_retention t ON r.epoch=t.epoch AND r.uid=t.uid "
        "JOIN observations o ON r.digest=o.digest "
        "JOIN observation_retention a ON r.digest=a.digest "
        "JOIN mail_review_queue q ON r.digest=q.digest WHERE r.epoch=? AND r.uid=?",
        (epoch,uid)).fetchone()
    gate.require(row is not None,"receipt_unavailable")
    digest,received,observed,hint,status,reason,attempts,queued=row
    gate.require(type(digest) is str and referrals.HEX.fullmatch(digest)
                 and all(type(t) is int and t<=current<t+lifecycle.RETENTION_SECONDS
                         for t in (received,observed,queued)),"receipt_unavailable")
    value=json.loads(hint)
    gate.require(value.get("classification")=="attachment_review"
                 and value.get("publicationAllowed") is False
                 and status=="reviewed" and reason=="private_review_only"
                 and type(attempts) is int and 1<=attempts<=lifecycle.MAX_ATTEMPTS,
                 "review_required")
    return row


def parse(raw,app,key,reader):
    """Select exactly one PDF, then validate the entire message using one read."""
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    leaves=pipeline.parts(message)
    attachments=[p for p in leaves if pipeline.attached(p)]
    body=[p for p in leaves if not pipeline.attached(p)]
    gate.require(len(attachments)==1 and attachments[0].get_content_type()=="application/pdf"
                 and len(body)<=1 and all(p.get_content_type()=="text/plain" for p in body),
                 "pdf_only_required")
    attachment=pipeline.decode_attachment(attachments[0])
    captured=[]
    def bound_reader(mime,data):
        gate.require(mime=="application/pdf" and data==attachment and not captured,
                     "pdf_binding_held")
        result=reader(mime,data)
        gate.require(type(result) is str,"pdf_binding_held")
        captured.append(result)
        return result
    report=pipeline.analyze(raw,app,key,document_reader=bound_reader)
    gate.require(report["classification"]=="private_review" and len(captured)==1
                 and report["structuredCandidates"]==0 and
                 report["documentStructuredCandidates"]>0,"message_held")
    parsed=pdf.analyze(captured[0],app)
    rows=parsed["events"]
    gate.require(parsed["classification"]=="structured_research"
                 and 0<len(rows)<=referrals.MAX_BATCH
                 and len(rows)==report["documentStructuredCandidates"],"message_held")
    # This digest binds the selected attachment bytes in the rehearsal;
    # neither it nor the transient extraction is persisted.
    return rows,collector.fingerprint(key,app,b"fixture-pdf-attachment",attachment)


def preview(db,app,key,source,*,uid,now,today,snapshots,attest_fixture,document_reader):
    routes={r:0 for r in sorted(referrals.ROUTES.get(app,{}).values())}
    base={"status":"held","reason":None,"diagnosed":0,"diagnosedByMotor":routes,
          "exactStoredClaimHints":0,"diagnostics":None,"simulationOnly":True,
          "senderAuthenticated":False,"publicUseVerified":False,"publicationAllowed":False,
          "durableReferralsCreated":0,"productionWrites":0,"motorOutcomesMeasured":False}
    try:
        gate.require(type(source) is fixture.FixtureSource and type(uid) is int
                     and 0<uid<=collector.MAX_UID and type(today) is dt.date
                     and callable(attest_fixture) and callable(document_reader)
                     and document_reader is not pipeline.documents.isolated_text
                     and type(snapshots) is dict,"invalid_context")
        current=referrals.clock(now)
        fixture.preflight(db,app,key,now)
        saved=receipt(db,app,key,source.uidvalidity,uid,current)
        raw=source.read(uid)
        gate.require(type(raw) is bytes and hmac.compare_digest(saved[0],
                     collector.fingerprint(key,app,b"message",raw)),"receipt_unavailable")
        attestation,verifier=attest_fixture(raw,app,key,now)
        decision=gate.provenance.evaluate(raw,app,key,db,now=now,attestation=attestation,
                                         verify_attestation=verifier)
        gate.require(decision["simulatedPolicyPassed"] is True,"provenance_held")
        oid=decision["organizationId"]
        rows,attachment_pin=parse(raw,app,key,document_reader)
        ctx=consumer.context(app,snapshots,today)
        owner=referrals.mac(key,app,b"referral-organization",oid)
        total=None
        counts=dict(routes)
        claims={}
        for candidate in rows:
            gate.require(candidate["app"]==app and candidate["kind"] in referrals.ROUTES[app],
                         "wrong_application")
            route=referrals.ROUTES[app][candidate["kind"]]
            claim=referrals.mac(key,app,b"referral-claim",candidate)
            identifier=referrals.row_id(key,app,{"organization":owner,"route":route,"claim":claim})
            gate.require(identifier not in claims,"claim_binding_held")
            claims[identifier]=(route,claim,referrals.mac(key,app,b"fixture-pdf-claim",
                                  [saved[0],attachment_pin,owner,route,claim]))
            part=consumer.diagnostic(app,candidate,ctx,today)
            if total is None:
                total={k:(dict(v) if isinstance(v,dict) else v) for k,v in part.items()}
            else:
                consumer.merge_counts(total,part)
            counts[route]+=1
        # Reject changes or revocation before exposing any diagnostic.
        gate.require(source.read(uid)==raw,"receipt_unavailable")
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        gate.require(receipt(db,app,key,source.uidvalidity,uid,current)==saved,"receipt_unavailable")
        existing=0
        for identifier,(route,claim,pin) in claims.items():
            stored=db.execute("SELECT payload,tag,expires FROM mail_referrals WHERE id=?",
                              (identifier,)).fetchone()
            if stored is not None:
                row=referrals.validate(stored[0],app,key,stored[1])
                gate.require(referrals.row_id(key,app,row)==identifier and
                             row["expires"]==stored[2] and row["claim"]==claim
                             and row["organization"]==owner and row["route"]==route,
                             "referral_integrity")
                existing+=1
        db.commit()
        diagnostics={k:v for k,v in total.items() if type(v) is int or isinstance(v,dict)}
        return {**base,"status":"simulated","diagnosed":sum(counts.values()),
                "diagnosedByMotor":counts,"exactStoredClaimHints":existing,
                "diagnostics":diagnostics}
    except gate.Held as exc:
        db.rollback()
        reasons={"invalid_context","receipt_unavailable","review_required","provenance_held",
                 "pdf_only_required","pdf_binding_held","message_held","wrong_application",
                 "claim_binding_held","referral_integrity"}
        return {**base,"reason":str(exc) if str(exc) in reasons else "pdf_bridge_held"}
    except Exception:
        db.rollback()
        return {**base,"reason":"pdf_bridge_held"}
