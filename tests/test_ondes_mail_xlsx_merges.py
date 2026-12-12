import unittest

from scripts import ondes_mail_xlsx_cells as raw
from scripts import ondes_mail_xlsx_typed as typed
from scripts import ondes_mail_spreadsheet_events as events
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_spreadsheet_events import row,sheet
from tests.test_ondes_mail_xlsx_typed import styled,xf,num

GO="grossesondes"
HEADER=["Type","Date","Groupe","Salle","Ville"]
A=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]
B=["Concert",None,"Fixture Beta","Salle B","Ville B"]


def merges(*refs,count=None):
    n=len(refs) if count is None else count
    return f'<mergeCells count="{n}">'+''.join(f'<mergeCell ref="{ref}"/>' for ref in refs)+"</mergeCells>"


def body(*rows,refs=("B2:B3",)):
    return sheet(*rows)+merges(*refs)


class XLSXMergeTests(unittest.TestCase):
    def get(self,source):
        r=events.analyze_xlsx(fixture(sheet1=source),GO)
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertFalse(r["publicationAllowed"])
        return r

    def held(self,source,reason=None,reader=None):
        reader=reader or (lambda b: events.analyze_xlsx(b,GO))
        r=reader(fixture(sheet1=source))
        self.assertEqual(r["classification"],"quarantined",r)
        self.assertEqual(r.get("events",r.get("sheets")),[])
        if reason:
            self.assertEqual(r["quarantineReason"],reason)

    def test_explicit_date_with_anchor_proof(self):
        src=body(row(1,HEADER),row(2,A),row(3,B))
        result=self.get(src)
        self.assertEqual([e["date"] for e in result["events"]],["2027-05-01"]*2)
        self.assertEqual(result["fieldProvenance"][1][0]["date"],
                         {"sheetIndex":1,"row":2,"column":2,"targetRow":3,
                          "targetColumn":2,"mergeFirstRow":2,"mergeLastRow":3})
        self.assertEqual(result["fieldProvenance"][0][0]["date"],
                         {"sheetIndex":1,"row":2,"column":2})

    def test_raw_and_typed_preserve_geometry_no_fill(self):
        src=fixture(sheet1=body(row(1,HEADER),row(2,A),row(3,B)))
        for reader in (raw.read,typed.read):
            r=reader(src)
            sh=r["sheets"][0]
            self.assertEqual(sh["verticalMerges"],[{"column":2,"firstRow":2,"lastRow":3}])
            self.assertFalse(any(c["row"]==3 and c["column"]==2 for c in sh["cells"]))

    def test_native_date(self):
        data=row(2,["Concert",None,"Fixture Alpha","Salle A","Ville A"])
        data=data.replace("</is></c>","</is></c>"+num("B2",46000,1),1)
        r=events.analyze_xlsx(styled(body(row(1,HEADER),data,row(3,B)),[xf(0),xf(14)]),GO)
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertEqual(r["events"][1]["date"],"2025-12-09")

    def test_no_merge_no_inheritance(self):
        self.held(sheet(row(1,HEADER),row(2,A),row(3,B)),"incomplete_block")

    def test_non_context_fields_never_propagate(self):
        h=HEADER+["Tarif"]
        a=A+["15 €"]
        b=["Concert","2027-05-02",None,"Salle B","Ville B",None]
        for ref in ("C2:C3","F2:F3","A2:A3"):
            values=b if ref!="A2:A3" else [None]+b[1:]
            self.held(body(row(1,h),row(2,a),row(3,values),refs=(ref,)))

    def test_no_empty_event_rows_or_identity_inheritance(self):
        self.held(body(row(1,HEADER),row(2,A),row(4,B),refs=("B2:B4",)),
                  "spreadsheet_merge_missing_identity")
        self.held(body(row(1,HEADER),row(2,A),row(3,["Concert",None,None,"Salle B","Ville B"])),
                  "spreadsheet_merge_missing_identity")

    def test_header_and_caption_merges_not_events(self):
        self.held(body(row(1,HEADER),row(2,[A[0],None,*A[2:]]),
                       refs=("B1:B2",)),"spreadsheet_merge_field")

    def test_horizontal_reversed_out_of_bounds(self):
        for ref in ("B2:C2","B3:B2","B2:B2","B2:B251","B2:$B$3","B2"):
            self.held(body(row(1,HEADER),row(2,A),row(3,B),refs=(ref,)),reader=raw.read)

    def test_overlap_count_and_missing_anchor(self):
        self.held(body(row(1,HEADER),row(2,A),row(3,B),row(4,B),refs=("B2:B3","B3:B4")),
                  "xlsx_merge_overlap",raw.read)
        self.held(sheet(row(1,HEADER),row(2,A),row(3,B))+merges("B2:B3",count=2),
                  "xlsx_merge_structure",raw.read)
        self.held(body(row(1,HEADER),row(2,B),row(3,B)),"xlsx_merge_anchor",raw.read)

    def test_covered_cell_conflict_and_blank(self):
        self.held(body(row(1,HEADER),row(2,A),row(3,[B[0],"2027-05-02",*B[2:]])),
                  "xlsx_merge_covered_value",raw.read)
        b=row(3,B).replace("</is></c>","</is></c><c r=\"B3\"/>",1)
        self.get(body(row(1,HEADER),row(2,A),b))

    def test_venue_and_city_merge(self):
        b=["Concert","2027-05-02","Fixture Beta",None,None]
        r=self.get(body(row(1,HEADER),row(2,A),row(3,b),refs=("D2:D3","E2:E3")))
        self.assertEqual(r["events"][1]["venue"],"Salle A")
        self.assertEqual(r["events"][1]["city"],"Ville A")

    def test_limits_and_all_or_nothing(self):
        self.held(body(row(1,HEADER),row(2,A),row(3,B),refs=("B2:B35",)),
                  "xlsx_merge_limit",raw.read)
        good=body(row(1,HEADER),row(2,A),row(3,B))
        bad=body(row(1,HEADER),row(2,A),row(3,B),refs=("B2:B4",))
        result=events.analyze_xlsx(fixture(sheet1=good,sheet2=bad),GO)
        self.assertEqual(result["events"],[])
        self.assertEqual(result["fieldProvenance"],[])


if __name__=="__main__":
    unittest.main()
