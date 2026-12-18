"""Read-only, fixture-only selection of spreadsheet research jobs.

Inspect committed unsupported-attachment observations without changing
their quarantine or the ordinary collector. Only synthetic FixtureSource
bytes, no real IMAP, no proof writes, no catalogue access. The selected
plan is transient and is NOT a trusted receipt or publication permission.
"""
import email.policy
from email.parser import BytesParser
import hmac

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_content as content
from scripts import ondes_mail_html_tables as html
from scripts import ondes_mail_mime_pipeline as pipeline

MAX_SCAN=5
PURPOSES=("discovery","changes")
SAFE_OPPOSITE={"spreadsheet_research_held","event_change_unverified"}


def pending(db,epoch,current,after_uid):
    return db.execute(
        "SELECT r.uid,r.digest FROM receipts r "
        "JOIN receipt_retention t ON r.epoch=t.epoch AND r.uid=t.uid "
        "JOIN observations o ON r.digest=o.digest "
        "JOIN observation_retention a ON o.digest=a.digest "
        "WHERE r.epoch=? AND r.uid>? AND t.created<=? AND t.created>? "
        "AND a.created<=? AND a.created>? "
        "AND json_extract(o.hint,'$.classification')='quarantined' "
        "AND json_extract(o.hint,'$.quarantineReason')='unsupported_attachment' "
        "AND r.uid=(SELECT max(x.uid) FROM receipts x WHERE x.epoch=r.epoch AND x.digest=r.digest) "
        "ORDER BY r.uid LIMIT ?",
        (epoch,after_uid,current,current-lifecycle.RETENTION_SECONDS,
         current,current-lifecycle.RETENTION_SECONDS,MAX_SCAN)).fetchall()


def envelope(raw):
    # Reuse the narrow MIME contract, with additional automatic-message
    # suppression and cross-part privacy guards. Never invoke a cell reader.
    kind,data=proof.attachment(raw)
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    subject=str(message["Subject"] or "")
    gate.require(not content.AUTOMATIC.search(content.folded(subject)) and
                 str(message["Auto-Submitted"] or "").strip().casefold() in {"","no"} and
                 str(message["X-Spam-Flag"] or "").strip().casefold()!="yes",
                 "spreadsheet_envelope_held")
    body,part=pipeline.parts(message)
    html.guards("\n".join((subject,body.get_content(),part.get_filename())))
    return kind,data


def select_mode(app,kind,data):
    reports={}
    for purpose in PURPOSES:
        mode="spreadsheet:"+kind+":"+app+":"+purpose
        reports[purpose]=worker.validate(documents.sandbox_output(mode,data),mode,data)
    selected=[p for p in PURPOSES if reports[p]["status"]=="review"]
    if len(selected)!=1:
        return None
    purpose=selected[0]
    opposite=next(p for p in PURPOSES if p!=purpose)
    if reports[opposite]["reason"] not in SAFE_OPPOSITE:
        return None
    return purpose


def plan_locked(db,app,key,source,*,now,after_uid=0):
    """Called under the existing private state lock; return transient jobs.

    Worker/identity failures abort the whole page, never advance a cursor.
    Ordinary content holds are counted without changing stored receipts.
    """
    gate.require(type(source) is fixture.FixtureSource and
                 type(after_uid) is int and 0<=after_uid<=collector.MAX_UID,
                 "invalid_context")
    fixture.preflight(db,app,key,now)
    current=refs.clock(now)
    epoch=lifecycle.bound(db,app,key,current)
    gate.require(epoch>0 and source.uidvalidity==epoch,"receipt_unavailable")
    rows=pending(db,epoch,current,after_uid)
    jobs=[]
    counts={"examined":0,"envelopeHeld":0,"modeHeld":0,"discovery":0,"changes":0}
    checked=[]
    for uid,digest in rows:
        counts["examined"]+=1
        raw=source.read(uid)
        gate.require(type(raw) is bytes and hmac.compare_digest(
                     digest,collector.fingerprint(key,app,b"message",raw)),
                     "receipt_changed")
        checked.append((uid,digest))
        try:
            kind,data=envelope(raw)
        except Exception:
            counts["envelopeHeld"]+=1
            continue
        purpose=select_mode(app,kind,data)
        if purpose is None:
            counts["modeHeld"]+=1
        else:
            jobs.append((uid,purpose))
            counts[purpose]+=1
    # Recheck the page, identity and original bytes after all worker calls.
    gate.require(lifecycle.bound(db,app,key,current)==epoch and
                 source.uidvalidity==epoch and pending(db,epoch,current,after_uid)==rows,
                 "receipt_changed")
    for uid,digest in checked:
        raw=source.read(uid)
        gate.require(type(raw) is bytes and hmac.compare_digest(
                     digest,collector.fingerprint(key,app,b"message",raw)),
                     "receipt_changed")
    return tuple(jobs),counts,(rows[-1][0] if len(rows)==MAX_SCAN else None)


def preview(state_path,app,key,*,epoch,messages,now,after_uid=0):
    base={"schema":"ondes.mail.spreadsheet.admission.fixture.v1","status":"held",
          "counts":None,"nextAfterUid":None,"simulationOnly":True,
          "receiptVerified":False,"senderAuthenticated":False,
          "publicationAllowed":False,"mutationAllowed":False,
          "productionWrites":0,"catalogueWrites":0}
    try:
        source=fixture.FixtureSource(epoch,messages)
        with collector.cycle_lock(state_path):
            db=collector.open_state(state_path,app,key)
            try:
                _,counts,next_uid=plan_locked(db,app,key,source,now=now,after_uid=after_uid)
                return {**base,"status":"simulated","counts":counts,"nextAfterUid":next_uid}
            finally:
                db.close()
    except Exception:
        return base
