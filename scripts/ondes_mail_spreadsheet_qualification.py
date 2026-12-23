"""Read-only spreadsheet proof/catalogue collision rehearsal.

Synthetic FixtureSource and caller-supplied fixture snapshots only.
No claim input from the caller, no network, no catalogue writes. Replays
the existing local proof contract; does NOT claim native worker isolation,
a trusted receipt, authenticated sender or independent web confirmation.
"""
import datetime as dt

from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_go_bridge as go
from scripts import ondes_mail_po_bridge as po

MAX_CLAIMS=40  # Preserve the existing correction-research budget.
MAX_DISCOVERY_CLAIMS=80


def stored(db,app,key,value,current):
    row=db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs WHERE id=?",
                   (proof.identifier(key,app,value),)).fetchone()
    gate.require(row is not None,"spreadsheet_proof_missing")
    old=proof.decode(row,app,key)
    gate.require(old["created"]<=current<old["expires"],"spreadsheet_proof_expired")
    gate.require(old=={**value,"created":old["created"],"expires":old["expires"]},
                 "spreadsheet_proof_conflict")
    return row


def classify_change(app,metrics):
    # A match is at most an identity lead. No report may authorize an update.
    if app==go.APP:
        return bool(metrics["concertExactBillSlotHints"] or
                    (metrics["festivalExistingEditionHint"] and
                     not metrics["festivalDateConflict"]))
    return bool(metrics["outingSameSessionHints"])


def preview(db,app,key,source,*,uid,mode,now,today,snapshots,worker_bound=False):
    base={"status":"held","reason":None,"diagnosed":0,"changesReviewed":0,
          "changeIdentityHints":0,"changeIdentityUnresolved":0,
          "diagnostics":None,"diagnosedByMotor":{r:0 for r in sorted(refs.ROUTES.get(app,{}).values())},
          "independentEventVerificationRequired":True,"catalogueWrites":0,
          "publisherCalls":0,"duplicateDecisionAllowed":False,
          "snapshotCoverageGuaranteed":False,"workerConcordanceVerified":False,**proof.FLAGS}
    try:
        gate.require(type(today) is dt.date and type(snapshots) is dict and mode in proof.READERS,
                     "invalid_context")
        proof.context(db,app,key,source,uid)
        current=refs.clock(now)
        raw=source.read(uid)
        reference={"uidValidity":source.uidvalidity,"uid":uid}
        value,research=proof._build_with_research(raw,app,key,mode,reference,current,worker_bound=worker_bound)
        claims=research["events" if mode=="discovery" else "changes"]
        limit=MAX_DISCOVERY_CLAIMS if mode=="discovery" else MAX_CLAIMS
        gate.require(0<len(claims)<=limit,"spreadsheet_qualification_limit")
        db.execute("BEGIN")
        before=stored(db,app,key,value,current)
        db.commit()
        ctx=consumer.context(app,snapshots,today)
        totals=go.empty_report() if app==go.APP else po.empty_report()
        routes=dict(base["diagnosedByMotor"])
        hints=0
        for claim in claims:
            event=claim if mode=="discovery" else claim["oldEvent"]
            gate.require(event["app"]==app and event["kind"] in refs.ROUTES[app] and
                         event["publicationAllowed"] is False,"wrong_application")
            part=consumer.diagnostic(app,event,ctx,today)
            consumer.merge_counts(totals,part)
            routes[refs.ROUTES[app][event["kind"]]]+=1
            if mode=="changes":
                gate.require(claim["mutationAllowed"] is False and
                             claim["requiresIndependentVerification"] is True,
                             "spreadsheet_change_held")
                hints+=int(classify_change(app,part))
        # Recheck source, account binding and sealed row after diagnostics.
        # No writes or acknowledgement even if every collision is exact.
        db.execute("BEGIN")
        proof.context(db,app,key,source,uid)
        gate.require(source.uidvalidity==reference["uidValidity"] and source.read(uid)==raw
                     and stored(db,app,key,value,current)==before,"spreadsheet_proof_conflict")
        db.commit()
        count=len(claims) if mode=="changes" else 0
        return {**base,"status":"simulated","diagnosed":len(claims),
                "workerConcordanceVerified":worker_bound,
                "changesReviewed":count,"changeIdentityHints":hints,
                "changeIdentityUnresolved":count-hints,"diagnosedByMotor":routes,
                "diagnostics":{k:v for k,v in totals.items() if type(v) is int or isinstance(v,dict)}}
    except gate.Held as exc:
        db.rollback()
        # Only fixed public diagnostic codes, never a dynamic message.
        allowed={"invalid_context","spreadsheet_proof_missing","spreadsheet_proof_expired",
                 "spreadsheet_proof_conflict","spreadsheet_proof_integrity",
                 "spreadsheet_qualification_limit","spreadsheet_research_held",
                 "catalogue_held","fixture_source_required","wrong_application",
                 "spreadsheet_worker_held","spreadsheet_worker_extraction_conflict"}
        return {**base,"reason":str(exc) if str(exc) in allowed else "spreadsheet_qualification_held"}
    except Exception:
        db.rollback()
        return {**base,"reason":"spreadsheet_qualification_held"}
