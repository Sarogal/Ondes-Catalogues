"""Opt-in geometry audit of Calamine on immutable synthetic fixture recipes.

Only compares occupied textual coordinates and sheet order. Empty slots,
explicit blank records and merged-range topology are NOT attested by
Calamine's value grid. ONDES remains the sole structural/provenance gate.
No mail input, install, network, or deployed worker dependency.
"""
import io
import json

from scripts import ondes_mail_calamine_audit as candidate
from scripts import ondes_mail_spreadsheet_capacity_audit as capacity

MAX_SHEETS=12
EXPECTED_CASES=7


def fixtures():
    from tests.test_ondes_mail_xlsx_cells import fixture
    from tests.test_ondes_mail_spreadsheet_events import row,sheet
    from tests.test_ondes_mail_ods_cells import package,cell,row as orow,sheet as osheet
    from tests.test_ondes_mail_xls_cells import book,label
    first="Fixture Alpha"
    second="Fixture Beta"
    # Expected coordinates are independent of both readers.
    sparse=[(1,2,3,first),(1,4,5,second)]
    multi=[(1,1,1,first),(2,1,1,second)]
    yield ("xlsx_sparse","xlsx",fixture(sheet1=sheet(
        row(2,[None,None,first]),row(4,[None,None,None,None,second]))),1,sparse)
    blank="<table:table-cell/>"
    yield ("ods_sparse","ods",package(osheet(
        orow(blank),orow(blank,blank,cell(first)),orow(blank),
        orow(blank,blank,blank,blank,cell(second)))),1,sparse)
    yield ("xls_sparse","xls",book([label(1,2,0)+label(3,4,1)],
                                   [first,second]),1,sparse)
    # fixture() declares sheet2 before sheet1 in workbook.xml; do not
    # infer sheet order from physical ZIP member names.
    yield ("xlsx_multisheet","xlsx",fixture(sheet1=sheet(row(1,[first])),
            sheet2=sheet(row(1,[second]))),2,[(1,1,1,second),(2,1,1,first)])
    yield ("ods_multisheet","ods",package(osheet(orow(cell(first)),name="First")+
            osheet(orow(cell(second)),name="Second")),2,multi)
    yield ("xls_multisheet","xls",book([label(0,0,0),label(0,0,1)],
                                      [first,second]),2,multi)
    # Compare anchors, never infer values for merged targets.
    yield ("xlsx_merge_anchor","xlsx",fixture(sheet1=sheet(
        row(1,[first,second]),row(2,[None,"Fixture Gamma"]))+
        '<mergeCells count="1"><mergeCell ref="A1:A2"/></mergeCells>'),1,
        [(1,1,1,first),(1,1,2,second),(1,2,2,"Fixture Gamma")])


def read_grid(data):
    from python_calamine import CalamineWorkbook
    book=CalamineWorkbook.from_filelike(io.BytesIO(data))
    try:
        count=len(book.sheet_names)
        if not 1<=count<=MAX_SHEETS:
            raise ValueError("candidate_sheet_count")
        occupied=[]
        for i in range(count):
            sheet=book.get_sheet_by_index(i)
            start,end=sheet.start,sheet.end
            if (start is None or end is None or
                    not 0<=start[0]<=end[0]<candidate.MAX_ROW or
                    not 0<=start[1]<=end[1]<candidate.MAX_COLUMN):
                raise ValueError("candidate_geometry")
            rows=sheet.to_python(skip_empty_area=False)
            if (len(rows)!=end[0]+1 or
                    any(len(row)!=end[1]+1 for row in rows)):
                raise ValueError("candidate_geometry")
            for r,row in enumerate(rows,1):
                for c,value in enumerate(row,1):
                    if value is None or (type(value) is str and value==""):
                        continue
                    kind,normalized=candidate.normalize(value)
                    if kind!="text":
                        raise ValueError("candidate_type")
                    occupied.append((i+1,r,c,normalized))
        return count,occupied
    finally:
        book.close()


def check_case(name,kind,data,count,expected):
    base={"case":name,"format":kind,"status":"held","reason":None,
          "sheets":0,"occupiedCells":0}
    stage="reference"
    try:
        typed=capacity.READERS[kind](data)
        if (typed.get("classification")!="private_typed_cell_research" or
                typed.get("publicationAllowed") is not False or
                len(typed["sheets"])!=count):
            return {**base,"reason":"reference_held"}
        actual=[]
        for index,sheet in enumerate(typed["sheets"],1):
            if sheet["sheetIndex"]!=index:
                return {**base,"reason":"reference_mismatch"}
            for cell in sheet["cells"]:
                if cell["kind"]=="blank":
                    continue
                if cell["kind"]!="text" or not cell["value"]:
                    return {**base,"reason":"reference_mismatch"}
                actual.append((index,cell["row"],cell["column"],cell["value"]))
        if actual!=expected:
            return {**base,"reason":"reference_mismatch"}
        if name=="xlsx_merge_anchor" and not typed["sheets"][0].get("verticalMerges"):
            return {**base,"reason":"reference_merge_missing"}
        stage="candidate"
        if read_grid(data)!=(count,expected):
            return {**base,"reason":"candidate_geometry_mismatch"}
        return {**base,"status":"matched","sheets":count,"occupiedCells":len(expected)}
    except Exception:
        return {**base,"reason":stage+"_held"}


def run():
    report={"schema":"ondes.mail.calamine.geometry-audit.v1","status":"blocked",
            "candidateVersion":candidate.VERSION,"dependency":candidate.dependency(),
            "expectedCases":EXPECTED_CASES,"matched":0,"cases":[],
            "syntheticOnly":True,"blankRecordIdentityVerified":False,
            "mergeTopologyVerifiedByCandidate":False,"sandboxCertified":False,
            "productionReady":False,"publicationAllowed":False,"productionWrites":0}
    if report["dependency"]!="reference":
        return report
    try:
        cases=list(fixtures())
        if len(cases)!=EXPECTED_CASES or len({c[0] for c in cases})!=EXPECTED_CASES:
            return report
        report["cases"]=[check_case(*c) for c in cases]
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
