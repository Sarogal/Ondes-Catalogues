import io
import unittest
import zipfile
from xml.sax.saxutils import escape

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_spreadsheet_zip as envelope
from scripts import ondes_mail_ods_cells as ods
from scripts import ondes_mail_spreadsheet_events as events


def package(tables,extra="",root_extra="",parts=None):
    textns="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    content=(f'<office:document-content xmlns:office="{gate.O}" xmlns:table="{gate.T}" '
             f'xmlns:text="{textns}" office:version="1.2" {root_extra}>'
             f'{extra}<office:body><office:spreadsheet>{tables}</office:spreadsheet></office:body>'
             '</office:document-content>')
    members={"content.xml":content,**(parts or {})}
    manifest=f'<manifest:manifest xmlns:manifest="{gate.M}" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="{envelope.ODS_MIME.decode()}"/>'
    for name in members:
        manifest+=f'<manifest:file-entry manifest:full-path="{name}" manifest:media-type="text/xml"/>'
    manifest+="</manifest:manifest>"
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        archive.writestr("mimetype",envelope.ODS_MIME)
        for name,value in members.items():
            archive.writestr(name,value)
        archive.writestr("META-INF/manifest.xml",manifest)
    return out.getvalue()


def cell(value):
    return '<table:table-cell office:value-type="string"><text:p>'+escape(value)+'</text:p></table:table-cell>'


def val(kind,attrs):
    return f'<table:table-cell office:value-type="{kind}" {attrs}/>'


def row(*values,attrs=""):
    return f'<table:table-row {attrs}>'+"".join(values)+"</table:table-row>"


def sheet(*rows,name="Fixture",attrs=""):
    return f'<table:table table:name="{name}" {attrs}>'+"".join(rows)+"</table:table>"


class ODSCellsTests(unittest.TestCase):
    def get(self,body):
        r=ods.read(body)
        self.assertEqual(r["classification"],"private_typed_cell_research",r["quarantineReason"])
        self.assertFalse(r["publicationAllowed"])
        return r["sheets"]

    def held(self,body,reason=None):
        r=ods.read(body)
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["sheets"],[])
        if reason:
            self.assertEqual(r["quarantineReason"],reason)

    def test_typed_values(self):
        r=self.get(package(sheet(row(cell("Fixture Alpha"),
            val("date",'office:date-value="2027-05-01"'),
            val("time",'office:time-value="PT20H30M"'),
            val("currency",'office:value="15.50" office:currency="EUR"'),
            val("float",'office:value="46000"'),
            val("boolean",'office:boolean-value="true"')))))[0]["cells"]
        self.assertEqual([x["value"] for x in r],["Fixture Alpha","2027-05-01","20:30",1550,"46000",True])

    def test_multi_sheet_and_private_name(self):
        s=self.get(package(sheet(row(cell("Fixture A")),name="PrivateOne")+
                           sheet(row(cell("Fixture B")),name="PrivateTwo")))
        self.assertEqual([v["sheetIndex"] for v in s],[1,2])
        self.assertNotIn("PrivateOne",str(s))
        self.held(package(sheet(row(cell("A")))+sheet(row(cell("B")),name="fixture")),"ods_sheet_name")

    def test_empty_repeat_coordinates(self):
        blank='<table:table-cell table:number-columns-repeated="3"/>'
        r=self.get(package(sheet(row(blank,attrs='table:number-rows-repeated="2"'),row(blank,cell("Fixture")))))[0]["cells"]
        self.assertEqual((r[0]["row"],r[0]["column"]),(3,4))

    def test_repeat_limits_and_expansion(self):
        blank='<table:table-cell table:number-columns-repeated="64"/>'
        self.held(package(sheet(row(blank,attrs='table:number-rows-repeated="100"'))),"ods_cell_limit")
        self.held(package(sheet(row('<table:table-cell table:number-columns-repeated="999999"/>'))),"ods_repeat_limit")
        self.held(package(sheet(row(blank,attrs='table:number-rows-repeated="999999"'))),"ods_repeat_limit")

    def test_no_repeated_nonempty(self):
        c=cell("Fixture").replace("<table:table-cell ","<table:table-cell table:number-columns-repeated=\"2\" ")
        self.held(package(sheet(row(c))),"ods_repeated_value")
        self.held(package(sheet(row(cell("Fixture"),attrs='table:number-rows-repeated="2"'))),"ods_repeated_value")

    def test_hidden_styles_and_merges(self):
        self.held(package(sheet(row(cell("A")),attrs='table:visibility="collapse"')))
        self.held(package(sheet(row(cell("A"),attrs='table:style-name="hidden"'))))
        self.held(package(sheet(row('<table:covered-table-cell/>'))),"ods_merged_or_unknown_cell")
        self.held(package(sheet(row(cell("A").replace("<table:table-cell ","<table:table-cell table:number-columns-spanned=\"2\" ")))))

    def test_display_conflict(self):
        self.held(package(sheet(row(cell("A").replace('office:value-type="string"','office:value-type="string" office:string-value="B"')))),"ods_display_conflict")
        self.held(package(sheet(row('<table:table-cell office:value-type="float" office:value="1"><text:p>2</text:p></table:table-cell>'))),"ods_display_unsupported")

    def test_date_time_currency_validation(self):
        for c in (val("date",'office:date-value="2027-02-30"'),
                  val("time",'office:time-value="PT24H"'),
                  val("time",'office:time-value="PT20H1S"'),
                  val("currency",'office:value="12.345" office:currency="EUR"'),
                  val("currency",'office:value="12" office:currency="USD"')):
            self.held(package(sheet(row(c))))

    def test_formulas_and_private_notices(self):
        c=val("float",'office:value="1" table:formula="of:=1"')
        self.held(package(sheet(row(c))),"spreadsheet_xml_active")
        for value in ("embargo","usage interne","fixture@example.org","=Fixture"):
            self.held(package(sheet(row(cell(value)))))

    def test_style_parts_and_content_styles(self):
        self.held(package(sheet(row(cell("A"))),extra="<office:automatic-styles/>"),"ods_structure")
        self.held(package(sheet(row(cell("A"))),parts={"styles.xml":f'<office:document-styles xmlns:office="{gate.O}"/>'}),"ods_extra_parts")

    @staticmethod
    def original_styles_package(transform=lambda raw:raw,extra=None):
        # Reassembled test archive, not the original full ODS export.
        import base64
        from pathlib import Path
        import zlib
        fixtures=Path(__file__).parent/"fixtures"/"ondes_mail_office"
        def load(name):
            path=fixtures/("libreoffice-25.2.3.2-"+name+".xml.zlib.b64")
            return zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        parts={"content.xml":transform(load("content")),
               "styles.xml":load("styles"),**(extra or {})}
        manifest=(f'<manifest:manifest xmlns:manifest="{gate.M}" manifest:version="1.4">'
                  f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{envelope.ODS_MIME.decode()}"/>'
                  +"".join(f'<manifest:file-entry manifest:full-path="{name}" manifest:media-type="text/xml"/>'
                            for name in parts)+"</manifest:manifest>")
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as archive:
            archive.writestr("mimetype",envelope.ODS_MIME)
            for name,data in parts.items():
                archive.writestr(name,data)
            archive.writestr("META-INF/manifest.xml",manifest)
        return out.getvalue()

    def test_original_styles_and_native_date_research(self):
        from scripts import ondes_mail_spreadsheet_office_audit as audit
        from scripts import ondes_mail_spreadsheet_worker as worker
        body=self.original_styles_package()
        s=self.get(body)
        self.assertEqual(len(s),1)
        self.assertEqual(len(s[0]["cells"]),10)
        date=next(c for c in s[0]["cells"] if c["kind"]=="date")
        self.assertEqual((date["row"],date["column"],date["value"]),(2,2,"2027-05-01"))
        report=audit.compare(body,"ods","grossesondes")
        self.assertEqual(report["status"],"matched",report)
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        mode="spreadsheet:ods:grossesondes:discovery"
        result=worker.validate(worker.encode(worker.research(mode,body)),mode,body)
        self.assertEqual(result["status"],"review",result["reason"])
        self.assertFalse(result["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(result))
        wrong=worker.research("spreadsheet:ods:ptitesondes:discovery",body)
        self.assertEqual(wrong["status"],"held")
        self.assertIsNone(wrong["extractionDigest"])

    def test_styled_native_date_must_agree_with_display(self):
        for old,new in (
                (b'office:date-value="2027-05-01"',b'office:date-value="2027-05-02"'),
                (b'office:date-value="2027-05-01"',b'office:date-value="2027-05-01T00:00:00"'),
                (b'<text:p>2027-05-01</text:p>',b'<text:p>2027-05-02</text:p>'),
                (b'<text:p>2027-05-01</text:p>',b'<text:p>2027-05-01 </text:p>')):
            def mutate(raw):
                self.assertIn(old,raw)
                return raw.replace(old,new,1)
            self.held(self.original_styles_package(mutate),"ods_display_conflict")

    def test_styled_research_still_applies_privacy_and_metadata_gates(self):
        def mutate(raw):
            self.assertIn(b"Fixture Alpha",raw)
            return raw.replace(b"Fixture Alpha",b"Embargo",1)
        self.held(self.original_styles_package(mutate))
        self.held(self.original_styles_package(extra={
            "meta.xml":f'<office:document-meta xmlns:office="{gate.O}"/>'}),"spreadsheet_xml_ods_metadata")

    def test_styled_metadata_exact_profile_and_content_binding(self):
        # Actual meta.xml from the fictional LibreOffice export (no user data).
        meta=('<?xml version="1.0" encoding="UTF-8"?>\n'
              '<office:document-meta xmlns:grddl="http://www.w3.org/2003/g/data-view#" '
              'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
              'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xlink="http://www.w3.org/1999/xlink" '
              'xmlns:ooo="http://openoffice.org/2004/office" '
              f'xmlns:office="{gate.O}" office:version="1.4">'
              '<office:meta><meta:document-statistic meta:table-count="1" meta:cell-count="10" '
              'meta:object-count="0"/><meta:generator>LibreOffice/25.2.3.2$Linux_X86_64 '
              'LibreOffice_project/520$Build-2</meta:generator></office:meta></office:document-meta>')
        from scripts import ondes_mail_spreadsheet_office_audit as audit
        body=self.original_styles_package(extra={"meta.xml":meta})
        result=audit.compare(body,"ods","grossesondes")
        self.assertEqual(result["status"],"matched",result)
        self.assertEqual((result["claims"],result["fieldProofs"]),(1,5))
        for old,new in (
                ('meta:cell-count="10"','meta:cell-count="9"'),
                ('meta:cell-count="10"','meta:cell-count="010"'),
                ('meta:table-count="1"','meta:table-count="2"'),
                ('meta:object-count="0"','meta:object-count="1"'),
                ("</office:meta>","<dc:creator>Private Person</dc:creator></office:meta>"),
                ("</office:meta>","<dc:description>Embargo</dc:description></office:meta>"),
                ("</office:meta>","<meta:user-defined>secret</meta:user-defined></office:meta>"),
                ("</office:meta>","<!--hidden--></office:meta>"),
                ("<meta:generator>","<meta:generator xlink:href=\"https://example.invalid/\">"),
                ("LibreOffice/25.2.3.2","LibreOffice/unknown"),
                ('office:version="1.4"','office:version="1.3"'),
                ("</office:meta>","<meta:generator>Extra</meta:generator></office:meta>")):
            with self.subTest(old=old,new=new):
                self.held(self.original_styles_package(extra={"meta.xml":meta.replace(old,new,1)}))
        self.held(package(sheet(row(cell("Fixture"))),parts={"meta.xml":meta}),
                  "spreadsheet_xml_ods_metadata")

    def test_event_adapter_go_and_provenance(self):
        h=row(*map(cell,["Type","Groupe","Date","Salle","Ville","Horaire"]))
        data=row(cell("Concert"),cell("Fixture Alpha"),val("date",'office:date-value="2027-05-01"'),
                 cell("Salle A"),cell("Ville A"),val("time",'office:time-value="PT20H"'))
        r=events.analyze_ods(package(sheet(h,data)),"grossesondes")
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertEqual(r["events"][0]["time"],"20:00")
        self.assertEqual(r["fieldProvenance"][0][0]["date"],{"sheetIndex":1,"row":2,"column":3})

    def test_event_adapter_po_and_scope(self):
        h=row(*map(cell,["Type","Spectacle","Date","Salle","Commune"]))
        data=row(*map(cell,["Sortie","Fixture jeunesse","2027-05-01","Salle A","Ville A"]))
        b=package(sheet(h,data))
        self.assertEqual(events.analyze_ods(b,"ptitesondes")["events"][0]["kind"],"outing")
        self.assertEqual(events.analyze_ods(b,"grossesondes")["events"],[])

    def test_all_or_nothing_across_sheets(self):
        self.held(package(sheet(row(cell("Fixture")))+sheet(row(val("time",'office:time-value="PT25H"')),name="Other")),"ods_time")

    def test_columns_and_percent(self):
        c='<table:table-column table:number-columns-repeated="2"/>'
        r=self.get(package(sheet(c,row(val("percentage",'office:value="0.5"')))))[0]["cells"]
        self.assertEqual((r[0]["kind"],r[0]["formatMeaning"]),("number","percent"))


if __name__=="__main__":
    unittest.main()
