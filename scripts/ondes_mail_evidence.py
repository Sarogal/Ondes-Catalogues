"""Synthetic-only durable calendar receipt and revision rehearsal.

No production authentication, event authority, retention of raw mail or
calendar text, or Publisher calls. Only exact pseudonymous receipt and
revision fingerprints are stored. No event fields or names are persisted.
The trusted verifier is a fixture interface, not a production trust root.
"""
import email.policy
from email.parser import BytesParser
import hmac

from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_provenance as provenance
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_calendar as calendar

MAX_RECEIPTS=10000
MAX_REVISIONS=20000


class Held(ValueError):
    pass


def require(ok,reason):
    if not ok:
        raise Held(reason)


def mac(key,app,purpose,value):
    return collector.fingerprint(key,app,purpose,organizers.canonical(value))


def initialize(db,app,key):
    """Explicit local fixture setup; no scheduled entry point."""
    try:
        db.execute("BEGIN IMMEDIATE")
        organizers.binding(db,app,key)
        organizers.load(db,app,key)
        db.execute("CREATE TABLE IF NOT EXISTS mail_evidence_receipts (digest TEXT PRIMARY KEY, organization TEXT NOT NULL, evidence TEXT NOT NULL, tag TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS mail_evidence_revisions (identity TEXT PRIMARY KEY, sequence INTEGER NOT NULL, claim TEXT NOT NULL, receipt TEXT NOT NULL, tag TEXT NOT NULL)")
        db.commit()
    except Exception:
        db.rollback()
        raise Held("evidence_initialization_held") from None


def receipt_tag(key,app,digest,organization,evidence):
    return mac(key,app,b"evidence-receipt",[digest,organization,evidence])


def revision_tag(key,app,identity,sequence,claim,receipt):
    return mac(key,app,b"evidence-revision",[identity,sequence,claim,receipt])


def calendar_rows(raw,app,key):
    """Extract only from the same exact message evaluated by provenance.

    Hold mixed PDF/image messages; native parser isolation is not yet
    certified. Use the existing whole-message guard, then replay the
    explicit calendars. Never accept separately supplied event fields.
    """
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    leaves=pipeline.parts(message)
    attachments=[p for p in leaves if pipeline.attached(p)]
    require(bool(attachments) and all(p.get_content_type()=="text/calendar"
                                     for p in attachments),"calendar_only_required")
    report=pipeline.analyze(raw,app,key)
    require(report["classification"]=="private_review","message_held")
    rows={}
    seen=set()
    for part in attachments:
        data=pipeline.decode_attachment(part)
        digest=collector.fingerprint(key,app,b"calendar-document",data)
        if digest in seen:
            continue
        seen.add(digest)
        parsed=calendar.analyze(data,app,key)
        require(parsed["classification"]=="attachment_review" and parsed["documentAnalyzed"],
                "calendar_held")
        for row in parsed["events"]:
            uid=row["uidFingerprint"]
            require(uid not in rows,"calendar_identity_conflict")
            rows[uid]=row
    require(bool(rows),"no_relevant_calendar_events")
    return list(rows.values())


def record_calendar_mail(db,app,key,raw,*,now,attestation=None,verify_attestation=None):
    """Atomically rehearse receipt deduplication and latest revision memory.

    Changed event fields at an equal sequence, or a stale sequence, hold
    the entire message. No higher version is an approved update. The
    returned report contains counts only. No raw fields leave this module.
    """
    base={"status":"held","reason":None,"newIdentities":0,"higherRevisions":0,
          "sameRevisions":0,"duplicateReceipts":0,"senderAuthenticated":False,
          "publicUseVerified":False,"publicationAllowed":False,"simulationOnly":True}
    try:
        decision=provenance.evaluate(raw,app,key,db,now=now,attestation=attestation,
                                     verify_attestation=verify_attestation)
        require(decision["simulatedPolicyPassed"] is True,"provenance_held")
        oid=decision["organizationId"]
        rows=calendar_rows(raw,app,key)
        digest=collector.fingerprint(key,app,b"message",raw)
        owner=mac(key,app,b"evidence-organization",oid)
        proof=mac(key,app,b"evidence-attestation",attestation)
        db.execute("BEGIN IMMEDIATE")
        # Reload the organizer registry under the same write transaction
        # to reject revocation between verification and receipt recording.
        state,_,_=organizers.load(db,app,key)
        require(oid in state and not state[oid]["revoked"]
                and state[oid]["identityLevel"]==1,"organizer_held")
        old=db.execute("SELECT organization,evidence,tag FROM mail_evidence_receipts WHERE digest=?",(digest,)).fetchone()
        if old is not None:
            require(old[0]==owner and hmac.compare_digest(old[2],
                    receipt_tag(key,app,digest,old[0],old[1])),"evidence_integrity")
            db.commit()
            return {**base,"status":"duplicate","duplicateReceipts":1}
        require(db.execute("SELECT count(*) FROM mail_evidence_receipts").fetchone()[0]<MAX_RECEIPTS,
                "evidence_limit")
        pending=[]
        new=higher=same=0
        for row in rows:
            identity=mac(key,app,b"evidence-identity",[oid,row["uidFingerprint"]])
            sequence=row["sequence"]
            # The parser binds substantive calendar fields, including
            # title and location, without exposing their text. This remains
            # a source claim, not a verified cross-source event identity.
            claim=mac(key,app,b"evidence-claim",
                      {k:v for k,v in row.items() if k not in {"sequence","uidFingerprint"}})
            previous=db.execute("SELECT sequence,claim,receipt,tag FROM mail_evidence_revisions WHERE identity=?",(identity,)).fetchone()
            if previous is None:
                new+=1
            else:
                oldseq,oldclaim,oldreceipt,tag=previous
                require(hmac.compare_digest(tag,revision_tag(key,app,identity,oldseq,oldclaim,oldreceipt)),
                        "evidence_integrity")
                oldproof=db.execute("SELECT organization,evidence,tag FROM mail_evidence_receipts WHERE digest=?",(oldreceipt,)).fetchone()
                require(oldproof is not None and oldproof[0]==owner and
                        hmac.compare_digest(oldproof[2],receipt_tag(key,app,oldreceipt,oldproof[0],oldproof[1])),
                        "evidence_integrity")
                require(sequence>=oldseq,"stale_revision")
                if sequence==oldseq:
                    require(claim==oldclaim,"conflicting_revision")
                    same+=1
                    continue
                higher+=1
            pending.append((identity,sequence,claim,digest,
                            revision_tag(key,app,identity,sequence,claim,digest)))
        require(db.execute("SELECT count(*) FROM mail_evidence_revisions").fetchone()[0]+new<=MAX_REVISIONS,
                "evidence_limit")
        db.execute("INSERT INTO mail_evidence_receipts VALUES (?,?,?,?)",
                   (digest,owner,proof,receipt_tag(key,app,digest,owner,proof)))
        db.executemany("INSERT INTO mail_evidence_revisions VALUES (?,?,?,?,?) ON CONFLICT(identity) DO UPDATE SET sequence=excluded.sequence,claim=excluded.claim,receipt=excluded.receipt,tag=excluded.tag",
                       pending)
        db.commit()
        return {**base,"status":"recorded","newIdentities":new,
                "higherRevisions":higher,"sameRevisions":same}
    except Held as exc:
        db.rollback()
        # The reasons raised here are fixed. Lower-level parser exceptions
        # are not propagated as diagnostics.
        code=str(exc)
        allowed={"provenance_held","calendar_only_required","message_held","calendar_held",
                 "calendar_identity_conflict","no_relevant_calendar_events","organizer_held",
                 "evidence_integrity","evidence_limit","stale_revision","conflicting_revision"}
        return {**base,"reason":code if code in allowed else "evidence_held"}
    except Exception:
        db.rollback()
        return {**base,"reason":"evidence_held"}
