"""Opt-in native capacity audit of fixed semester/year fixtures.

No installation, external input files, mailbox, catalogue, or publication.
Run only with the already installed reference producers. This tests direct
reader/worker concordance, not process isolation or production eligibility.
"""
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from scripts import ondes_mail_spreadsheet_office_audit as office
from scripts import ondes_mail_spreadsheet_worker as worker

SCENARIOS=("semestre","annee")
VERSIONS={"openpyxl":"3.1.5","xlsxwriter":"3.2.9","libreoffice":"25.2.3.2"}
READERS={"xlsx":office.xlsx.read,"ods":office.ods.read,"xls":office.xls.read}
GO="grossesondes"
PO="ptitesondes"


def producer_status():
    """Only fixed reference-version labels leave this function."""
    status={"stdlib":"reference"}
    for name in ("openpyxl","xlsxwriter"):
        try:
            status[name]=("reference" if importlib.metadata.version(name)==VERSIONS[name]
                          else "unsupported")
        except importlib.metadata.PackageNotFoundError:
            status[name]="unavailable"
        except Exception:
            status[name]="held"
    binary=shutil.which("libreoffice")
    if binary is None:
        status["libreoffice"]="unavailable"
    else:
        try:
            result=subprocess.run([binary,"--version"],stdin=subprocess.DEVNULL,
                                  capture_output=True,timeout=10,check=True,shell=False)
            found=re.match(rb"^LibreOffice ([0-9.]+)(?:\s|$)",result.stdout)
            status["libreoffice"]=("reference" if found and
                found[1].decode("ascii")==VERSIONS["libreoffice"] else "unsupported")
        except Exception:
            status["libreoffice"]="held"
    return status


def case_result(scenario,app,producer,kind):
    return {"scenario":scenario,"app":app,"producer":producer,"format":kind,
            "status":"held","stage":"generator","reason":None,"bytes":0,
            "sha256":None,"claims":0,"fieldProofs":0,"publicationAllowed":False}


def check_case(data,scenario,app,producer,kind):
    base=case_result(scenario,app,producer,kind)
    stage="input"
    try:
        if (scenario not in SCENARIOS or app not in office.SCENARIOS[scenario] or
                (producer,kind) not in office.PRODUCERS or type(data) is not bytes or
                not 0<len(data)<=office.MAX_BYTES):
            return {**base,"stage":stage,"reason":"capacity_input_held"}
        base={**base,"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest()}
        rows=office.SCENARIOS[scenario][app]
        quarters=2 if scenario=="semestre" else 4
        expected=(18*quarters,(180 if app==GO else 200)*quarters)
        stage="parity"
        parity=office.compare(data,kind,app,scenario=scenario)
        if parity["status"]!="matched":
            return {**base,"stage":parity["stage"],"reason":office.reason(parity["reason"])}
        if (parity["claims"],parity["fieldProofs"])!=expected or parity["publicationAllowed"] is not False:
            return {**base,"stage":stage,"reason":"capacity_count_mismatch"}
        if kind!="csv":
            stage="physical_cells"
            typed=READERS[kind](data)
            if (typed.get("classification")!="private_typed_cell_research" or
                    typed.get("publicationAllowed") is not False or len(typed["sheets"])!=1):
                return {**base,"stage":stage,"reason":"capacity_typed_held"}
            cells=typed["sheets"][0]["cells"]
            if [(c["row"],c["column"],c["value"]) for c in cells]!=[
                    (i,j,v) for i,row in enumerate(rows,1) for j,v in enumerate(row,1)]:
                return {**base,"stage":stage,"reason":"capacity_cell_mismatch"}
            stage="native_dates"
            expected_dates=([(i,2,row[1]) for i,row in enumerate(rows[1:],2)]
                            if producer=="libreoffice" else [])
            if [(c["row"],c["column"],c["value"]) for c in cells
                    if c["kind"]=="date"]!=expected_dates:
                return {**base,"stage":stage,"reason":"capacity_date_mismatch"}
        stage="worker"
        mode="spreadsheet:"+kind+":"+app+":discovery"
        raw=worker.encode(worker.research(mode,data))
        report=worker.validate(raw,mode,data)
        if (report["status"]!="review" or (report["claims"],report["fieldProofs"])!=expected or
                report["publicationAllowed"] is not False or report["mutationAllowed"] is not False or
                report["senderAuthenticated"] is not False or report["publicUseVerified"] is not False):
            return {**base,"stage":stage,"reason":"capacity_worker_held"}
        stage="scope"
        other=PO if app==GO else GO
        wrong_mode="spreadsheet:"+kind+":"+other+":discovery"
        wrong=worker.validate(worker.encode(worker.research(wrong_mode,data)),wrong_mode,data)
        if (wrong["status"]!="held" or wrong["claims"]!=0 or wrong["fieldProofs"]!=0 or
                wrong["extractionDigest"] is not None or wrong["publicationAllowed"] is not False):
            return {**base,"stage":stage,"reason":"capacity_scope_held"}
        return {**base,"status":"matched","stage":"complete","claims":expected[0],
                "fieldProofs":expected[1]}
    except Exception:
        return {**base,"stage":stage,"reason":"capacity_audit_held"}


def run():
    statuses=producer_status()
    results=[]
    for scenario in SCENARIOS:
        for app in office.SCENARIOS[scenario]:
            for producer,kind in office.PRODUCERS:
                base=case_result(scenario,app,producer,kind)
                state=statuses[producer]
                if state!="reference":
                    results.append({**base,"status":state,
                                    "reason":"capacity_producer_"+state})
                    continue
                try:
                    with tempfile.TemporaryDirectory(prefix="ondes-capacity-native-") as directory:
                        data=office.generate(producer,kind,app,Path(directory),scenario=scenario)
                        results.append(check_case(data,scenario,app,producer,kind))
                except (ImportError,ModuleNotFoundError):
                    results.append({**base,"status":"unavailable","reason":"capacity_producer_unavailable"})
                except Exception:
                    results.append({**base,"reason":"capacity_generator_held"})
    complete=sum(r["status"]=="matched" for r in results)
    native=sum(r["status"]=="matched" and r["format"]!="csv" for r in results)
    return {"schema":"ondes.mail.office.capacity.fixture.v1",
            "status":"matched" if complete==24 else "incomplete",
            "matched":complete,"nativeMatched":native,"nativeTotal":20,
            "referenceVersions":dict(VERSIONS),"producers":statuses,"cases":results,
            "simulationOnly":True,"sandboxCertified":False,
            "publicationAllowed":False,"productionWrites":0}


def main():
    report=run()
    print(json.dumps(report,ensure_ascii=True,sort_keys=True))
    return int(report["status"]!="matched")


if __name__=="__main__":
    raise SystemExit(main())
