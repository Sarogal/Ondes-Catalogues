import io
import unittest
import zipfile
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_spreadsheet_zip as envelope


def pack(parts):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        for path,body in parts.items():
            archive.writestr(path,body)
    return out.getvalue()


def xlsx():
    root=gate.P
    r=gate.R
    s=gate.S
    p={
        "_rels/.rels":f'<Relationships xmlns="{root}"><Relationship Id="rId1" Type="{r}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":f'<workbook xmlns="{s}" xmlns:r="{r}"><sheets><sheet name="Fixture" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":f'<Relationships xmlns="{root}"><Relationship Id="rId1" Type="{r}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml":f'<worksheet xmlns="{s}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Fixture</t></is></c></row></sheetData></worksheet>',
    }
    overrides="".join(f'<Override PartName="/{n}" ContentType="{gate.xlsx_part(n)[2]}"/>'
                      for n in p if n.endswith(".xml"))
    p["[Content_Types].xml"]=f'<Types xmlns="{gate.C}"><Default Extension="rels" ContentType="{gate.PACKAGE}relationships+xml"/>{overrides}</Types>'
    return p


def ods():
    m=gate.M
    return {"mimetype":envelope.ODS_MIME,
            "content.xml":f'<office:document-content xmlns:office="{gate.O}" xmlns:table="{gate.T}"><office:body><office:spreadsheet><table:table table:name="Fixture"/></office:spreadsheet></office:body></office:document-content>',
            "META-INF/manifest.xml":f'<manifest:manifest xmlns:manifest="{m}" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="{envelope.ODS_MIME.decode()}"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>'}


class XMLGateTests(unittest.TestCase):
    def held(self,p,kind="xlsx",reason=None):
        with self.assertRaises((gate.Held,envelope.Held)) as err:
            gate.preflight(pack(p),kind)
        if reason:
            self.assertEqual(str(err.exception),reason)

    def test_xlsx_and_ods_aggregates(self):
        for kind,p in (("xlsx",xlsx()),("ods",ods())):
            r=gate.preflight(pack(p),kind)
            self.assertTrue(r["xmlPreflightOnly"])
            self.assertFalse(r["publicationAllowed"])
            self.assertNotIn("Fixture",str(r))
        self.assertEqual(gate.preflight(pack(xlsx()),"xlsx")["relationshipCount"],2)

    def test_xml_dtd_entity_and_pi(self):
        path="xl/workbook.xml"
        for prefix in ('<!DOCTYPE workbook>','<!DOCTYPE workbook [<!ENTITY x "x">]>',
                       '<!DOCTYPE workbook SYSTEM "file:///etc/passwd">','<?fixture test?>'):
            p=xlsx()
            p[path]=prefix+p[path]
            self.held(p,reason="spreadsheet_xml_active")

    def test_formula_and_cached_value(self):
        p=xlsx()
        path="xl/worksheets/sheet1.xml"
        p[path]=p[path].replace("<is><t>Fixture</t></is>","<f>1+2</f><v>3</v>")
        self.held(p,reason="spreadsheet_xml_active")

    def test_ods_formula_and_href(self):
        for attr in ('table:formula="of:=1+2"','table:href="https://example.org"'):
            p=ods()
            p["content.xml"]=p["content.xml"].replace('table:name="Fixture"',attr)
            self.held(p,"ods","spreadsheet_xml_active")

    def test_unsupported_part(self):
        p=xlsx()
        p["xl/unknown.xml"]="<fixture/>"
        self.held(p,reason="spreadsheet_xml_member")
        p=ods()
        p["unknown.xml"]="<fixture/>"
        self.held(p,"ods","spreadsheet_xml_member")

    def test_external_relationship(self):
        path="xl/_rels/workbook.xml.rels"
        for target in ("https://example.org/x","//example.org/x","../sheet1.xml",
                       "worksheets/sheet1.xml?x","worksheets/%73heet1.xml"):
            p=xlsx()
            p[path]=p[path].replace("worksheets/sheet1.xml",target)
            self.held(p,reason="spreadsheet_xml_external")
        p=xlsx()
        p[path]=p[path].replace('Target="','TargetMode="External" Target="')
        self.held(p,reason="spreadsheet_xml_external")

    def test_missing_and_wrong_relationship(self):
        path="xl/_rels/workbook.xml.rels"
        p=xlsx()
        p[path]=p[path].replace("/worksheet\"", "/styles\"")
        self.held(p,reason="spreadsheet_xml_relationship")
        p=xlsx()
        p[path]=f'<Relationships xmlns="{gate.P}"/>'
        self.held(p,reason="spreadsheet_xml_relationship")

    def test_libreoffice_core_properties_relationship_alias(self):
        alias="http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties"
        canonical=gate.P+"/metadata/core-properties"
        path="_rels/.rels"
        part="docProps/core.xml"
        for uri in (alias,canonical):
            p=xlsx()
            p[part]=f'<cp:coreProperties xmlns:cp="{gate.CORE}"/>'
            relation=f'<Relationship Id="core" Type="{uri}" Target="{part}"/>'
            p[path]=p[path].replace("</Relationships>",relation+"</Relationships>")
            p["[Content_Types].xml"]=p["[Content_Types].xml"].replace(
                "</Types>",f'<Override PartName="/{part}" ContentType="{gate.xlsx_part(part)[2]}"/></Types>')
            self.assertEqual(gate.preflight(pack(p),"xlsx")["relationshipCount"],3)
            if uri==alias:
                bad=dict(p)
                bad[path]=bad[path].replace(uri,uri.replace("officedocument","officeDocument"))
                self.held(bad,reason="spreadsheet_xml_relationship")
                bad=dict(p)
                bad[path]=bad[path].replace(uri,uri+"/")
                self.held(bad,reason="spreadsheet_xml_relationship")
                bad=dict(p)
                bad[path]=bad[path].replace(f'Target="{part}"',f'TargetMode="External" Target="{part}"')
                self.held(bad,reason="spreadsheet_xml_external")
                bad=dict(p)
                bad[path]=bad[path].replace("</Relationships>",relation.replace('Id="core"','Id="other"')+"</Relationships>")
                self.held(bad)
                bad=dict(p)
                bad[part]='<other/>'
                self.held(bad)

    def test_core_properties_alias_never_applies_to_other_relationships(self):
        alias="http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties"
        for path,original in (("_rels/.rels",gate.R+"/officeDocument"),
                              ("xl/_rels/workbook.xml.rels",gate.R+"/worksheet")):
            p=xlsx()
            p[path]=p[path].replace(original,alias)
            self.held(p,reason="spreadsheet_xml_relationship")
        parts={name:gate.xlsx_part(name) for name in ("docProps/core.xml",)}
        nodes=[(gate.P+"|Relationship",{"Id":"core","Type":alias,
                                       "Target":"/docProps/core.xml"})]
        with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_relationship"):
            gate.relationship_gate(nodes,"workbook_rels",parts)

    def test_duplicate_relationship(self):
        p=xlsx()
        path="xl/_rels/workbook.xml.rels"
        rel=p[path].split(">",1)[1].split("</Relationships>")[0]
        p[path]=p[path].replace("</Relationships>",rel+"</Relationships>")
        self.held(p)

    def test_content_type_mismatch(self):
        p=xlsx()
        path="[Content_Types].xml"
        p[path]=p[path].replace("sheet.main+xml","sheet.macroEnabled.main+xml")
        self.held(p,reason="spreadsheet_xml_content_type")

    def test_ods_empty_office_placeholders_exact_context(self):
        path="content.xml"
        p=ods()
        p[path]=p[path].replace("<office:body>","<office:scripts/><office:body>").replace(
            "</office:spreadsheet>","<table:named-expressions/></office:spreadsheet>")
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        for old,new in (("<office:scripts/>",'<office:scripts mode="x"/>'),
                        ("<office:scripts/>","<office:scripts><office:script/></office:scripts>"),
                        ("<office:scripts/>","<office:scripts>hidden</office:scripts>"),
                        ("<office:scripts/>","<office:scripts/><office:scripts/>"),
                        ("<table:named-expressions/>","<table:named-expressions><table:named-expression/></table:named-expressions>"),
                        ("<table:named-expressions/>","<table:named-expressions>hidden</table:named-expressions>"),
                        ("<table:named-expressions/>","<table:named-expressions/><table:named-expressions/>"),
                        ("<office:scripts/><office:body>","<office:body><office:scripts/>")):
            with self.subTest(new=new):
                bad=dict(p)
                bad[path]=bad[path].replace(old,new)
                self.held(bad,"ods","spreadsheet_xml_active")

    def test_ods_exact_empty_directory_group_manifest(self):
        p=ods()
        path="META-INF/manifest.xml"
        original=p[path]
        entry='<manifest:file-entry manifest:full-path="Configurations2/" manifest:media-type="application/vnd.sun.xml.ui.configuration"/>'
        for name in envelope.ODS_EMPTY_DIRECTORIES:
            p[name]=b""
        p[path]=original.replace("</manifest:manifest>",entry+"</manifest:manifest>")
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        bad=dict(p)
        del bad[next(iter(envelope.ODS_EMPTY_DIRECTORIES))]
        self.held(bad,"ods","spreadsheet_xml_manifest")
        bad=dict(p)
        bad[path]=original
        self.held(bad,"ods","spreadsheet_xml_manifest")
        bad=dict(p)
        bad[path]=p[path].replace("application/vnd.sun.xml.ui.configuration","text/xml")
        self.held(bad,"ods","spreadsheet_xml_manifest")
        bad=dict(p)
        bad[path]=p[path].replace("</manifest:manifest>",entry+"</manifest:manifest>")
        self.held(bad,"ods")
        bad=ods()
        bad[path]=p[path]
        self.held(bad,"ods","spreadsheet_xml_manifest")
        bad=dict(p)
        bad["Configurations2/toolbar/config.xml"]=b"<x/>"
        self.held(bad,"ods","spreadsheet_zip_path")

    def test_ods_exact_passive_rdf_manifest(self):
        p=ods()
        p["styles.xml"]=f'<office:document-styles xmlns:office="{gate.O}"/>'
        rdf=(f'<rdf:RDF xmlns:rdf="{gate.RDF}" xmlns:pkg="{gate.RDF_PKG}">'
             f'<rdf:Description rdf:about="styles.xml"><rdf:type rdf:resource="{gate.RDF_ODF}StylesFile"/></rdf:Description>'
             '<rdf:Description rdf:about=""><pkg:hasPart rdf:resource="styles.xml"/></rdf:Description>'
             f'<rdf:Description rdf:about="content.xml"><rdf:type rdf:resource="{gate.RDF_ODF}ContentFile"/></rdf:Description>'
             '<rdf:Description rdf:about=""><pkg:hasPart rdf:resource="content.xml"/></rdf:Description>'
             f'<rdf:Description rdf:about=""><rdf:type rdf:resource="{gate.RDF_PKG}Document"/></rdf:Description>'
             '</rdf:RDF>')
        p["manifest.rdf"]=rdf
        path="META-INF/manifest.xml"
        entries=('<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                 '<manifest:file-entry manifest:full-path="manifest.rdf" manifest:media-type="application/rdf+xml"/>')
        p[path]=p[path].replace("</manifest:manifest>",entries+"</manifest:manifest>")
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        for bad_rdf in (
                rdf.replace('rdf:resource="styles.xml"','rdf:resource="https://example.invalid/x"'),
                rdf.replace('rdf:about="styles.xml"','rdf:about="../styles.xml"'),
                rdf.replace("StylesFile","OtherFile"),
                rdf.replace('rdf:about="styles.xml"','rdf:about="styles.xml" xml:base="https://example.invalid/"'),
                rdf.replace('rdf:resource="content.xml"/>','rdf:resource="content.xml">hidden</pkg:hasPart>'),
                rdf.replace('rdf:resource="content.xml"','rdf:resource="styles.xml"'),
                rdf.replace('</rdf:RDF>','<rdf:Description rdf:about=""/></rdf:RDF>'),
                '<!DOCTYPE rdf:RDF>'+rdf):
            with self.subTest(bad_rdf=bad_rdf):
                bad=dict(p)
                bad["manifest.rdf"]=bad_rdf
                self.held(bad,"ods")
        bad=dict(p)
        bad[path]=p[path].replace("application/rdf+xml","text/xml")
        self.held(bad,"ods","spreadsheet_xml_manifest")
        bad=dict(p)
        del bad["styles.xml"]
        bad[path]=p[path].replace('<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>',"")
        self.held(bad,"ods","spreadsheet_xml_rdf")
        bad=dict(p)
        bad["manifest.rdf"]=rdf+" "*8192
        self.held(bad,"ods","spreadsheet_xml_rdf")

    def test_ods_exact_settings_profile(self):
        p=ods()
        c=gate.CONFIG
        # The values are copied independently from the local synthetic export.
        bool_true=("AllowPrintJobCancel ApplyUserData AutoCalculate EmbedAsianScriptFonts "
                   "EmbedComplexScriptFonts EmbedLatinScriptFonts HasColumnRowHeaders HasSheetTabs "
                   "IsOutlineSymbolsSet IsRasterAxisSynchronized SaveThumbnail ShowGrid ShowNoteAuthor "
                   "ShowNotes ShowPageBreaks ShowZeroValues UpdateFromTemplate").split()
        bool_false=("EmbedFonts EmbedOnlyUsedFonts IsDocumentShared IsKernAsianPunctuation "
                    "IsSnapToRaster LoadReadonly PrinterPaperFromSetup RasterIsVisible "
                    "SaveVersionOnClose ShowFormulasMarks").split()
        def item(name,kind,value):
            return f'<config:config-item config:name="{name}" config:type="{kind}">{value}</config:config-item>'
        view="".join(item(n,"int",v) for n,v in (
            ("VisibleAreaTop","0"),("VisibleAreaLeft","0"),
            ("VisibleAreaWidth","8782"),("VisibleAreaHeight","903")))
        values="".join(item(n,"boolean","true") for n in bool_true)
        values+="".join(item(n,"boolean","false") for n in bool_false)
        values+="".join(item(n,k,v) for n,k,v in (
            ("CharacterCompressionType","short","0"),("GridColor","int","12632256"),
            ("ImagePreferredDPI","int","0"),("LinkUpdateMode","short","3"),
            ("PrinterName","string",""),("PrinterSetup","base64Binary",""),
            ("RasterResolutionX","int","1270"),("RasterResolutionY","int","1270"),
            ("RasterSubdivisionX","int","1"),("RasterSubdivisionY","int","1")))
        settings=(f'<office:document-settings xmlns:office="{gate.O}" xmlns:config="{c}" office:version="1.4">'
                  '<office:settings><config:config-item-set config:name="ooo:view-settings">'
                  +view+'</config:config-item-set><config:config-item-set config:name="ooo:configuration-settings">'
                  +values+'<config:config-item-map-named config:name="ScriptConfiguration">'
                  '<config:config-item-map-entry config:name="Fixture">'
                  +item("CodeName","string","Sheet1")+'</config:config-item-map-entry>'
                  '</config:config-item-map-named></config:config-item-set></office:settings></office:document-settings>')
        p["settings.xml"]=settings
        path="META-INF/manifest.xml"
        p[path]=p[path].replace("</manifest:manifest>",
            '<manifest:file-entry manifest:full-path="settings.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        for changed in (
                settings.replace(item("AutoCalculate","boolean","true"),item("AutoCalculate","boolean","false")),
                settings.replace(item("LinkUpdateMode","short","3"),item("LinkUpdateMode","short","1")),
                settings.replace(item("PrinterSetup","base64Binary",""),item("PrinterSetup","base64Binary","QQ==")),
                settings.replace(item("PrinterName","string",""),item("PrinterName","string","unknown")),
                settings.replace("Sheet1","ExecutableCode"),
                settings.replace('config:name="Fixture"','config:name="Other"'),
                settings.replace("8782","100001"),
                settings.replace(item("ShowGrid","boolean","true"),""),
                settings.replace(item("ShowGrid","boolean","true"),item("ShowGrid","boolean","true")*2),
                settings.replace("</config:config-item-map-entry>",item("Macro","string","code")+"</config:config-item-map-entry>"),
                settings.replace("</office:settings>","<config:script/></office:settings>"),
                "<!DOCTYPE x>"+settings):
            with self.subTest(changed=changed[:100]):
                bad=dict(p)
                bad["settings.xml"]=changed
                self.held(bad,"ods")
        bad=dict(p)
        bad["content.xml"]=p["content.xml"].replace('table:name="Fixture"','table:name="Other"')
        self.held(bad,"ods","spreadsheet_xml_settings")
        bad=dict(p)
        bad["content.xml"]=p["content.xml"].replace("</office:spreadsheet>",
            '<table:table table:name="Other"/></office:spreadsheet>')
        self.held(bad,"ods","spreadsheet_xml_settings")

    def test_ods_thumbnail_exact_indexed_profile(self):
        import struct
        import zlib
        def chunk(tag,body):
            return struct.pack(">I",len(body))+tag+body+struct.pack(">I",zlib.crc32(tag+body)&0xffffffff)
        sig=b"\x89PNG\r\n\x1a\n"
        header=chunk(b"IHDR",struct.pack(">IIBBBBB",2,2,8,3,0,0,0))
        palette=chunk(b"PLTE",b"\x00\x00\x00\xff\xff\xff")
        phys=chunk(b"pHYs",struct.pack(">IIB",2835,2835,1))
        idat=chunk(b"IDAT",zlib.compress(b"\x00\x00\x01\x00\x01\x00"))
        end=chunk(b"IEND",b"")
        raw=sig+header+palette+phys+idat+end
        gate.thumbnail_gate(raw)
        p=ods()
        p[gate.ODS_THUMBNAIL]=raw
        path="META-INF/manifest.xml"
        entry='<manifest:file-entry manifest:full-path="Thumbnails/thumbnail.png" manifest:media-type="image/png"/>'
        p[path]=p[path].replace("</manifest:manifest>",entry+"</manifest:manifest>")
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        variants=(
            raw+b"trailing",
            raw[:-1],
            sig+header+palette+phys+chunk(b"tEXt",b"Comment\x00hidden")+idat+end,
            sig+header+palette+phys+idat+idat+end,
            sig+header+palette+phys+chunk(b"IDAT",zlib.compress(b"\x00"*100000))+end,
            sig+header+palette+phys+chunk(b"IDAT",zlib.compress(b"\x00\x02\x01\x00\x01\x00"))+end,
            sig+header+palette+phys+chunk(b"IDAT",zlib.compress(b"\x01\x00\x01\x00\x01\x00"))+end,
            sig+header+palette+phys+chunk(b"IDAT",zlib.compress(b"\x00\x00\x01\x00\x01\x00")+b"x")+end,
            sig+chunk(b"IHDR",struct.pack(">IIBBBBB",513,2,8,3,0,0,0))+palette+phys+idat+end,
            sig+chunk(b"IHDR",struct.pack(">IIBBBBB",2,2,8,3,0,0,1))+palette+phys+idat+end,
            sig+header+palette+chunk(b"pHYs",b"\x00"*9)+idat+end,
            sig+header+palette+phys+idat[:-1]+bytes([idat[-1]^1])+end,
        )
        for bad_raw in variants:
            with self.subTest(length=len(bad_raw)):
                with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_thumbnail"):
                    gate.thumbnail_gate(bad_raw)
        bad=dict(p)
        bad[path]=p[path].replace("image/png","image/jpeg")
        self.held(bad,"ods","spreadsheet_xml_manifest")
        bad=dict(p)
        bad["Thumbnails/other.png"]=raw
        self.held(bad,"ods","spreadsheet_xml_member")
        bad=dict(p)
        del bad[gate.ODS_THUMBNAIL]
        self.held(bad,"ods","spreadsheet_xml_manifest")
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as archive:
            for name,data in p.items():
                archive.writestr(name,data,compress_type=(
                    zipfile.ZIP_DEFLATED if name==gate.ODS_THUMBNAIL else zipfile.ZIP_STORED))
        with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_thumbnail"):
            gate.preflight(out.getvalue(),"ods")

    def test_ods_thumbnail_consecutive_idat_single_stream(self):
        import random
        import struct
        import zlib
        def chunk(tag,body):
            return (struct.pack(">I",len(body))+tag+body+
                    struct.pack(">I",zlib.crc32(tag+body)&0xffffffff))
        rng=random.Random(0)
        pixels=b"".join(b"\x00"+bytes(rng.randrange(2) for _ in range(256))
                        for _ in range(256))
        stream=zlib.compress(pixels)
        self.assertTrue(8192<len(stream)<=16384)
        prefix=(b"\x89PNG\r\n\x1a\n"+
                chunk(b"IHDR",struct.pack(">IIBBBBB",256,256,8,3,0,0,0))+
                chunk(b"PLTE",b"\x00\x00\x00\xff\xff\xff")+
                chunk(b"pHYs",struct.pack(">IIB",2835,2835,1)))
        first=chunk(b"IDAT",stream[:8192])
        tail=chunk(b"IDAT",stream[8192:])
        end=chunk(b"IEND",b"")
        raw=prefix+first+tail+end
        gate.thumbnail_gate(raw)
        p=ods()
        p[gate.ODS_THUMBNAIL]=raw
        path="META-INF/manifest.xml"
        entry='<manifest:file-entry manifest:full-path="Thumbnails/thumbnail.png" manifest:media-type="image/png"/>'
        p[path]=p[path].replace("</manifest:manifest>",entry+"</manifest:manifest>")
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        variants=(
            prefix+first+chunk(b"tEXt",b"Comment\x00hidden")+tail+end,
            prefix+first+tail[:-1]+bytes([tail[-1]^1])+end,
            prefix+chunk(b"IDAT",stream[:8191])+chunk(b"IDAT",stream[8191:])+end,
            prefix+first+chunk(b"IDAT",b"")+tail+end,
            prefix+first+chunk(b"IDAT",stream[8192:]+zlib.compress(pixels))+end,
            prefix+first+chunk(b"IDAT",stream[8192:-1])+end,
            prefix+first+tail+chunk(b"IDAT",b"x")+end,
            prefix+first+end,
        )
        for bad in variants:
            with self.subTest(length=len(bad)):
                with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_thumbnail"):
                    gate.thumbnail_gate(bad)
                changed=dict(p)
                changed[gate.ODS_THUMBNAIL]=bad
                self.held(changed,"ods","spreadsheet_xml_thumbnail")

    def test_ods_original_libreoffice_styles_profile(self):
        import base64
        import hashlib
        from pathlib import Path
        import zlib
        from xml.etree import ElementTree as ET
        path=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"libreoffice-25.2.3.2-styles.xml.zlib.b64"
        raw=zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        self.assertEqual(len(raw),14583)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "3d48dc1e4a9e86d143df9582398e6e6326c2af3ca7e0eb4e44a730fe9078ec89")
        gate.styles_gate(raw,{"elements":0,"namespaces":0})
        root=ET.fromstring(raw)
        t="{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
        style="{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
        fo="{urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0}"
        date=next(root.iter(t+"date"))
        date.set(t+"date-value","2028-02-29")
        alternate=ET.tostring(root,encoding="utf-8")
        gate.styles_gate(alternate,{"elements":0,"namespaces":0})
        p=ods()
        p["styles.xml"]=raw
        manifest="META-INF/manifest.xml"
        p[manifest]=p[manifest].replace("</manifest:manifest>",
            '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        for attr,value in ((t+"date-value","2027-02-29"),
                           (t+"date-value","2027-01-01T10:00"),
                           (style+"data-style-name","N999")):
            mutated=ET.fromstring(alternate)
            next(mutated.iter(t+"date")).set(attr,value)
            with self.assertRaises(gate.Held):
                gate.styles_gate(ET.tostring(mutated),{"elements":0,"namespaces":0})
        mutated=ET.fromstring(alternate)
        next(mutated.iter(style+"text-properties")).set(fo+"font-size","0pt")
        with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_styles"):
            gate.styles_gate(ET.tostring(mutated),{"elements":0,"namespaces":0})
        for altered in (raw.replace(b"00/00/0000",b"Embargo"),
                        raw.replace(b"</office:document-styles>",b"<!--hidden--></office:document-styles>"),
                        raw.replace(b"style:display=\"false\"",b"style:display=\"true\""),
                        raw.replace(b"style:background-image",b"style:unknown-image"),
                        b"<!DOCTYPE x>"+raw):
            self.assertNotEqual(altered,raw)
            with self.assertRaises(gate.Held):
                gate.styles_gate(altered,{"elements":0,"namespaces":0})

    def test_ods_original_automatic_styles_and_references(self):
        import base64
        import hashlib
        from pathlib import Path
        import zlib
        fixtures=Path(__file__).parent/"fixtures"/"ondes_mail_office"
        def load(name):
            return zlib.decompress(base64.b64decode(b"".join((fixtures/name).read_bytes().split()),validate=True))
        raw=load("libreoffice-25.2.3.2-content.xml.zlib.b64")
        self.assertEqual(len(raw),6399)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "fec37d20f8c911f528ff50eb7d68bd08e8a41138141857829d01c006c3570e05")
        p=ods()
        p["content.xml"]=raw
        p["styles.xml"]=load("libreoffice-25.2.3.2-styles.xml.zlib.b64")
        manifest="META-INF/manifest.xml"
        entry='<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
        p[manifest]=p[manifest].replace("</manifest:manifest>",entry+"</manifest:manifest>")
        self.assertTrue(gate.preflight(pack(p),"ods")["xmlPreflightOnly"])
        for old,new in (
                (b'table:display="true"',b'table:display="false"'),
                (b'style:column-width="0.6035in"',b'style:column-width="0in"'),
                (b'style:row-height="0.178in"',b'style:row-height="0in"'),
                (b'style:parent-style-name="Default"',b'style:parent-style-name="Hidden"'),
                (b'style:data-style-name="N49"',b'style:data-style-name="N99"'),
                (b'table:style-name="co1"',b'table:style-name="ro1"'),
                (b'table:style-name="ce1"',b'table:style-name="ce99"'),
                (b'<number:text>-</number:text>',b'<number:text>/</number:text>'),
                (b'calcext:value-type="date"',b'calcext:value-type="string"'),
                (b'calcext:value-type="date"',b'calcext:formula="x"'),
                (b'office:version="1.4"',b'office:version="1.3"'),
                (b'table:default-cell-style-name="Default"',b'table:default-cell-style-name="Other"'),
                (b'style:name="co2"',b'style:name="co1"')):
            with self.subTest(old=old):
                self.assertIn(old,raw)
                bad=dict(p)
                bad["content.xml"]=raw.replace(old,new,1)
                self.held(bad,"ods")
        bad=dict(p)
        bad["styles.xml"]=f'<office:document-styles xmlns:office="{gate.O}"/>'
        self.held(bad,"ods","spreadsheet_xml_automatic_styles")
        bad=dict(p)
        del bad["styles.xml"]
        bad[manifest]=bad[manifest].replace(entry,"")
        self.held(bad,"ods","spreadsheet_xml_automatic_styles")

    def test_manifest_mismatch_and_encryption(self):
        p=ods()
        path="META-INF/manifest.xml"
        p[path]=p[path].replace('full-path="content.xml"','full-path="unknown.xml"')
        self.held(p,"ods")
        p=ods()
        p[path]=p[path].replace("</manifest:manifest>","<manifest:encryption-data/></manifest:manifest>")
        self.held(p,"ods","spreadsheet_xml_active")

    def test_encoding_malformed_and_wrong_root(self):
        path="xl/workbook.xml"
        for data in (b"\xff",b"<workbook",xlsx()[path].encode("utf-16"),
                     '<?xml version="1.0" encoding="ISO-8859-1"?>'+xlsx()[path],
                     xlsx()[path].replace("workbook","other")):
            p=xlsx()
            p[path]=data
            self.held(p)

    def test_limits(self):
        for name,limit in (("MAX_DEPTH",2),("MAX_ELEMENTS",4),("MAX_ATTRS",1),
                           ("MAX_NAMESPACES",1),("MAX_ATTR_LENGTH",5)):
            with patch.object(gate,name,limit):
                self.held(xlsx(),reason="spreadsheet_xml_limit")

    def test_unknown_namespace(self):
        p=xlsx()
        path="xl/workbook.xml"
        p[path]=p[path].replace("</workbook>",'<x:f xmlns:x="urn:fixture"/></workbook>')
        self.held(p,reason="spreadsheet_xml_active")

    def test_absolute_internal_target(self):
        p=xlsx()
        path="xl/_rels/workbook.xml.rels"
        p[path]=p[path].replace("worksheets/sheet1.xml","/xl/worksheets/sheet1.xml")
        self.assertTrue(gate.preflight(pack(p),"xlsx")["xmlPreflightOnly"])

    def test_theme_font_writing_system_attribute_exact_context(self):
        def theme(leaf,branch="majorFont"):
            return (f'<a:theme xmlns:a="{gate.A}"><a:themeElements><a:fontScheme>'
                    f'<a:{branch}>{leaf}</a:{branch}></a:fontScheme></a:themeElements></a:theme>').encode()
        def parse(raw):
            return gate.parse_xml(raw,gate.A+"|theme",gate.XLSX_NAMESPACES,
                                  {"elements":0,"namespaces":0})
        for branch in ("majorFont","minorFont"):
            parse(theme('<a:font script="Jpan" typeface="Fixture Font"/>',branch))
        for leaf in ('<a:font script="javascript:fixture" typeface="Fixture"/>',
                     '<a:font script="Jpan"/>',
                     '<a:font script="Jpan" typeface="Fixture" href="https://example.invalid"/>',
                     '<a:font script="Jpan" typeface="Fixture">hidden</a:font>',
                     '<a:font script="Jpan" typeface="Fixture"><a:script/></a:font>',
                     '<a:other script="Jpan" typeface="Fixture"/>'):
            with self.subTest(leaf=leaf):
                with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_active"):
                    parse(theme(leaf))
        with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_active"):
            parse(theme('<a:font script="Jpan" typeface="Fixture"/>',"other"))
        p=xlsx()
        path="xl/workbook.xml"
        p[path]=p[path].replace("</workbook>",
            f'<a:font xmlns:a="{gate.A}" script="Jpan" typeface="Fixture"/></workbook>')
        self.held(p,reason="spreadsheet_xml_active")

    def test_exact_libreoffice_reference_syntax_extension(self):
        from tests.test_ondes_mail_xlsx_cells import fixture
        from scripts import ondes_mail_xlsx_cells as reader
        extension=(f'<extLst><ext xmlns:loext="{gate.LO}" uri="{gate.LO_CALC_URI}">'
                   '<loext:extCalcPr stringRefSyntax="CalcA1"/></ext></extLst>')
        sheets='<sheets><sheet name="Fixture" sheetId="1" r:id="first"/></sheets>'
        data=fixture(workbook=sheets+extension)
        gate.preflight(data,"xlsx")
        self.assertEqual(reader.read(data)["classification"],"private_cell_research")
        for extra in (extension.replace("CalcA1","ExcelA1"),
                      extension.replace(gate.LO_CALC_URI,"unknown"),
                      extension.replace(gate.LO,"urn:other"),
                      extension.replace("<loext:extCalcPr",'<loext:extCalcPr other="1"'),
                      extension.replace("/></ext>",">hidden</loext:extCalcPr></ext>"),
                      extension.replace("</ext>","<loext:script/></ext>"),
                      extension+extension,
                      "<extLst/>",
                      extension.replace('<loext:extCalcPr stringRefSyntax="CalcA1"/>',""),
                      "<workbookPr>"+extension+"</workbookPr>"):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(gate.Held,"spreadsheet_xml_active"):
                    gate.preflight(fixture(workbook=sheets+extra),"xlsx")

    def test_unused_image_content_types_not_image_admission(self):
        p=xlsx()
        path="[Content_Types].xml"
        defaults='<Default Extension="png" ContentType="image/png"/><Default Extension="jpeg" ContentType="image/jpeg"/>'
        p[path]=p[path].replace("</Types>",defaults+"</Types>")
        self.assertTrue(gate.preflight(pack(p),"xlsx")["xmlPreflightOnly"])
        bad=dict(p)
        bad[path]=bad[path].replace("image/png","application/octet-stream")
        self.held(bad)
        bad=dict(p)
        bad["xl/media/image1.png"]=b"not an allowed part"
        self.held(bad,reason="spreadsheet_xml_member")
        bad=dict(p)
        bad[path]=bad[path].replace("</Types>",defaults+"</Types>")
        self.held(bad)

    def test_plain_ticket_text_not_fetched(self):
        p=xlsx()
        path="xl/worksheets/sheet1.xml"
        p[path]=p[path].replace("Fixture","https://example.org/ticket")
        self.assertTrue(gate.preflight(pack(p),"xlsx")["xmlPreflightOnly"])


if __name__=="__main__":
    unittest.main()
