import unittest

from scripts import ondes_mail_ods_cells as ods
from scripts import ondes_mail_spreadsheet_events as events
from tests.test_ondes_mail_ods_cells import package,cell,row,sheet

GO="grossesondes"
HEADER=row(*map(cell,["Type","Date","Groupe","Salle","Ville"]))
COVER='<table:covered-table-cell/>'

def anchor(value="2027-05-01",height=2):
    return cell(value).replace("<table:table-cell ","<table:table-cell table:number-rows-spanned=\""+str(height)+"\" ")

def first(a=None):
    return row(cell("Concert"),anchor() if a is None else a,cell("Fixture Alpha"),cell("Salle A"),cell("Ville A"))

def second(c=COVER):
    return row(cell("Concert"),c,cell("Fixture Beta"),cell("Salle B"),cell("Ville B"))


class ODSMergeTests(unittest.TestCase):
    def get(self,*rows):
        result=events.analyze_ods(package(sheet(*rows)),GO)
        self.assertEqual(result["classification"],"structured_research",result["quarantineReason"])
        self.assertFalse(result["publicationAllowed"])
        return result

    def held(self,*rows):
        result=events.analyze_ods(package(sheet(*rows)),GO)
        self.assertEqual(result["classification"],"quarantined")
        self.assertEqual(result["events"],[])
        self.assertEqual(result["fieldProvenance"],[])

    def test_explicit_vertical_merge_with_provenance(self):
        r=self.get(HEADER,first(),second())
        self.assertEqual([e["date"] for e in r["events"]],["2027-05-01"]*2)
        self.assertEqual(r["fieldProvenance"][1][0]["date"],
                         {"sheetIndex":1,"row":2,"column":2,"targetRow":3,
                          "targetColumn":2,"mergeFirstRow":2,"mergeLastRow":3})

    def test_reader_preserves_geometry_only(self):
        r=ods.read(package(sheet(HEADER,first(),second())))
        self.assertEqual(r["classification"],"private_typed_cell_research")
        s=r["sheets"][0]
        self.assertEqual(s["verticalMerges"],[{"column":2,"firstRow":2,"lastRow":3}])
        self.assertFalse(any(c["row"]==3 and c["column"]==2 for c in s["cells"]))

    def test_missing_covered_cell(self):
        self.held(HEADER,first(),second("<table:table-cell/>"))
        self.held(HEADER,first())

    def test_covered_payload_or_attribute(self):
        for c in ('<table:covered-table-cell office:value-type="string"><text:p>Hidden</text:p></table:covered-table-cell>',
                  '<table:covered-table-cell table:number-columns-repeated="2"/>',
                  '<table:covered-table-cell>Hidden</table:covered-table-cell>'):
            self.held(HEADER,first(),second(c))

    def test_orphan_and_conflicting_value(self):
        self.held(HEADER,first(cell("2027-05-01")),second())
        self.held(HEADER,first(),second(cell("2027-05-02")))

    def test_height_limit_and_horizontal(self):
        self.held(HEADER,first(anchor(height=33)),second())
        self.held(HEADER,first(anchor(height=1)),second())
        self.held(HEADER,first(anchor().replace("number-rows-spanned","number-columns-spanned")),second())

    def test_identity_required(self):
        self.held(HEADER,first(),row(cell("Concert"),COVER,"<table:table-cell/>",cell("Salle B"),cell("Ville B")))

    def test_artist_not_propagated(self):
        a=row(cell("Concert"),cell("2027-05-01"),anchor("Fixture Alpha"),cell("Salle A"),cell("Ville A"))
        b=row(cell("Concert"),cell("2027-05-02"),COVER,cell("Salle B"),cell("Ville B"))
        self.held(HEADER,a,b)

    def test_repeated_row_cannot_cover(self):
        repeated=row(cell("Concert"),COVER,cell("Fixture Beta"),cell("Salle B"),cell("Ville B"),
                     attrs='table:number-rows-repeated="2"')
        self.held(HEADER,first(anchor(height=3)),repeated)

    def test_all_or_nothing_across_sheets(self):
        good=sheet(HEADER,first(),second())
        bad=sheet(HEADER,first(),name="Other")
        r=events.analyze_ods(package(good+bad),GO)
        self.assertEqual(r["events"],[])
        self.assertEqual(r["fieldProvenance"],[])


if __name__=="__main__":
    unittest.main()
