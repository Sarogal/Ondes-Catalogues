"""Conservative compatibility with observed XLSX producer metadata."""
import io
import unittest
import zipfile

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_spreadsheet_events as events
from scripts import ondes_mail_spreadsheet_office_audit as audit
from scripts import ondes_mail_xlsx_typed as typed
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_spreadsheet_events import row,sheet

GO="grossesondes"
HEADER=["Type","Date","Groupe","Salle","Ville"]
DATA=["Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]
SHEETS='<sheets><sheet name="Fixture" sheetId="1" r:id="first"/></sheets>'


def workbook(extra="",style='<numFmts count="0"/>'):
    data=fixture(sheet1=sheet(row(1,HEADER),row(2,DATA)),workbook=SHEETS+extra)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        parts={n:archive.read(n) for n in archive.namelist()}
    types=parts["[Content_Types].xml"].decode()
    parts["[Content_Types].xml"]=types.replace("</Types>",
        '<Override PartName="/xl/styles.xml" ContentType="'+gate.xlsx_part("xl/styles.xml")[2]+'"/></Types>')
    rels=parts["xl/_rels/workbook.xml.rels"].decode()
    parts["xl/_rels/workbook.xml.rels"]=rels.replace("</Relationships>",
        '<Relationship Id="styles" Type="'+gate.R+'/styles" Target="styles.xml"/></Relationships>')
    parts["xl/styles.xml"]='<styleSheet xmlns="'+gate.S+'">'+style+(
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        '</styleSheet>')
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        for name,body in parts.items():
            archive.writestr(name,body)
    return out.getvalue()


class XLSXOfficeMetadataTests(unittest.TestCase):
    def test_empty_placeholders_and_formats_accepted(self):
        data=workbook("<workbookProtection/><definedNames/>")
        gate.preflight(data,"xlsx")
        result=events.analyze_xlsx(data,GO)
        self.assertEqual(result["classification"],"structured_research",result["quarantineReason"])
        self.assertEqual(result["events"][0]["artists"],["Fixture Alpha"])

    def test_defined_names_never_active_or_nonempty(self):
        for extra in ('<definedNames><definedName name="Fixture">Sheet!$A$1</definedName></definedNames>',
                      '<definedNames>Sheet!$A$1</definedNames>',
                      '<definedNames count="0"/>','<definedNames/><definedNames/>',
                      '<definedName name="Fixture"/>',
                      '<workbookPr><definedNames/></workbookPr>'):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_active"):
                    gate.preflight(workbook(extra),"xlsx")

    def test_workbook_protection_never_nonempty(self):
        for extra in ('<workbookProtection lockStructure="1"/>',
                      '<workbookProtection>Fixture</workbookProtection>',
                      '<workbookProtection><workbookProtection/></workbookProtection>',
                      '<workbookProtection/><workbookProtection/>'):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_active"):
                    gate.preflight(workbook(extra),"xlsx")

    def test_invalid_empty_format_counts_still_held(self):
        for style in ('<numFmts/>','<numFmts count="1"/>',
                      '<numFmts count="0"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/></numFmts>'):
            with self.subTest(style=style):
                self.assertEqual(typed.read(workbook(style=style))["classification"],"quarantined")

    def test_nonempty_valid_format_collection_still_accepted(self):
        data=workbook(style='<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/></numFmts>')
        self.assertEqual(typed.read(data)["classification"],"private_typed_cell_research")


if __name__=="__main__":
    unittest.main()
