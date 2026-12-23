import struct
import unittest
from unittest.mock import patch

from scripts import ondes_mail_xls_cells as xls
from scripts import ondes_mail_xlsx_cells as limits
from scripts import ondes_mail_spreadsheet_events as events
from tests.test_ondes_mail_xls_cells import book,label,num,xf
from tests.test_ondes_mail_xls_preflight import rec

GO="grossesondes"
HEADER=["Type","Date","Groupe","Salle","Ville"]
A=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]
B=["Concert",None,"Fixture Beta","Salle B","Ville B"]


def merge(*ranges,count=None):
    n=len(ranges) if count is None else count
    return rec(xls.MERGECELLS,struct.pack("<H",n)+
               b"".join(struct.pack("<4H",*v) for v in ranges))


def fixture(rows=None,geometry=None,extra=b"",two=False):
    rows=[HEADER,A,B] if rows is None else rows
    shared=[]
    raw=b""
    for r,values in enumerate(rows):
        for c,value in enumerate(values):
            if value is None:
                continue
            shared.append(value)
            raw+=label(r,c,len(shared)-1)
    suffix=merge((1,2,1,1)) if geometry is None else geometry
    raw+=suffix+extra
    if two:
        return book([raw,raw],shared,total=2*len(shared))
    return book([raw],shared)


class XLSMergeTests(unittest.TestCase):
    def held(self,b,reason=None,raw=False):
        result=xls.read(b) if raw else events.analyze_xls(b,GO)
        self.assertEqual(result["classification"],"quarantined",result)
        self.assertEqual(result["sheets" if raw else "events"],[])
        if reason and raw:
            self.assertEqual(result["quarantineReason"],reason)

    def test_explicit_date_merge_and_source_coordinates(self):
        r=events.analyze_xls(fixture(),GO)
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertEqual([e["date"] for e in r["events"]],["2027-05-01"]*2)
        self.assertEqual(r["fieldProvenance"][1][0]["date"],
                         {"sheetIndex":1,"row":2,"column":2,"targetRow":3,
                          "targetColumn":2,"mergeFirstRow":2,"mergeLastRow":3})
        self.assertFalse(r["publicationAllowed"])

    def test_reader_geometry_without_copied_cell(self):
        r=xls.read(fixture())
        self.assertEqual(r["classification"],"private_typed_cell_research",r["quarantineReason"])
        s=r["sheets"][0]
        self.assertEqual(s["verticalMerges"],[{"column":2,"firstRow":2,"lastRow":3}])
        self.assertFalse(any(c["row"]==3 and c["column"]==2 for c in s["cells"]))

    def test_ordinary_blank_does_not_propagate(self):
        self.held(fixture(geometry=b""))

    def test_geometry_and_overlap(self):
        for ranges in (((1,2,1,2),),((2,1,1,1),),((1,1,1,1),),((1,250,1,1),)):
            self.held(fixture(geometry=merge(*ranges)),"xls_merge_geometry",True)
        self.held(fixture(geometry=merge((1,2,1,1),(2,3,1,1))),
                  "xls_merge_overlap",True)

    def test_count_length_and_duplicate_records(self):
        for suffix in (merge(count=0),merge((1,2,1,1),count=2),
                       rec(xls.MERGECELLS,b"\x01")):
            self.held(fixture(geometry=suffix),"xls_merge_structure",True)
        self.held(fixture(extra=merge((1,2,1,1))),"xls_merge_duplicate_record",True)

    def test_cells_after_merge_record_held(self):
        self.held(fixture(extra=num(3,0,1)),"xls_merge_record_order",True)

    def test_missing_anchor_and_conflicting_covered_value(self):
        self.held(fixture(rows=[HEADER,[A[0],None,*A[2:]],B]),"xls_merge_anchor",True)
        self.held(fixture(rows=[HEADER,A,[B[0],"2027-05-02",*B[2:]]]),
                  "xls_merge_covered_value",True)

    def test_explicit_blank_before_merge_allowed(self):
        blank=rec(xls.BLANK,struct.pack("<HHH",2,1,1))
        r=events.analyze_xls(fixture(geometry=blank+merge((1,2,1,1))),GO)
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])

    def test_non_context_and_missing_identity(self):
        self.held(fixture(rows=[HEADER,A,["Concert","2027-05-02",None,"Salle B","Ville B"]],
                          geometry=merge((1,2,2,2))))
        self.held(fixture(rows=[HEADER,A,["Concert",None,None,"Salle B","Ville B"]]))

    def test_limit_cumulative_across_sheets(self):
        with patch.object(limits,"MAX_MERGED_COORDINATES",3):
            self.held(fixture(two=True),"xls_merge_limit",True)

    def test_native_date_and_multiple_context_columns(self):
        rows=[HEADER,["Concert",None,"Fixture Alpha","Salle A","Ville A"],
              ["Concert",None,"Fixture Beta","Salle B",None]]
        shared=[]
        raw=b""
        for r,values in enumerate(rows):
            for c,value in enumerate(values):
                if value is not None:
                    shared.append(value)
                    raw+=label(r,c,len(shared)-1)
        raw+=num(1,1,46000,2)+merge((1,2,1,1),(1,2,4,4))
        result=events.analyze_xls(book([raw],shared,styles=xf(parent=True)+xf()+xf(14)),GO)
        self.assertEqual(result["classification"],"structured_research",result["quarantineReason"])
        self.assertEqual(result["events"][1]["date"],"2025-12-09")
        self.assertEqual(result["events"][1]["city"],"Ville A")

    def test_global_merge_not_accepted(self):
        self.held(book([num(0,0,1)],extra=merge((1,2,1,1))),
                  "xls_biff_unknown_record",True)


if __name__=="__main__":
    unittest.main()
