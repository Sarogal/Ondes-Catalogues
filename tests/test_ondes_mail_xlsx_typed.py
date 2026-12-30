import io
import unittest
import zipfile

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_xlsx_typed as typed
from tests.test_ondes_mail_xlsx_cells import fixture,cells


def styled(sheet,formats,custom="",base="",date1904=False):
    book='<workbookPr date1904="1"/><sheets><sheet name="Fixture" sheetId="1" r:id="first"/></sheets>' if date1904 else None
    original=fixture(sheet1=sheet,workbook=book)
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        parts={n:archive.read(n).decode() for n in archive.namelist()}
    if formats is not None:
        path="xl/styles.xml"
        parts[path]=f'<styleSheet xmlns="{gate.S}">{custom}{base}<cellXfs count="{len(formats)}">{"".join(formats)}</cellXfs></styleSheet>'
        rel="xl/_rels/workbook.xml.rels"
        parts[rel]=parts[rel].replace("</Relationships>",f'<Relationship Id="styles" Type="{gate.R}/styles" Target="styles.xml"/></Relationships>')
        ct="[Content_Types].xml"
        parts[ct]=parts[ct].replace("</Types>",f'<Override PartName="/{path}" ContentType="{gate.xlsx_part(path)[2]}"/></Types>')
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        for name,body in parts.items():
            archive.writestr(name,body)
    return out.getvalue()


def xf(n,extra=""):
    return f'<xf numFmtId="{n}" {extra}/>'


def num(ref,n,s=0):
    return f'<c r="{ref}" s="{s}"><v>{n}</v></c>'


class TypedTests(unittest.TestCase):
    def get(self,body):
        r=typed.read(body)
        self.assertEqual(r["classification"],"private_typed_cell_research",r["quarantineReason"])
        self.assertFalse(r["publicationAllowed"])
        return r["sheets"][0]["cells"]

    def held(self,body,reason=None):
        r=typed.read(body)
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["sheets"],[])
        if reason:
            self.assertEqual(r["quarantineReason"],reason)

    def test_numeric_is_not_guessed(self):
        r=self.get(styled(cells(num("A1",46000),num("B1","0.5")),None))
        self.assertEqual([(c["kind"],c["value"]) for c in r],[("number","46000"),("number","0.5")])

    def test_1900_epoch_and_leap_bug(self):
        r=self.get(styled(cells(num("A1",1),num("B1",59),num("C1",61),num("D1",46000)),[xf(14)]))
        self.assertEqual([c["value"] for c in r],["1900-01-01","1900-02-28","1900-03-01","2025-12-09"])
        self.held(styled(cells(num("A1",60)),[xf(14)]),"xlsx_1900_leap")

    def test_1904_epoch(self):
        r=self.get(styled(cells(num("A1",0),num("B1",1)),[xf(14)],date1904=True))
        self.assertEqual([c["value"] for c in r],["1904-01-01","1904-01-02"])

    def test_time_and_datetime(self):
        r=self.get(styled(cells(num("A1","0.5",1),num("B1","0.875",1),num("C1","46000.75",2)),[xf(0),xf(20),xf(22)]))
        self.assertEqual([c["value"] for c in r],["12:00","21:00","2025-12-09T18:00"])

    def test_minute_rounding_and_no_midnight_rollover(self):
        r=self.get(styled(cells(num("A1","0.8333333333333334")),[xf(20)]))
        self.assertEqual(r[0]["value"],"20:00")
        for value in ("0.99999999999","0.50001","1","-0.1"):
            self.held(styled(cells(num("A1",value)),[xf(20)]))

    def test_date_fraction_and_bounds(self):
        for value in ("46000.5","0","2958466","-1"):
            self.held(styled(cells(num("A1",value)),[xf(14)]))

    def test_custom_formats_and_euro(self):
        custom='<numFmts count="2"><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/><numFmt numFmtId="165" formatCode="0.00 &quot;€&quot;"/></numFmts>'
        r=self.get(styled(cells(num("A1",46000),num("B1","15.50",1)),[xf(164),xf(165)],custom))
        self.assertEqual([(c["kind"],c["value"]) for c in r],[("date","2025-12-09"),("eur",1550)])
        self.held(styled(cells(num("A1","15.555")),[xf(165)],custom),"xlsx_price_range")

    def test_percent_and_plain_price_not_inferred(self):
        r=self.get(styled(cells(num("A1","0.2"),num("B1","15",1)),[xf(9),xf(2)]))
        self.assertEqual([(c["kind"],c["formatMeaning"],c["value"]) for c in r],
                         [("number","percent","0.2"),("number","number","15")])

    def test_unknown_formats_and_duration(self):
        for ident in (16,17,46,47,50):
            self.held(styled(cells(num("A1","0.5")),[xf(ident)]),"xlsx_format_unsupported")
        self.held(styled(cells(num("A1",1)),[xf(164)],'<numFmts><numFmt numFmtId="164" formatCode=";;;"/></numFmts>'),"xlsx_format_unsupported")

    def test_style_index_and_missing_format(self):
        self.held(styled(cells(num("A1",1,1)),None),"xlsx_style_index")
        self.held(styled(cells(num("A1",1)),[xf(164)]),"xlsx_format_missing")

    def test_inheritance(self):
        base='<cellStyleXfs count="1"><xf numFmtId="14"/></cellStyleXfs>'
        self.held(styled(cells(num("A1",1)),[xf(0,'xfId="0"')],base=base),"xlsx_style_inheritance")
        self.held(styled(cells(num("A1",1)),[xf(0,'xfId="0" applyNumberFormat="0"')],base=base),"xlsx_style_inheritance")
        r=self.get(styled(cells(num("A1",1)),[xf(0,'xfId="0" applyNumberFormat="1"')],base=base))
        self.assertEqual(r[0]["kind"],"number")

    def test_libreoffice_native_date_with_custom_general_parent(self):
        custom=(r'<numFmts count="2"><numFmt numFmtId="164" formatCode="General"/>'
                r'<numFmt numFmtId="165" formatCode="yyyy\-mm\-dd"/></numFmts>')
        base='<cellStyleXfs count="1"><xf numFmtId="164"/></cellStyleXfs>'
        r=self.get(styled(cells(num("A1",46508)),[xf(165,'xfId="0"')],custom,base))
        self.assertEqual((r[0]["kind"],r[0]["value"]),("date","2027-05-01"))
        self.held(styled(cells(num("A1",46508)),[xf(165,'xfId="0" applyNumberFormat="false"')],
                         custom,base),"xlsx_style_inheritance")
        for code in ("0","0.00","dd/mm/yyyy"):
            self.held(styled(cells(num("A1",46508)),[xf(165,'xfId="0"')],
                             custom.replace("General",code),base),"xlsx_style_inheritance")
        self.held(styled(cells(num("A1","46508.5")),[xf(165,'xfId="0"')],
                         custom,base),"xlsx_date_fraction")

    def test_libreoffice_exact_passive_print_profile(self):
        options='<printOptions headings="false" gridLines="false" gridLinesSet="true" horizontalCentered="false" verticalCentered="false"/>'
        setup=('<pageSetup paperSize="9" scale="100" fitToWidth="1" fitToHeight="1" '
               'pageOrder="downThenOver" orientation="portrait" blackAndWhite="false" draft="false" '
               'cellComments="none" firstPageNumber="1" useFirstPageNumber="true" '
               'horizontalDpi="300" verticalDpi="300" copies="1"/>')
        footer=('<headerFooter differentFirst="false" differentOddEven="false">'
                '<oddHeader>&amp;C&amp;&quot;Times New Roman,Regular&quot;&amp;12&amp;A</oddHeader>'
                '<oddFooter>&amp;C&amp;&quot;Times New Roman,Regular&quot;&amp;12Page &amp;P</oddFooter>'
                '</headerFooter>')
        printing=options+setup+footer
        r=self.get(styled(cells(num("A1",46508))+printing,[xf(14)]))
        self.assertEqual(r[0]["value"],"2027-05-01")
        for altered in (printing.replace("copies=", "unknown="),
                        printing.replace('orientation="portrait"','orientation="landscape"'),
                        printing.replace("Page &amp;P","Embargo"),
                        printing.replace("&amp;A</oddHeader>","&amp;G</oddHeader>"),
                        printing.replace("</headerFooter>","<evenFooter/></headerFooter>"),
                        printing.replace('differentFirst="false"','differentFirst="true"'),
                        printing+options):
            with self.subTest(altered=altered):
                self.held(styled(cells(num("A1",46508))+altered,[xf(14)]))

    def test_row_column_inheritance_and_zero_width(self):
        for sheet in ('<sheetData><row r="1" s="1"><c r="A1"><v>1</v></c></row></sheetData>',
                      '<cols><col min="1" max="1" style="1"/></cols>'+cells(num("A1",1))):
            self.held(styled(sheet,[xf(0),xf(14)]),"xlsx_style_inheritance")
        self.held(styled('<cols><col min="1" max="1" width="0.00"/></cols>'+cells(num("A1",1)),[xf(0)]),"xlsx_hidden")

    def test_iso_dates_and_conflicts(self):
        for value in ("2027-02-30","2027-05-01T20:00:01","2027-05-01T20:00Z"):
            self.held(styled(cells(f'<c r="A1" t="d"><v>{value}</v></c>'),None),"xlsx_iso_date")
        r=self.get(styled(cells('<c r="A1" t="d"><v>2027-05-01T20:00:00</v></c>'),None))
        self.assertEqual(r[0]["value"],"2027-05-01T20:00")
        self.held(styled(cells('<c r="A1" t="d"><v>2027-05-01</v></c>'),[xf(20)]),"xlsx_format_conflict")

    def test_no_partial_output(self):
        self.held(styled(cells(num("A1",1),num("B1",60)),[xf(14)]),"xlsx_1900_leap")

    def test_format_duplicate_and_count(self):
        duplicate='<numFmts count="2"><numFmt numFmtId="164" formatCode="0"/><numFmt numFmtId="164" formatCode="0"/></numFmts>'
        self.held(styled(cells(num("A1",1)),[xf(164)],duplicate))
        self.held(styled(cells(num("A1",1)),[xf(164)],duplicate.replace('count="2"','count="1"')))


if __name__=="__main__":
    unittest.main()
