"""Aggregate-only spreadsheet worker protocol.

No mail, database, network, credentials or publisher imports. The native
document worker calls this module only after its isolation/resource checks.
Direct invocation of research() is reserved for synthetic unit fixtures;
it is not proof of isolation. No cell values leave the worker protocol.
"""
import hashlib
import json
import re

SCHEMA="ondes.mail.spreadsheet.worker.v2"
PROFILE="spreadsheet-research-contract-v2"
FORMATS=("csv","xlsx","ods","xls")
APPS=("grossesondes","ptitesondes")
PURPOSES=("discovery","changes")
MODES=frozenset("spreadsheet:"+kind+":"+app+":"+purpose
                for kind in FORMATS for app in APPS for purpose in PURPOSES)
MODULE_FILES=(
    "ondes_mail_spreadsheet_worker.py",
    "ondes_mail_spreadsheet_events.py",
    "ondes_mail_spreadsheet_changes.py",
    "ondes_mail_csv_research.py",
    "ondes_mail_xlsx_cells.py",
    "ondes_mail_xlsx_typed.py",
    "ondes_mail_ods_cells.py",
    "ondes_mail_xls_cells.py",
    "ondes_mail_xls_cfb.py",
    "ondes_mail_xls_preflight.py",
    "ondes_mail_spreadsheet_xml.py",
    "ondes_mail_spreadsheet_zip.py",
    "ondes_mail_content.py",
    "ondes_mail_event_blocks.py",
    "ondes_mail_html_tables.py",
    "ondes_mail_tour_tables.py",
    "ondes_mail_festival_daily.py",
)
MAX_INPUT=384_000
MAX_RESPONSE=2048
MAX_EVENTS=200
MAX_PROOFS=2000
SAFE_REASONS={"restricted_notice","child_privacy_risk","personal_contact_risk",
              "event_change_unverified"}
FIELDS={"schema","profile","mode","digest","extractionDigest","status","reason","claims","fieldProofs",
        "publicationAllowed","senderAuthenticated","publicUseVerified","mutationAllowed"}


def encode(report):
    return json.dumps(report,ensure_ascii=True,sort_keys=True,separators=(",",":"),
                      allow_nan=False)


def base(mode,data):
    if mode not in MODES or type(data) is not bytes or not 0<len(data)<=MAX_INPUT:
        raise ValueError("spreadsheet_worker_context")
    return {"schema":SCHEMA,"profile":PROFILE,"mode":mode,
            "digest":hashlib.sha256(data).hexdigest(),"extractionDigest":None,"status":"held",
            "reason":"spreadsheet_research_held","claims":0,"fieldProofs":0,
            "publicationAllowed":False,"senderAuthenticated":False,
            "publicUseVerified":False,"mutationAllowed":False}


def extraction_digest(mode,data,result):
    """Ephemeral commitment to exact canonical research, never persisted raw."""
    header=base(mode,data)
    material=[SCHEMA,PROFILE,mode,header["digest"],result]
    return hashlib.sha256(encode(material).encode("ascii")).hexdigest()


def research(mode,data):
    report=base(mode,data)
    from scripts import ondes_mail_spreadsheet_events as events
    from scripts import ondes_mail_spreadsheet_changes as changes
    from scripts import ondes_mail_csv_research as csv_reader
    _,kind,app,purpose=mode.split(":")
    readers={"discovery":{"csv":csv_reader.analyze,"xlsx":events.analyze_xlsx,
                           "ods":events.analyze_ods,"xls":events.analyze_xls},
             "changes":{"csv":changes.analyze_csv,"xlsx":changes.analyze_xlsx,
                        "ods":changes.analyze_ods,"xls":changes.analyze_xls}}
    result=readers[purpose][kind](data,app)
    expected="structured_research" if purpose=="discovery" else "private_change_research"
    if result.get("classification")!=expected:
        reason=result.get("quarantineReason")
        return {**report,"reason":reason if reason in SAFE_REASONS else report["reason"]}
    if result.get("publicationAllowed") is not False:
        return report
    claims=result["events" if purpose=="discovery" else "changes"]
    origins=result["fieldProvenance"]
    count=sum(len(origin) for group in origins for origin in group)
    if not 0<len(claims)==len(origins)<=MAX_EVENTS or not 0<count<=MAX_PROOFS:
        return report
    return {**report,"status":"review","reason":None,"claims":len(claims),"fieldProofs":count,
            "extractionDigest":extraction_digest(mode,data,result)}


def validate(raw,mode,data):
    """Check exact schema, bounds, mode and input digest; not attestation."""
    expected=base(mode,data)
    if type(raw) is not str or not 0<len(raw)<=MAX_RESPONSE or not raw.isascii():
        raise ValueError("spreadsheet_worker_response")
    report=json.loads(raw)
    if (type(report) is not dict or set(report)!=FIELDS or encode(report)!=raw or
            any(type(report[k]) is not type(expected[k]) or report[k]!=expected[k]
                for k in FIELDS-{"status","reason","claims","fieldProofs","extractionDigest"}) or
            type(report["claims"]) is not int or type(report["fieldProofs"]) is not int):
        raise ValueError("spreadsheet_worker_response")
    if report["status"]=="review":
        if (report["reason"] is not None or type(report["extractionDigest"]) is not str or
                not re.fullmatch(r"[0-9a-f]{64}",report["extractionDigest"]) or
                not 1<=report["claims"]<=MAX_EVENTS or
                not report["claims"]<=report["fieldProofs"]<=MAX_PROOFS):
            raise ValueError("spreadsheet_worker_response")
    elif report["status"]=="held":
        if (type(report["reason"]) is not str or
                report["reason"] not in SAFE_REASONS|{"spreadsheet_research_held"} or
                report["extractionDigest"] is not None or report["claims"]!=0 or report["fieldProofs"]!=0):
            raise ValueError("spreadsheet_worker_response")
    else:
        raise ValueError("spreadsheet_worker_response")
    return report
