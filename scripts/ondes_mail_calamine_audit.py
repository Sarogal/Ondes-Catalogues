"""Opt-in differential audit: maintained reader on trusted fixtures only.

No mail input, installation, network, production dependency or sandbox
certification. Run on a disposable offline test host with the reviewed
candidate already installed: python -m scripts.ondes_mail_calamine_audit.
Do not import this module into the deployed document worker.
"""
import datetime as dt
import importlib.metadata
import io
import json

from scripts import ondes_mail_spreadsheet_office_audit as office
from scripts import ondes_mail_spreadsheet_preflight as preflight
from scripts import ondes_mail_spreadsheet_capacity_audit as capacity

VERSION="0.10.0"
EXPECTED_CASES=12
MAX_ROW=250
MAX_COLUMN=64


def dependency():
    try:
        return ("reference" if importlib.metadata.version("python-calamine")==VERSION
                else "unsupported")
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"
    except Exception:
        return "held"


def fixtures():
    for name,mode,data,claims,proofs in preflight.fixtures():
        _,kind,app,purpose=mode.split(":")
        if kind=="csv" or purpose!="discovery":
            continue
        scenario="trimestre" if name.startswith(("native_xlsx_","native_ods_")) else "annee"
        yield name,kind,app,scenario,data,claims,proofs


def read_candidate(data):
    # This candidate receives only the fixed fixture bytes after the
    # established strict reader and physical-reference checks succeeded.
    from python_calamine import CalamineWorkbook
    book=CalamineWorkbook.from_filelike(io.BytesIO(data))
    try:
        if len(book.sheet_names)!=1:
            raise ValueError("candidate_sheet_count")
        sheet=book.get_sheet_by_index(0)
        if (sheet.start!=(0,0) or sheet.end is None or
                not 0<=sheet.end[0]<MAX_ROW or not 0<=sheet.end[1]<MAX_COLUMN):
            raise ValueError("candidate_geometry")
        rows=sheet.to_python(skip_empty_area=False)
        if (len(rows)!=sheet.end[0]+1 or
                any(len(row)!=sheet.end[1]+1 for row in rows)):
            raise ValueError("candidate_geometry")
        return rows
    finally:
        book.close()


def normalize(value):
    # This narrow audit covers dense reference programmes with textual
    # fields and genuine date cells. No generic coercion, trimming, or
    # loss of a time component is allowed.
    if type(value) is str:
        return ("text",value)
    if type(value) is dt.date:
        return ("date",value.isoformat())
    if (type(value) is dt.datetime and value.tzinfo is None and
            value.time()==dt.time(0)):
        return ("date",value.date().isoformat())
    raise ValueError("candidate_cell_type")


def check_case(name,kind,app,scenario,data,claims,proofs):
    base={"case":name,"format":kind,"app":app,"scenario":scenario,
          "status":"held","reason":None,"cells":0,"claims":0,"fieldProofs":0}
    stage="reference"
    try:
        reference=office.SCENARIOS[scenario][app]
        typed=capacity.READERS[kind](data)
        if (typed.get("classification")!="private_typed_cell_research" or
                typed.get("publicationAllowed") is not False or len(typed["sheets"])!=1):
            return {**base,"reason":"reference_held"}
        cells=typed["sheets"][0]["cells"]
        if ([(c["row"],c["column"],c["value"]) for c in cells]!=[
                (i,j,v) for i,row in enumerate(reference,1) for j,v in enumerate(row,1)]
                or any(c["kind"] not in {"text","date"} for c in cells)):
            return {**base,"reason":"reference_mismatch"}
        parity=office.compare(data,kind,app,scenario=scenario)
        if (parity["status"]!="matched" or parity["publicationAllowed"] is not False or
                (parity["claims"],parity["fieldProofs"])!=(claims,proofs)):
            return {**base,"reason":"reference_mismatch"}
        stage="candidate"
        rows=read_candidate(data)
        if (len(rows)!=len(reference) or
                any(len(row)!=len(expected) for row,expected in zip(rows,reference))):
            return {**base,"reason":"candidate_geometry"}
        actual=[(i,j,*normalize(v)) for i,row in enumerate(rows,1)
                for j,v in enumerate(row,1)]
        expected=[(c["row"],c["column"],c["kind"],c["value"]) for c in cells]
        if actual!=expected:
            return {**base,"reason":"candidate_cell_mismatch"}
        return {**base,"status":"matched","cells":len(cells),"claims":claims,
                "fieldProofs":proofs}
    except Exception:
        return {**base,"reason":stage+"_held"}


def run():
    report={"schema":"ondes.mail.calamine.fixture-audit.v1","candidateVersion":VERSION,
            "dependency":"held","status":"blocked","expectedCases":EXPECTED_CASES,
            "matched":0,"cases":[],"syntheticOnly":True,"sandboxCertified":False,
            "productionReady":False,"publicationAllowed":False,"productionWrites":0}
    report["dependency"]=dependency()
    if report["dependency"]!="reference":
        return report
    try:
        cases=list(fixtures())
        if len(cases)!=EXPECTED_CASES or len({c[0] for c in cases})!=EXPECTED_CASES:
            return report
        report["cases"]=[check_case(*case) for case in cases]
        report["matched"]=sum(c["status"]=="matched" for c in report["cases"])
        if report["matched"]==EXPECTED_CASES:
            report["status"]="matched"
    except Exception:
        pass
    return report


def main():
    report=run()
    print(json.dumps(report,sort_keys=True))
    return int(report["status"]!="matched")


if __name__=="__main__":
    raise SystemExit(main())
