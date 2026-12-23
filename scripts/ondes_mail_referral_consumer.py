"""Read-only consumption rehearsal for individually bound referral claims.

Only the explicit fixture mailbox and synthetic attestations are supported.
No catalogue or registry writes, no admission, no publication. The selected
claim is rederived from the exact original bytes; neighboring claims are
not delivered to its motor. Results are aggregate diagnostic counts only.
"""
import datetime as dt
import hmac

from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as referrals
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_go_bridge as go
from scripts import ondes_mail_po_bridge as po

MAX_BATCH=10


def select(db,app,key,*,current,offset):
    """Authenticated reference snapshot, including inactive rows in pagination.

    Offset is for a disposable stable fixture snapshot, not a durable cursor.
    Changes between pages may shift rows, so no complete-coverage claim.
    """
    try:
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        owners={referrals.mac(key,app,b"referral-organization",oid)
                for oid,row in state.items() if not row["revoked"] and row["identityLevel"]==1}
        count=db.execute("SELECT count(*) FROM mail_referrals").fetchone()[0]
        gate.require(count<=referrals.MAX_PENDING,"referral_limit")
        selected=[]
        skipped={"expired":0,"revokedOrUnknown":0,"unavailable":0}
        fetched=db.execute("SELECT id,payload,tag,expires FROM mail_referrals ORDER BY id LIMIT ? OFFSET ?",
                           (MAX_BATCH,offset)).fetchall()
        for identifier,payload,tag,expires in fetched:
            row=referrals.validate(payload,app,key,tag)
            gate.require(referrals.row_id(key,app,row)==identifier and expires==row["expires"],
                         "referral_integrity")
            if expires<=current:
                skipped["expired"]+=1
                continue
            if row["organization"] not in owners:
                skipped["revokedOrUnknown"]+=1
                continue
            try:
                ref,until=referrals.reference(db,app,key,row["message"],current,
                                               expected=row["reference"])
                gate.require(ref==row["reference"] and expires<=until,"receipt_unavailable")
            except gate.Held:
                skipped["unavailable"]+=1
                continue
            selected.append((identifier,payload,tag,expires,row))
        db.commit()
        return selected,skipped,len(fetched),count
    except Exception:
        db.rollback()
        raise gate.Held("consumer_snapshot_held") from None


def exact_candidate(row,raw,app,key,db,*,now,attest_fixture):
    attestation,verifier=attest_fixture(raw,app,key,now)
    candidates,oid=gate.parse_bound(raw,app,key,db,now=now,attestation=attestation,
                                   verify_attestation=verifier)
    gate.require(hmac.compare_digest(row["organization"],
                    referrals.mac(key,app,b"referral-organization",oid)),"claim_binding_held")
    matching=[candidate for candidate in candidates
              if referrals.ROUTES[app].get(candidate["kind"])==row["route"] and
              hmac.compare_digest(row["claim"],referrals.mac(key,app,b"referral-claim",candidate))]
    gate.require(len(matching)==1,"claim_binding_held")
    return matching[0],oid


def context(app,snapshots,today):
    """Prepare existing editorial inputs once per batch; fixtures only."""
    if app==go.APP:
        gate.require(set(snapshots)=={"current","history","single_state","international_state",
                                     "festivals","genre_attested"},"invalid_context")
        current=snapshots["current"]
        index=go.common.NameIndex(current,snapshots["history"],snapshots["single_state"],
                                  snapshots["international_state"],
                                  genre_attested=snapshots["genre_attested"],today=today)
        return (index,go.indexed(go.rows(current,"venues")),go.indexed(go.rows(current,"events")),
                go.rows(snapshots["festivals"],"festivals"))
    gate.require(app==po.APP and set(snapshots)=={"outings","permanent_places"},"invalid_context")
    return (po.catalogue(snapshots["outings"],"events"),
            po.catalogue(snapshots["permanent_places"],"places"))


def diagnostic(app,row,ctx,today):
    if app==go.APP:
        metrics=go.empty_report()
        if dt.date.fromisoformat(row.get("endDate",row["date"]))<today:
            metrics["pastCandidates"]+=1
        elif row["kind"]=="concert":
            go.concert_report(row,*ctx[:3],metrics)
        elif row["kind"]=="festival":
            go.festival_report(row,ctx[3],ctx[0],metrics)
        else:
            raise gate.Held("wrong_application")
    else:
        metrics=po.empty_report()
        if row["kind"]=="outing":
            po.outing(row,ctx[0],metrics,today)
        elif row["kind"]=="permanent_place":
            po.permanent(row,ctx[1],metrics)
        else:
            raise gate.Held("wrong_application")
    return metrics


def merge_counts(total,part):
    for k,value in part.items():
        if type(value) is int:
            total[k]+=value
        elif isinstance(value,dict):
            for name,count in value.items():
                total[k][name]+=count


def recheck(db,app,key,*,current,selected,oid):
    """Discard a diagnostic if its reference or organization changed mid-read."""
    identifier,payload,tag,expires,row=selected
    try:
        db.execute("BEGIN")
        state,_,_=organizers.load(db,app,key)
        gate.require(oid in state and not state[oid]["revoked"]
                     and state[oid]["identityLevel"]==1,"provenance_held")
        actual=db.execute("SELECT payload,tag,expires FROM mail_referrals WHERE id=?",
                          (identifier,)).fetchone()
        gate.require(actual==(payload,tag,expires),"reference_changed")
        ref,until=referrals.reference(db,app,key,row["message"],current,
                                       expected=row["reference"])
        gate.require(ref==row["reference"] and current<expires<=until,"receipt_unavailable")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("reference_changed") from None


def preview(db,app,key,source,*,now,today,snapshots,attest_fixture,offset=0):
    """Bounded read-only preview; never acknowledge or remove a pending lead."""
    routes={r:0 for r in sorted(referrals.ROUTES.get(app,{}).values())}
    base={"status":"held","examined":0,"diagnosed":0,"held":0,"nextOffset":None,
          "diagnosedByMotor":routes,"skipped":None,"diagnostics":None,
          "simulationOnly":True,"publicationAllowed":False,"productionWrites":0,
          "motorOutcomesMeasured":False,"snapshotCoverageGuaranteed":False}
    try:
        gate.require(type(source) is fixture.FixtureSource and type(today) is dt.date
                     and callable(attest_fixture) and isinstance(snapshots,dict)
                     and type(offset) is int and 0<=offset<=referrals.MAX_PENDING,
                     "invalid_context")
        current=referrals.clock(now)
        fixture.preflight(db,app,key,now)
        gate.require(source.uidvalidity==fixture.lifecycle.bound(db,app,key,current),
                     "receipt_unavailable")
        ctx=context(app,snapshots,today)
        selected,skipped,examined,count=select(db,app,key,current=current,offset=offset)
        totals=go.empty_report() if app==go.APP else po.empty_report()
        by_route=dict(routes)
        held=0
        for item in selected:
            row=item[-1]
            try:
                raw=source.read(row["reference"]["uid"])
                gate.require(type(raw) is bytes and hmac.compare_digest(row["message"],
                    collector.fingerprint(key,app,b"message",raw)),"claim_binding_held")
                candidate,oid=exact_candidate(row,raw,app,key,db,now=now,
                                                attest_fixture=attest_fixture)
                part=diagnostic(app,candidate,ctx,today)
                recheck(db,app,key,current=current,selected=item,oid=oid)
                merge_counts(totals,part)
                by_route[row["route"]]+=1
            except (gate.Held,KeyError):
                held+=1
        # The returned diagnostics contain only the existing fixed counters.
        totals={k:v for k,v in totals.items() if type(v) is int or isinstance(v,dict)}
        return {**base,"status":"simulated","examined":examined,
                "diagnosed":sum(by_route.values()),"held":held,
                "nextOffset":offset+examined if offset+examined<count else None,
                "diagnosedByMotor":by_route,"skipped":skipped,"diagnostics":totals}
    except Exception:
        db.rollback()
        return base
