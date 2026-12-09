"""Explicit office-producer compatibility audit on generated fixtures only.

No input paths, mail, dependency installation, network requests or Publisher.
Optional existing local openpyxl/XlsxWriter/LibreOffice generators are used
only on fixed synthetic rows. The direct reader calls are for these fixtures,
not a real-mail parser or a sandbox certification. No generated files retained.
Run: python -m scripts.ondes_mail_spreadsheet_office_audit
Exit 1 if any producer is missing, any fixture held, or any mismatch.
"""
import csv
import importlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from scripts import ondes_mail_csv_research as csv_reader
from scripts import ondes_mail_spreadsheet_events as events
from scripts import ondes_mail_spreadsheet_zip as zip_gate
from scripts import ondes_mail_spreadsheet_xml as xml_gate
from scripts import ondes_mail_xls_cfb as cfb
from scripts import ondes_mail_xls_preflight as biff
from scripts import ondes_mail_xlsx_typed as xlsx
from scripts import ondes_mail_ods_cells as ods
from scripts import ondes_mail_xls_cells as xls

FIXTURES={
    "grossesondes":(("Type","Date","Groupe","Salle","Ville"),
                    ("Concert","2027-05-01","Fixture Alpha","Salle A","Ville A")),
    "ptitesondes":(("Type","Date","Titre","Lieu","Commune","Horaire","Tranche d'âge"),
                   ("Sortie","2027-04-04","Conte fictif","Salle A","Ville A","10h","3 à 8 ans")),
}
PRODUCERS=(("stdlib","csv"),("openpyxl","xlsx"),("xlsxwriter","xlsx"),
           ("libreoffice","xlsx"),("libreoffice","ods"),("libreoffice","xls"))
MAX_BYTES=384_000


def csv_bytes(rows):
    out=io.StringIO(newline="")
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8")


def reason(value):
    # No exception text, paths or filenames in aggregate reports.
    return value if type(value) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,80}",value) else "office_audit_held"


def compare(data,kind,app):
    base={"status":"held","stage":"input","reason":None,"claims":0,
          "fieldProofs":0,"publicationAllowed":False}
    stage="input"
    try:
        if app not in FIXTURES or type(data) is not bytes or not 0<len(data)<=MAX_BYTES:
            return {**base,"reason":"office_fixture_size_or_scope"}
        stage="baseline"
        reference=csv_reader.analyze(csv_bytes(FIXTURES[app]),app)
        if reference["classification"]!="structured_research":
            return {**base,"stage":stage,"reason":"office_baseline_held"}
        if kind in {"xlsx","ods"}:
            stage="zip"
            zip_gate.preflight(data,kind)
            stage="xml"
            xml_gate.preflight(data,kind)
        elif kind=="xls":
            stage="cfb"
            stream,_=cfb.workbook_bytes(data)
            stage="biff"
            biff.stream_preflight(stream)
        elif kind!="csv":
            return {**base,"reason":"office_fixture_format"}
        stage="typed_cells"
        if kind=="csv":
            actual=csv_reader.analyze(data,app)
        else:
            reader={"xlsx":xlsx.read,"ods":ods.read,"xls":xls.read}[kind]
            typed=reader(data)
            if typed["classification"]!="private_typed_cell_research":
                return {**base,"stage":stage,"reason":reason(typed.get("quarantineReason"))}
            stage="event_fields"
            actual=events.analyze_typed(typed,app)
        if actual["classification"]!="structured_research":
            return {**base,"stage":stage,"reason":reason(actual.get("quarantineReason"))}
        stage="parity"
        if (actual["events"]!=reference["events"] or
                actual["fieldProvenance"]!=reference["fieldProvenance"] or
                actual["publicationAllowed"] is not False):
            return {**base,"stage":stage,"reason":"office_fixture_parity_mismatch"}
        return {**base,"status":"matched","stage":stage,"claims":len(actual["events"]),
                "fieldProofs":sum(len(o) for group in actual["fieldProvenance"] for o in group)}
    except (zip_gate.Held,xml_gate.Held,biff.Held) as exc:
        return {**base,"stage":stage,"reason":reason(str(exc))}
    except Exception:
        return {**base,"stage":stage,"reason":"office_audit_held"}


def generate(producer,kind,app,directory):
    rows=FIXTURES[app]
    if producer=="stdlib" and kind=="csv":
        return csv_bytes(rows)
    target=directory/("programme."+kind)
    if producer=="openpyxl" and kind=="xlsx":
        module=importlib.import_module("openpyxl")
        book=module.Workbook()
        for row in rows:
            book.active.append(row)
        book.save(target)
        book.close()
    elif producer=="xlsxwriter" and kind=="xlsx":
        module=importlib.import_module("xlsxwriter")
        with module.Workbook(str(target)) as book:
            sheet=book.add_worksheet()
            for index,row in enumerate(rows):
                sheet.write_row(index,0,row)
    elif producer=="libreoffice" and kind in {"xlsx","ods","xls"}:
        binary=shutil.which("libreoffice")
        if binary is None:
            raise ModuleNotFoundError("libreoffice")
        source=directory/"programme.csv"
        source.write_bytes(csv_bytes(rows))
        # Fixed source and destination, fresh isolated user profile. This
        # launches the generator only on our own static CSV, never mail.
        result=subprocess.run([binary,"-env:UserInstallation="+(directory/"profile").as_uri(),
                               "--headless","--convert-to",kind,"--outdir",str(directory),str(source)],
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,timeout=60,check=False,shell=False)
        if result.returncode!=0:
            raise ValueError("office_generator_held")
    else:
        raise ValueError("office_generator_held")
    if not target.is_file() or not 0<target.stat().st_size<=MAX_BYTES:
        raise ValueError("office_generator_held")
    with target.open("rb") as handle:
        return handle.read(MAX_BYTES+1)


def audit():
    results=[]
    for app in FIXTURES:
        for producer,kind in PRODUCERS:
            identity={"app":app,"producer":producer,"format":kind}
            try:
                with tempfile.TemporaryDirectory(prefix="ondes-office-fixture-") as directory:
                    data=generate(producer,kind,app,Path(directory))
                    result=compare(data,kind,app)
            except (ImportError,ModuleNotFoundError):
                result={"status":"unavailable","stage":"generator","reason":"office_generator_unavailable",
                        "claims":0,"fieldProofs":0,"publicationAllowed":False}
            except Exception:
                result={"status":"held","stage":"generator","reason":"office_generator_held",
                        "claims":0,"fieldProofs":0,"publicationAllowed":False}
            results.append({**identity,**result})
    return {"schema":"ondes.mail.office-compatibility.fixture.v1",
            "status":"matched" if all(r["status"]=="matched" for r in results) else "incomplete",
            "cases":results,"simulationOnly":True,"publicationAllowed":False,
            "sandboxCertified":False,"productionWrites":0}


def main():
    report=audit()
    print(json.dumps(report,ensure_ascii=True,sort_keys=True))
    return int(report["status"]!="matched")


if __name__=="__main__":
    raise SystemExit(main())
