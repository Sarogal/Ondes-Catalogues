import io
import unittest
import zipfile
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_xlsx_cells as reader


def fixture(sheet1=None,sheet2=None,shared=None,workbook=None):
    s,r,p,c=gate.S,gate.R,gate.P,gate.C
    default='<sheetData><row r="2"><c r="B2" t="inlineStr"><is><t>Fixture Alpha</t></is></c><c r="D2" s="1"><v>46000.5</v></c></row></sheetData>'
    parts={
        "_rels/.rels":f'<Relationships xmlns="{p}"><Relationship Id="root" Type="{r}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml":f'<worksheet xmlns="{s}">{sheet1 if sheet1 is not None else default}</worksheet>',
    }
    rels=[f'<Relationship Id="first" Type="{r}/worksheet" Target="worksheets/sheet1.xml"/>']
    sheets='<sheet name="Fixture A" sheetId="1" r:id="first"/>'
    if sheet2 is not None:
        parts["xl/worksheets/sheet2.xml"]=f'<worksheet xmlns="{s}">{sheet2}</worksheet>'
        rels.append(f'<Relationship Id="second" Type="{r}/worksheet" Target="/xl/worksheets/sheet2.xml"/>')
        # Workbook order intentionally differs from filename order.
        sheets='<sheet name="Fixture B" sheetId="7" r:id="second"/>'+sheets
    if shared is not None:
        parts["xl/sharedStrings.xml"]=f'<sst xmlns="{s}">{shared}</sst>'
        rels.append(f'<Relationship Id="strings" Type="{r}/sharedStrings" Target="sharedStrings.xml"/>')
    parts["xl/workbook.xml"]=f'<workbook xmlns="{s}" xmlns:r="{r}">{workbook if workbook is not None else "<sheets>"+sheets+"</sheets>"}</workbook>'
    parts["xl/_rels/workbook.xml.rels"]=f'<Relationships xmlns="{p}">{"".join(rels)}</Relationships>'
    overrides="".join(f'<Override PartName="/{n}" ContentType="{gate.xlsx_part(n)[2]}"/>'
                      for n in parts if n.endswith(".xml"))
    parts["[Content_Types].xml"]=f'<Types xmlns="{c}"><Default Extension="rels" ContentType="{gate.PACKAGE}relationships+xml"/>{overrides}</Types>'
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        for path,body in parts.items():
            archive.writestr(path,body)
    return out.getvalue()


def cells(*items,row=1):
    return f'<sheetData><row r="{row}">{"".join(items)}</row></sheetData>'


class XLSXCellsTests(unittest.TestCase):
    def held(self,body,reason=None):
        result=reader.read(body)
        self.assertEqual(result["classification"],"quarantined")
        self.assertEqual(result["sheets"],[])
        if reason:
            self.assertEqual(result["quarantineReason"],reason)

    def test_sparse_coordinates_and_numeric_lexical(self):
        r=reader.read(fixture())
        self.assertEqual(r["classification"],"private_cell_research")
        self.assertFalse(r["date1904"])
        self.assertFalse(r["publicationAllowed"])
        self.assertEqual(r["sheets"][0]["cells"],[
            {"row":2,"column":2,"styleIndex":0,"kind":"text","value":"Fixture Alpha"},
            {"row":2,"column":4,"styleIndex":1,"kind":"number","value":"46000.5"}])

    def test_multiple_sheets_follow_relationships(self):
        r=reader.read(fixture(sheet2=cells('<c r="A1" t="inlineStr"><is><t>Fixture Beta</t></is></c>')))
        self.assertEqual([s["sheetIndex"] for s in r["sheets"]],[1,2])
        self.assertEqual([s["cells"][0]["value"] for s in r["sheets"]],["Fixture Beta","Fixture Alpha"])
        self.assertNotIn("Fixture B'",str(r).replace("Fixture Beta",""))

    def test_shared_string_index_and_boolean(self):
        r=reader.read(fixture(sheet1=cells('<c r="A1" t="s"><v>1</v></c>',
                                           '<c r="B1" t="b"><v>1</v></c>'),
                              shared='<si><t>Fixture A</t></si><si><t>Fixture B</t></si>'))
        self.assertEqual([c["value"] for c in r["sheets"][0]["cells"]],["Fixture B",True])

    def test_typed_date_and_blank_not_guessed(self):
        r=reader.read(fixture(sheet1=cells('<c r="A1" t="d"><v>2027-05-01</v></c>',
                                          '<c r="B1"/>')))
        self.assertEqual([c["kind"] for c in r["sheets"][0]["cells"]],["dateLexical","blank"])

    def test_date_system_retained(self):
        r=reader.read(fixture(workbook='<workbookPr date1904="1"/><sheets><sheet name="Fixture" sheetId="1" r:id="first"/></sheets>'))
        self.assertTrue(r["date1904"])

    def test_sheet_binding_and_hidden(self):
        for ref,state,reason in (("bad","visible","xlsx_sheet_binding"),
                                 ("first","hidden","xlsx_hidden"),
                                 ("first","veryHidden","xlsx_hidden")):
            self.held(fixture(workbook=f'<sheets><sheet name="Fixture" sheetId="1" r:id="{ref}" state="{state}"/></sheets>'),reason)

    def test_unreferenced_sheet_and_duplicate_reference(self):
        self.held(fixture(sheet2=cells(),workbook='<sheets><sheet name="Fixture" sheetId="1" r:id="first"/></sheets>'),"xlsx_sheet_binding")
        self.held(fixture(workbook='<sheets><sheet name="Fixture A" sheetId="1" r:id="first"/><sheet name="Fixture B" sheetId="2" r:id="first"/></sheets>'),"xlsx_sheet_binding")

    def test_hidden_rows_columns_and_merges(self):
        self.held(fixture(sheet1='<sheetData><row r="1" hidden="1"/></sheetData>'),"xlsx_hidden")
        self.held(fixture(sheet1='<cols><col min="1" max="2" hidden="true"/></cols>'+cells()),"xlsx_hidden")
        self.held(fixture(sheet1=cells()+'<mergeCells><mergeCell ref="A1:B1"/></mergeCells>'))

    def test_invalid_and_duplicate_coordinates(self):
        for body in (cells('<c r="A2"/>'),cells('<c r="A1"/>','<c r="A1"/>'),
                     cells('<c r="B1"/>','<c r="A1"/>'),cells('<c r="ZZ1"/>')):
            self.held(fixture(sheet1=body))

    def test_bad_shared_index_and_rich_text(self):
        self.held(fixture(sheet1=cells('<c r="A1" t="s"><v>1</v></c>'),shared='<si><t>Fixture</t></si>'))
        self.held(fixture(shared='<si><r><t>Fixture</t></r></si>'),"xlsx_string")

    def test_no_formula_or_cached_formula(self):
        self.held(fixture(sheet1=cells('<c r="A1"><f>1+2</f><v>3</v></c>')),"spreadsheet_xml_active")
        self.held(fixture(sheet1=cells('<c r="A1" t="str"><v>Fixture</v></c>')),"xlsx_cell_type")

    def test_restrictions_and_active_text(self):
        for value in ("embargo","usage interne","fixture@example.org","=Fixture","_x000A_","Fi\u200bxture"):
            self.held(fixture(sheet2=cells(f'<c r="A1" t="inlineStr"><is><t>{value}</t></is></c>')))

    def test_limits_and_malformed(self):
        with patch.object(reader,"MAX_SHEETS",1):
            self.held(fixture(sheet2=cells()),"xlsx_limit")
        with patch.object(reader,"MAX_CELLS",1):
            self.held(fixture(),"xlsx_limit")
        with patch.object(reader,"MAX_ROW",1):
            self.held(fixture(),"xlsx_index")
        self.held(b"not a workbook")

    def test_no_partial_output_from_second_sheet(self):
        # The second workbook-ordered sheet is invalid.
        self.held(fixture(sheet1=cells('<c r="A1" t="e"><v>#REF!</v></c>'),
                          sheet2=cells('<c r="A1"><v>1</v></c>')),"xlsx_cell_type")


if __name__=="__main__":
    unittest.main()
