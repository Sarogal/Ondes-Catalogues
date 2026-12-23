"""Opt-in real Linux spreadsheet sandbox rehearsal on fixed fixtures only.

Run from repository root: python3 -m scripts.ondes_mail_spreadsheet_preflight
Requires the complete trusted checkout including tests and the existing
Bubblewrap runtime. No installations, external files, mail, or Publisher.
Never substitute direct research for a failed sandbox launch. A pass is
necessary evidence on this host, not production or parser certification.
"""
import json
import os
from pathlib import Path
import sys

from scripts import ondes_mail_documents as docs
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_spreadsheet_office_audit as office


def host_ready():
    return (sys.platform=="linux" and os.geteuid()!=0 and
            Path("/usr/bin/bwrap").is_file() and os.access("/usr/bin/bwrap",os.X_OK))


def fixtures():
    # Trusted repository fixtures only. These imports deliberately remain
    # outside the deployed sandbox and its read-only module allowlist.
    from tests.test_ondes_mail_workbook_changes import xlsx,ods
    from tests.test_ondes_mail_spreadsheet_capacity import compact_xls
    from tests.test_ondes_mail_native_capacity_libreoffice_xls import NativeXLSCapacityTests
    from tests.test_ondes_mail_native_quarterly_libreoffice_xlsx import NativeQuarterlyLibreOfficeTests
    from tests.test_ondes_mail_native_ods_programme import NativeODSQuarterlyFrozenTests
    formats={"csv":lambda *rows:office.csv_bytes(rows),"xlsx":xlsx,
             "ods":ods,"xls":compact_xls}
    for app,rows in office.ANNUAL.items():
        go=app=="grossesondes"
        change_rows=(("Type","Statut","Date initiale","Groupe" if go else "Titre",
                      "Salle","Ville","Nouvelle date"),
                     ("Concert" if go else "Sortie","Reporté","2027-05-01",
                      "Fixture Alpha" if go else "Conte fictif","Salle A","Ville A","2027-06-01"),
                     ("Concert" if go else "Sortie","Reporté","2027-05-02",
                      "Fixture Alpha" if go else "Conte fictif","Salle A","Ville A","2027-06-02"))
        for kind,make in formats.items():
            prefix="spreadsheet:"+kind+":"+app+":"
            yield ("annual_"+kind+"_"+app,prefix+"discovery",make(*rows),
                   72,720 if go else 800)
            yield ("changes_"+kind+"_"+app,prefix+"changes",make(*change_rows),2,14)
    # Authentic immutable archives; the archive helpers verify their
    # original bytes against the fixed fixture digests.
    for app,data,_,proofs in NativeQuarterlyLibreOfficeTests().archives():
        yield ("native_xlsx_"+app,"spreadsheet:xlsx:"+app+":discovery",data,18,proofs)
    for app,data,proofs in NativeODSQuarterlyFrozenTests().archives():
        yield ("native_ods_"+app,"spreadsheet:ods:"+app+":discovery",data,18,proofs)
    for scenario,app,data,_,_,_ in NativeXLSCapacityTests().archives():
        if scenario=="annee":
            yield ("native_xls_"+app,"spreadsheet:xls:"+app+":discovery",data,
                   72,720 if app=="grossesondes" else 800)


def exact(mode,data,expected):
    # The reference reader runs only on our fixed synthetic fixture bytes
    # and only after a real worker response has been validated.
    raw=docs.sandbox_output(mode,data)
    result=worker.validate(raw,mode,data)
    reference=worker.research(mode,data)
    return (result==reference and raw==worker.encode(reference) and
            (result["status"],result["claims"],result["fieldProofs"])==expected and
            (result["extractionDigest"] is not None)==(expected[0]=="review"))


def run_case(mode,data,claims,proofs,*,extra):
    result={}
    positive=("review",claims,proofs)
    held=("held",0,0)
    _,kind,app,purpose=mode.split(":")
    other="ptitesondes" if app=="grossesondes" else "grossesondes"
    reverse="changes" if purpose=="discovery" else "discovery"
    checks={"exact":lambda:exact(mode,data,positive),
            "repeat":lambda:exact(mode,data,positive)}
    if extra:
        checks.update({"wrongApplication":lambda:exact(
            "spreadsheet:"+kind+":"+other+":"+purpose,data,held),
            "wrongPurpose":lambda:exact("spreadsheet:"+kind+":"+app+":"+reverse,data,held),
            "malformed":lambda:exact(mode,b"invalid synthetic fixture",held)})
    for name,check in checks.items():
        try:
            result[name]=check() is True
        except Exception:
            result[name]=False
    return result


def run():
    report={"schema":"ondes.mail.spreadsheet.native-preflight.v1",
            "status":"blocked","syntheticOnly":True,"productionReady":False,
            "publicationAllowed":False,"productionWrites":0,
            "hostCompatible":False,"isolationProbePassed":False,
            "expectedModes":16,"passedModes":0,"expectedNativeCases":6,
            "passedNativeCases":0,"checks":{}}
    try:
        report["hostCompatible"]=host_ready() is True
        if not report["hostCompatible"]:
            return report
        report["isolationProbePassed"]=docs.isolation_probe() is True
    except Exception:
        return report
    if not report["isolationProbePassed"]:
        return report
    modes=set()
    native=0
    try:
        cases=list(fixtures())
        mode_cases=[c for c in cases if not c[0].startswith("native_")]
        native_cases=[c for c in cases if c[0].startswith("native_")]
        if (len(cases)!=22 or len(mode_cases)!=16 or
                {c[1] for c in mode_cases}!=worker.MODES or len(native_cases)!=6 or
                len({c[0] for c in cases})!=22):
            return report
        for name,mode,data,claims,proofs in cases:
            is_native=name.startswith("native_")
            checks=run_case(mode,data,claims,proofs,extra=not is_native)
            report["checks"][name]=checks
            if all(checks.values()):
                if is_native:
                    native+=1
                else:
                    modes.add(mode)
        report["passedModes"]=len(modes)
        report["passedNativeCases"]=native
        if modes==worker.MODES and native==6:
            report["status"]="passed"
    except Exception:
        # No exception messages, paths, input bytes, or digests in report.
        pass
    return report


def main():
    report=run()
    print(json.dumps(report,sort_keys=True))
    return int(report["status"]!="passed")


if __name__=="__main__":
    raise SystemExit(main())
