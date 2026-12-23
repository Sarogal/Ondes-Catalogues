"""Durable spreadsheet cell proof rehearsal, fixture-only, not a receipt.

Use the existing account-bound HMAC and private SQLite state. Re-extract
from exact synthetic MIME bytes, never accept caller-supplied cell claims.
No trusted receipt, sender attestation, referral or Publisher.
Worker-bound mode is an explicit fixture-only comparison, not attestation.
No raw event values, names, filenames, URLs, mail or document bytes stored.
"""
import email.policy
from email.parser import BytesParser
import hmac
import json
import re

from scripts import ondes_mail_bridge_common as gate
from scripts import ondes_mail_collector as collector
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import ondes_mail_html_tables as html
from scripts import ondes_mail_lifecycle as lifecycle
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_organizers as organizers
from scripts import ondes_mail_referrals as refs
from scripts import ondes_mail_spreadsheet_events as events
from scripts import ondes_mail_spreadsheet_changes as changes
from scripts import ondes_mail_csv_research as csv_reader

SCHEMA="ondes.mail.spreadsheet.cell-proof.fixture.v1"
PROFILE="spreadsheet-research-contract-v1"
FORMATS={
    "text/csv":"csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":"xlsx",
    "application/vnd.oasis.opendocument.spreadsheet":"ods",
    "application/vnd.ms-excel":"xls",
}
READERS={"discovery":{"csv":csv_reader.analyze,"xlsx":events.analyze_xlsx,
                       "ods":events.analyze_ods,"xls":events.analyze_xls},
         "changes":{"csv":changes.analyze_csv,"xlsx":changes.analyze_xlsx,
                    "ods":changes.analyze_ods,"xls":changes.analyze_xls}}
MAX_BATCHES=10000
MAX_PAYLOAD=384_000
MAX_PROOFS=2000
FIELD_NAMES={"kind","title","artists","date","endDate","time","venue","city",
             "address","postalCode","organizer","edition","priceCents","currency",
             "ageYears","reservationMode","ticketUrlPresent","officialUrlPresent",
             "status","newDate"}
FLAGS={"simulationOnly":True,"senderAuthenticated":False,"receiptVerified":False,
       "publicUseVerified":False,"publicationAllowed":False,"mutationAllowed":False,
       "productionWrites":0}


def mac(key,app,purpose,value):
    return refs.mac(key,app,purpose,value)


def require(ok,reason="spreadsheet_proof_held"):
    gate.require(ok,reason)


def context(db,app,key,source,uid):
    require(type(source) is fixture.FixtureSource and type(uid) is int and
            0<uid<=collector.MAX_UID,"fixture_source_required")
    require(db.execute("SELECT marker FROM fixture_cycle_marker").fetchall()==[(fixture.MARKER,)],
            "fixture_setup_required")
    organizers.load(db,app,key)


def initialize(db,app,key):
    try:
        db.execute("BEGIN IMMEDIATE")
        organizers.load(db,app,key)
        require(db.execute("SELECT marker FROM fixture_cycle_marker").fetchall()==[(fixture.MARKER,)],
                "fixture_setup_required")
        db.execute("CREATE TABLE IF NOT EXISTS fixture_spreadsheet_proofs (id TEXT PRIMARY KEY, payload BLOB NOT NULL, tag TEXT NOT NULL, expires INTEGER NOT NULL)")
        db.commit()
    except Exception:
        db.rollback()
        raise gate.Held("spreadsheet_proof_setup_held") from None


def attachment(raw):
    """Narrow fixture envelope, not the collector's general MIME admission."""
    require(type(raw) is bytes and 0<len(raw)<=pipeline.MAX_BYTES,"message_size")
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    leaves=pipeline.parts(message)
    require(message.get_content_type()=="multipart/mixed" and
            len(leaves)==2 and len(message.get_payload())==2 and
            not (message.preamble or "").strip() and not (message.epilogue or "").strip(),
            "spreadsheet_fixture_envelope")
    for field in ("Subject","From","Auto-Submitted","X-Spam-Flag"):
        values=message.get_all(field,[])
        require(len(values)<=1 and not any(getattr(h,"defects",()) for h in values),
                "malformed_mime")
    subject=str(message["Subject"] or "")
    require(len(subject)<=2000 and not re.match(r"^\s*(?:re|tr|fw|fwd)\s*:",subject,re.I)
            and str(message["Auto-Submitted"] or "").casefold() in {"","no"} and
            str(message["X-Spam-Flag"] or "").casefold()!="yes","spreadsheet_fixture_envelope")
    html.guards(subject)
    body,part=leaves
    require(body.get_content_type()=="text/plain" and not pipeline.attached(body) and
            part.get_content_disposition()=="attachment","spreadsheet_fixture_envelope")
    visible=body.get_content()
    require(type(visible) is str and len(visible)<=100_000 and not body.defects,
            "spreadsheet_fixture_envelope")
    html.guards(visible)
    kind=FORMATS.get(part.get_content_type())
    name=part.get_filename()
    require(kind is not None and type(name) is str and
            bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,127}",name)) and
            name.lower().endswith("."+kind),"spreadsheet_fixture_envelope")
    html.guards(name)
    return kind,pipeline.decode_attachment(part)


def coordinate(origin):
    base={"sheetIndex","row","column"}
    merge={"targetRow","targetColumn","mergeFirstRow","mergeLastRow"}
    require(type(origin) is dict and set(origin) in (base,base|merge),
            "spreadsheet_proof_coordinate")
    require(all(type(v) is int and v>0 for v in origin.values()) and
            origin["sheetIndex"]<=12 and origin["row"]<=250 and origin["column"]<=64,
            "spreadsheet_proof_coordinate")
    if set(origin)==base|merge:
        require(origin["row"]==origin["mergeFirstRow"]<origin["targetRow"]<=
                origin["mergeLastRow"]<=250 and origin["targetColumn"]==origin["column"] and
                origin["mergeLastRow"]-origin["mergeFirstRow"]+1<=32,
                "spreadsheet_proof_coordinate")
    return origin


def _build_with_research(raw,app,key,mode,reference,created,*,worker_bound=False):
    require(mode in READERS,"spreadsheet_proof_mode")
    kind,data=attachment(raw)
    require(type(worker_bound) is bool,"spreadsheet_proof_mode")
    report=None
    if worker_bound:
        from scripts import ondes_mail_documents as documents
        from scripts import ondes_mail_spreadsheet_worker as protocol
        worker_mode="spreadsheet:"+kind+":"+app+":"+mode
        try:
            report=protocol.validate(documents.sandbox_output(worker_mode,data),worker_mode,data)
        except Exception:
            raise gate.Held("spreadsheet_worker_held") from None
        require(report["status"]=="review","spreadsheet_worker_held")
    # This host reader remains strictly a synthetic-fixture comparison.
    # No host reader runs on a failed worker response in bound mode.
    result=READERS[mode][kind](data,app)
    expected="structured_research" if mode=="discovery" else "private_change_research"
    require(result.get("classification")==expected and result.get("publicationAllowed") is False,
            "spreadsheet_research_held")
    claims=result["events" if mode=="discovery" else "changes"]
    origins=result["fieldProvenance"]
    require(0<len(claims)==len(origins)<=events.MAX_EVENTS,"spreadsheet_proof_limit")
    message=collector.fingerprint(key,app,b"message",raw)
    document=collector.fingerprint(key,app,b"spreadsheet-attachment",data)
    binding=[SCHEMA,PROFILE,mode,kind,message,document,reference]
    rows=[]
    count=0
    for claim,group in zip(claims,origins):
        event=claim if mode=="discovery" else claim["oldEvent"]
        require(event["app"]==app and event["kind"] in refs.ROUTES[app] and
                event["publicationAllowed"] is False,"spreadsheet_proof_scope")
        digest=mac(key,app,b"spreadsheet-claim",[binding,claim])
        entries=[]
        require(type(group) is list and bool(group),"spreadsheet_proof_coordinate")
        for origin in group:
            fields=[]
            require(type(origin) is dict and bool(origin),"spreadsheet_proof_coordinate")
            for field,coord in sorted(origin.items()):
                require(field in FIELD_NAMES,"spreadsheet_proof_field")
                coord=coordinate(coord)
                count+=1
                require(count<=MAX_PROOFS,"spreadsheet_proof_limit")
                fields.append({"field":field,"coordinate":coord,
                               "proof":mac(key,app,b"spreadsheet-cell",[binding,digest,field,coord])})
            entries.append(fields)
        rows.append({"claim":digest,"origins":entries})
    value={"schema":SCHEMA,"profile":PROFILE,"app":app,"mode":mode,"format":kind,
            "message":message,"attachment":document,"reference":reference,
            "extraction":mac(key,app,b"spreadsheet-extraction",[binding,result]),
            "claims":rows,"proofCount":count,"created":created,
            "expires":created+lifecycle.RETENTION_SECONDS}
    if worker_bound:
        require(report["claims"]==len(claims) and report["fieldProofs"]==count and
                hmac.compare_digest(report["extractionDigest"],
                    protocol.extraction_digest(worker_mode,data,result)),
                "spreadsheet_worker_extraction_conflict")
        # Only the keyed commitment leaves transient scope. Never store
        # the worker report or its unkeyed content/attachment digest.
        value["workerBinding"]=mac(key,app,b"spreadsheet-worker-binding",
                                   [binding,value["extraction"],report])
    return value,result


def build(raw,app,key,mode,reference,created,*,worker_bound=False):
    value,_=_build_with_research(raw,app,key,mode,reference,created,worker_bound=worker_bound)
    return value


def identifier(key,app,value):
    purpose=b"spreadsheet-worker-proof-id" if "workerBinding" in value else b"spreadsheet-proof-id"
    return mac(key,app,purpose,[value["message"],value["mode"]])


def seal(key,app,payload):
    return collector.fingerprint(key,app,b"spreadsheet-proof-row",payload)


def decode(record,app,key):
    ident,payload,tag,expires=record
    require(type(payload) is bytes and 0<len(payload)<=MAX_PAYLOAD and
            type(tag) is str and hmac.compare_digest(tag,seal(key,app,payload)),
            "spreadsheet_proof_integrity")
    value=json.loads(payload)
    require(organizers.canonical(value)==payload and value["schema"]==SCHEMA and
            value["profile"]==PROFILE and value["app"]==app and
            value["mode"] in READERS and value["format"] in FORMATS.values() and
            identifier(key,app,value)==ident and
            type(value["created"]) is int and type(expires) is int and
            value["created"]+lifecycle.RETENTION_SECONDS==expires==value["expires"],
            "spreadsheet_proof_integrity")
    if "workerBinding" in value:
        require(type(value["workerBinding"]) is str and
                bool(re.fullmatch(r"[0-9a-f]{64}",value["workerBinding"])),
                "spreadsheet_proof_integrity")
    return value


def refresh_allowed(db,app,key,source,old,new,current):
    """Only explicit fixture sweep may rebind a sealed proof to a newer receipt."""
    before,after=old["reference"],new["reference"]
    require(type(before) is dict and set(before)=={"uidValidity","uid"} and
            all(type(before[k]) is int and 0<before[k]<=collector.MAX_UID for k in before)
            and before!=after and (before["uidValidity"]!=after["uidValidity"]
                 or before["uid"]<after["uid"]),"spreadsheet_proof_conflict")
    epoch=after["uidValidity"]
    require(epoch==source.uidvalidity==lifecycle.bound(db,app,key,current) and
            db.execute("SELECT 1 FROM epochs WHERE epoch=?",
                       (before["uidValidity"],)).fetchone() is not None,
            "spreadsheet_proof_conflict")
    receipt=db.execute(
        "SELECT r.digest FROM receipts r "
        "JOIN receipt_retention t ON r.epoch=t.epoch AND r.uid=t.uid "
        "JOIN observations o ON r.digest=o.digest "
        "JOIN observation_retention a ON o.digest=a.digest "
        "WHERE r.epoch=? AND r.uid=? AND t.created<=? AND t.created>? "
        "AND a.created<=? AND a.created>? "
        "AND json_extract(o.hint,'$.classification')='quarantined' "
        "AND json_extract(o.hint,'$.quarantineReason')='unsupported_attachment' "
        "AND r.uid=(SELECT max(x.uid) FROM receipts x WHERE x.epoch=r.epoch AND x.digest=r.digest)",
        (epoch,after["uid"],current,current-lifecycle.RETENTION_SECONDS,
         current,current-lifecycle.RETENTION_SECONDS)).fetchone()
    require(receipt==(new["message"],),"spreadsheet_proof_conflict")


def record(db,app,key,source,*,uid,mode,now,worker_bound=False,receipt_refresh=False):
    base={"status":"held","reason":None,"newBatches":0,"duplicateBatches":0,
          "fieldProofs":0,"refreshedBatches":0,"workerConcordanceVerified":False,**FLAGS}
    try:
        require(type(receipt_refresh) is bool and (not receipt_refresh or worker_bound is True),
                "spreadsheet_proof_mode")
        context(db,app,key,source,uid)
        current=refs.clock(now)
        raw=source.read(uid)
        ref={"uidValidity":source.uidvalidity,"uid":uid}
        value=build(raw,app,key,mode,ref,current,worker_bound=worker_bound)
        ident=identifier(key,app,value)
        db.execute("BEGIN IMMEDIATE")
        context(db,app,key,source,uid)
        require(source.uidvalidity==ref["uidValidity"] and source.read(uid)==raw,"spreadsheet_fixture_changed")
        previous=db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs WHERE id=?",
                            (ident,)).fetchone()
        if previous is not None:
            old=decode(previous,app,key)
            require(old["created"]<=current<old["expires"],"spreadsheet_proof_expired")
            replacement={**value,"created":old["created"],"expires":old["expires"]}
            if old!=replacement:
                require(receipt_refresh and "workerBinding" in old,"spreadsheet_proof_conflict")
                refresh_allowed(db,app,key,source,old,value,current)
                # Reconstruct the prior sealed content against the exact
                # same raw message, never trust the old row alone.
                previous_value=build(raw,app,key,mode,old["reference"],old["created"],
                                     worker_bound=True)
                require(previous_value==old and source.read(uid)==raw,
                        "spreadsheet_proof_conflict")
                refresh_allowed(db,app,key,source,old,value,current)
                payload=organizers.canonical(replacement)
                require(len(payload)<=MAX_PAYLOAD,"spreadsheet_proof_limit")
                db.execute("UPDATE fixture_spreadsheet_proofs SET payload=?,tag=? WHERE id=?",
                           (payload,seal(key,app,payload),ident))
                db.commit()
                return {**base,"status":"simulated","refreshedBatches":1,
                        "workerConcordanceVerified":True}
            db.commit()
            return {**base,"status":"simulated","duplicateBatches":1,"workerConcordanceVerified":worker_bound}
        require(db.execute("SELECT count(*) FROM fixture_spreadsheet_proofs").fetchone()[0]<MAX_BATCHES,
                "spreadsheet_proof_limit")
        payload=organizers.canonical(value)
        require(len(payload)<=MAX_PAYLOAD,"spreadsheet_proof_limit")
        db.execute("INSERT INTO fixture_spreadsheet_proofs VALUES (?,?,?,?)",
                   (ident,payload,seal(key,app,payload),value["expires"]))
        db.commit()
        return {**base,"status":"simulated","newBatches":1,"fieldProofs":value["proofCount"],"workerConcordanceVerified":worker_bound}
    except gate.Held as exc:
        db.rollback()
        return {**base,"reason":str(exc)}
    except Exception:
        db.rollback()
        return {**base,"reason":"spreadsheet_proof_held"}


def replay(db,app,key,source,*,uid,mode,now,worker_bound=False):
    base={"status":"held","verifiedFields":0,"workerConcordanceVerified":False,**FLAGS}
    try:
        context(db,app,key,source,uid)
        current=refs.clock(now)
        raw=source.read(uid)
        ref={"uidValidity":source.uidvalidity,"uid":uid}
        value=build(raw,app,key,mode,ref,current,worker_bound=worker_bound)
        ident=identifier(key,app,value)
        db.execute("BEGIN")
        context(db,app,key,source,uid)
        stored=db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs WHERE id=?",
                          (ident,)).fetchone()
        require(stored is not None,"spreadsheet_proof_missing")
        old=decode(stored,app,key)
        require(old["created"]<=current<old["expires"] and source.uidvalidity==ref["uidValidity"] and source.read(uid)==raw,
                "spreadsheet_proof_expired")
        require(old=={**value,"created":old["created"],"expires":old["expires"]},
                "spreadsheet_proof_conflict")
        db.commit()
        return {**base,"status":"simulated","verifiedFields":old["proofCount"],"workerConcordanceVerified":worker_bound}
    except Exception:
        db.rollback()
        return base


def purge(db,app,key,*,now):
    base={"status":"held","removed":0,"mailDeleted":0,**FLAGS}
    try:
        current=refs.clock(now)
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        organizers.load(db,app,key)
        require(db.execute("SELECT marker FROM fixture_cycle_marker").fetchall()==[(fixture.MARKER,)],
                "fixture_setup_required")
        # Stream each sealed payload instead of materializing a potentially
        # multi-gigabyte registry; hold before deleting on any integrity error.
        records=db.execute("SELECT id,payload,tag,expires FROM fixture_spreadsheet_proofs "
                           "ORDER BY expires,id LIMIT ?",(MAX_BATCHES+1,))
        expired=[]
        for number,record in enumerate(records,1):
            require(number<=MAX_BATCHES,"spreadsheet_proof_limit")
            value=decode(record,app,key)
            if value["expires"]<=current and len(expired)<lifecycle.MAX_PURGE:
                expired.append(record[0])
        for ident in expired:
            db.execute("DELETE FROM fixture_spreadsheet_proofs WHERE id=?",(ident,))
        db.commit()
        return {**base,"status":"simulated","removed":len(expired)}
    except Exception:
        db.rollback()
        return base
