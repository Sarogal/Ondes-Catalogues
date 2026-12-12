"""Explicit office-producer compatibility audit on generated fixtures only.

No input paths, mail, dependency installation, network requests or Publisher.
Optional existing local openpyxl/XlsxWriter/LibreOffice generators are used
only on fixed synthetic rows. The direct reader calls are for these fixtures,
not a real-mail parser or a sandbox certification. No generated files retained.
Run: python -m scripts.ondes_mail_spreadsheet_office_audit
Exit 1 if any producer is missing, any fixture held, or any mismatch.
"""
import argparse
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
# Fixed, entirely fictional schedules. Duplicate rows must preserve both
# source coordinates without generating an extra event. No external input.
PROGRAMMES={
    "grossesondes":(
        ("Type","Date","Groupe","Salle","Ville","Horaire","Tarif"),
        ("Concert","2027-05-01","Fixture Alpha + Fixture Beta","Salle A","Ville A","20h30","15.50 €"),
        ("Concert","2027-05-08","Fixture Alpha","Salle B","Ville B","19h","20 €"),
        ("Concert","2027-05-01","Fixture Alpha + Fixture Beta","Salle A","Ville A","20h30","15.50 €"),
    ),
    "ptitesondes":(
        ("Type","Date","Titre","Lieu","Commune","Horaire","Tranche d'âge","Tarif"),
        ("Sortie","2027-04-04","Conte fictif","Salle A","Ville A","10h","3 à 8 ans","Gratuit"),
        ("Sortie","2027-04-11","Atelier musical fictif","Salle B","Ville B","14h30","À partir de 6 ans","8 €"),
        ("Sortie","2027-04-04","Conte fictif","Salle A","Ville A","10h","3 à 8 ans","Gratuit"),
    ),
}
def quarterly_programmes():
    """Deterministic 20-row synthetic boundary case, no external input."""
    go=[PROGRAMMES["grossesondes"][0]+("Adresse",)]
    po=[PROGRAMMES["ptitesondes"][0]+("Réservation",)]
    venues=("Salle A","Salle B","Salle C")
    towns=("Ville A","Ville B","Ville C")
    artists=("Fixture Alpha + Fixture Beta","Fixture Gamma","Fixture Alpha")
    titles=("Conte fictif","Atelier musical fictif","Spectacle fictif")
    for month in (4,5,6):
        for index,day in enumerate((3,7,11,15,19,23)):
            slot=(index+month)%3
            date=f"2027-{month:02d}-{day:02d}"
            go.append(("Concert",date,artists[slot],venues[slot],towns[slot],
                       ("19h","20h30","21h")[slot],
                       ("15.50 €","20 €","Gratuit")[slot],
                       ("1 rue fictive A","2 rue fictive B","3 rue fictive C")[slot]))
            po.append(("Sortie",date,titles[slot],venues[slot],towns[slot],
                       ("10h","14h30","16h")[slot],
                       ("3 à 8 ans","À partir de 6 ans","2 à 5 ans")[slot],
                       ("Gratuit","8 €","5.50 €")[slot],
                       ("Sans réservation","Conseillée","Obligatoire")[slot]))
    # Exact duplicates of the first and last announcement. Keep their
    # separate physical rows, never invent a second event or merge fields.
    go.extend((go[1],go[18]))
    po.extend((po[1],po[18]))
    return {"grossesondes":tuple(go),"ptitesondes":tuple(po)}


QUARTERLY=quarterly_programmes()
def extended_programmes(quarter_starts):
    """Fixed synthetic quarters with explicit dates in distinct months."""
    result={}
    for app,rows in QUARTERLY.items():
        expanded=[rows[0]]
        for start in quarter_starts:
            for row in rows[1:]:
                month=start+int(row[1][5:7])-4
                expanded.append((row[0],f"2027-{month:02d}-{row[1][8:]}",
                                 *row[2:]))
        result[app]=tuple(expanded)
    return result


SEMESTER=extended_programmes((1,4))
ANNUAL=extended_programmes((1,4,7,10))
SCENARIOS={"reference":FIXTURES,"programme":PROGRAMMES,"trimestre":QUARTERLY,
           "semestre":SEMESTER,"annee":ANNUAL}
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


def compare(data,kind,app,*,scenario="reference"):
    base={"status":"held","stage":"input","reason":None,"claims":0,
          "fieldProofs":0,"publicationAllowed":False}
    stage="input"
    try:
        if (type(scenario) is not str or scenario not in SCENARIOS or
                app not in SCENARIOS[scenario] or type(data) is not bytes or
                not 0<len(data)<=MAX_BYTES):
            return {**base,"reason":"office_fixture_size_or_scope"}
        stage="baseline"
        reference=csv_reader.analyze(csv_bytes(SCENARIOS[scenario][app]),app)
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


def generate(producer,kind,app,directory,*,scenario="reference"):
    rows=SCENARIOS[scenario][app]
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


def audit(*,scenario="reference"):
    if type(scenario) is not str or scenario not in SCENARIOS:
        raise ValueError("office_fixture_scenario")
    results=[]
    for app in SCENARIOS[scenario]:
        for producer,kind in PRODUCERS:
            identity={"app":app,"producer":producer,"format":kind}
            try:
                with tempfile.TemporaryDirectory(prefix="ondes-office-fixture-") as directory:
                    # Preserve the legacy default call contract.
                    if scenario=="reference":
                        data=generate(producer,kind,app,Path(directory))
                    else:
                        data=generate(producer,kind,app,Path(directory),scenario=scenario)
                    result=compare(data,kind,app,scenario=scenario)
            except (ImportError,ModuleNotFoundError):
                result={"status":"unavailable","stage":"generator","reason":"office_generator_unavailable",
                        "claims":0,"fieldProofs":0,"publicationAllowed":False}
            except Exception:
                result={"status":"held","stage":"generator","reason":"office_generator_held",
                        "claims":0,"fieldProofs":0,"publicationAllowed":False}
            results.append({**identity,**result})
    return {"schema":"ondes.mail.office-compatibility.fixture.v1",
            "status":"matched" if all(r["status"]=="matched" for r in results) else "incomplete",
            "cases":results,"scenario":scenario,"simulationOnly":True,"publicationAllowed":False,
            "sandboxCertified":False,"productionWrites":0}


def main():
    parser=argparse.ArgumentParser(description="Fixed synthetic office compatibility audit")
    parser.add_argument("--scenario",choices=tuple(SCENARIOS),default="reference")
    args=parser.parse_args()
    report=audit(scenario=args.scenario)
    print(json.dumps(report,ensure_ascii=True,sort_keys=True))
    return int(report["status"]!="matched")


if __name__=="__main__":
    raise SystemExit(main())
