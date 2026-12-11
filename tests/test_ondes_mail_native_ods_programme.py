"""Native Calc programme XML, and opt-in real-producer end-to-end audit.

The mandatory tests repackage authentic XML members into a synthetic minimal
ODS envelope. This is not a byte-identical native ODS archive. The optional
test generates fresh complete native ODS files solely from fixed test rows,
never from mail or a user-supplied path. No dependency installation.
"""
import base64
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zlib

from scripts import ondes_mail_spreadsheet_office_audit as audit
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_ods_cells as ods_reader
from tests.test_ondes_mail_spreadsheet_xml import ods,pack

FIXTURES=Path(__file__).parent/"fixtures"/"ondes_mail_office"
GO="grossesondes"
PO="ptitesondes"
PARTS=("content.xml","meta.xml","settings.xml")
MANIFEST="META-INF/manifest.xml"
SIZES=(9180,627,4731,9881,627,4731)
DIGESTS=(
    "05ef5073d53d0ff7d20182598621f32f26eb3ed2964882839f7bd59b24968934",
    "28ea27fb49b70169d11b11dacd89c08a0ac559e366f3de452fabef9e71fa4e4e",
    "feb86c085200068147f1678886972b995d5340fe2728301b6ae051a7636704a3",
    "62e53e7bbcfcb3a88c4a465162f48d11c1169c801428ab2d3419e765476fa71e",
    "2ec32c4e1a145e9172367daf26b7c0cb88e05747a3e9f93b5f5de2d3e8bc0fce",
    "5d05fe274bbf5b4b2947128e86e18a69bd65620277792cbee19b421977976c2e",
)


def load(name):
    return zlib.decompress(base64.b64decode(b"".join((FIXTURES/name).read_bytes().split()),validate=True))


class NativeODSProgrammeXMLTests(unittest.TestCase):
    def archives(self):
        raw=load("libreoffice-25.2.3.2-programmes-ods-xml.zlib.b64")
        self.assertEqual(len(raw),29777)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "f6d49b1a50ff10f5029534a3f2b40092868a72a64718a387f72244002a3c70c3")
        styles=load("libreoffice-25.2.3.2-styles.xml.zlib.b64")
        self.assertEqual(hashlib.sha256(styles).hexdigest(),
                         "3d48dc1e4a9e86d143df9582398e6e6326c2af3ca7e0eb4e44a730fe9078ec89")
        pos=0
        for app,offset in ((GO,0),(PO,3)):
            parts=ods()
            for i,name in enumerate(PARTS,offset):
                body=raw[pos:pos+SIZES[i]]
                pos+=SIZES[i]
                self.assertEqual(hashlib.sha256(body).hexdigest(),DIGESTS[i])
                parts[name]=body
            parts["styles.xml"]=styles
            entries="".join('<manifest:file-entry manifest:full-path="'+name+
                            '" manifest:media-type="text/xml"/>'
                            for name in ("styles.xml","meta.xml","settings.xml"))
            parts[MANIFEST]=parts[MANIFEST].replace("</manifest:manifest>",
                                                     entries+"</manifest:manifest>")
            yield app,parts
        self.assertEqual(pos,len(raw))

    def test_native_xml_programmes_parity_and_provenance(self):
        for app,parts in self.archives():
            with self.subTest(app=app):
                data=pack(parts)
                r=ods_reader.read(data)
                self.assertEqual(r["classification"],"private_typed_cell_research",
                                 r["quarantineReason"])
                cells=r["sheets"][0]["cells"]
                rows=audit.PROGRAMMES[app]
                self.assertEqual(len(cells),28 if app==GO else 32)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells
                                  if c["kind"]=="date"],
                                 [(i,2,rows[i-1][1]) for i in (2,3,4)])
                result=audit.compare(data,"ods",app,scenario="programme")
                self.assertEqual(result["status"],"matched",result)
                self.assertEqual((result["claims"],result["fieldProofs"]),
                                 (2,24 if app==GO else 27))
                self.assertFalse(result["publicationAllowed"])

    def test_native_xml_worker_scope_and_metadata_count(self):
        for app,parts in self.archives():
            with self.subTest(app=app):
                data=pack(parts)
                mode="spreadsheet:ods:"+app+":discovery"
                r=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
                self.assertEqual(r["status"],"review",r["reason"])
                self.assertEqual((r["claims"],r["fieldProofs"]),(2,24 if app==GO else 27))
                self.assertFalse(r["publicationAllowed"])
                self.assertNotIn("Fixture Alpha",repr(r))
                self.assertNotIn("Conte fictif",repr(r))
                other=PO if app==GO else GO
                wrong=worker.research("spreadsheet:ods:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertIsNone(wrong["extractionDigest"])
                bad=dict(parts)
                count=28 if app==GO else 32
                bad["meta.xml"]=parts["meta.xml"].replace(
                    ('meta:cell-count="%d"'%count).encode(),b'meta:cell-count="10"')
                self.assertNotEqual(bad["meta.xml"],parts["meta.xml"])
                held=ods_reader.read(pack(bad))
                self.assertEqual(held["quarantineReason"],"spreadsheet_xml_ods_metadata")
                self.assertEqual(held["sheets"],[])

    def test_native_inherited_date_style_fail_closed(self):
        for app,parts in self.archives():
            raw=parts["content.xml"]
            # Real Calc output: column date default, header overrides it
            # with Default, date cells inherit the ISO date format.
            for old,new in (
                    (b'table:default-cell-style-name="ce1"',b'table:default-cell-style-name="Default"'),
                    (b'table:default-cell-style-name="ce1"',b'table:default-cell-style-name="ce99"'),
                    (b'table:style-name="Default" office:value-type="string"',b'office:value-type="string"'),
                    (b'table:style-name="Default" office:value-type="string"',b'table:style-name="ce1" office:value-type="string"'),
                    (b'office:value-type="date"',b'table:style-name="Default" office:value-type="date"'),
                    (b'office:value-type="date"',b'table:style-name="ce99" office:value-type="date"')):
                with self.subTest(app=app,old=old,new=new):
                    self.assertIn(old,raw)
                    changed=dict(parts)
                    changed["content.xml"]=raw.replace(old,new,1)
                    result=ods_reader.read(pack(changed))
                    self.assertEqual(result["quarantineReason"],"spreadsheet_xml_automatic_styles")
                    self.assertEqual(result["sheets"],[])
                    self.assertFalse(result["publicationAllowed"])
            # An explicit date style can safely override a neutral column.
            explicit=dict(parts)
            explicit["content.xml"]=raw.replace(
                b'table:default-cell-style-name="ce1"',b'table:default-cell-style-name="Default"',1
            ).replace(b'office:value-type="date"',b'table:style-name="ce1" office:value-type="date"')
            result=audit.compare(pack(explicit),"ods",app,scenario="programme")
            self.assertEqual(result["status"],"matched",result)

    @unittest.skipUnless(os.environ.get("ONDES_TEST_NATIVE_ODS")=="1",
                         "explicit native ODS producer test not requested")
    def test_complete_native_ods_optional(self):
        binary=shutil.which("libreoffice")
        self.assertIsNotNone(binary,"LibreOffice must already be installed")
        version=subprocess.run([binary,"--version"],capture_output=True,timeout=10,
                               check=True,shell=False)
        self.assertIn(b"25.2.3.2",version.stdout)
        for app in (GO,PO):
            with self.subTest(app=app), tempfile.TemporaryDirectory(prefix="ondes-ods-native-") as tmp:
                data=audit.generate("libreoffice","ods",app,Path(tmp),scenario="programme")
                result=audit.compare(data,"ods",app,scenario="programme")
                self.assertEqual(result["status"],"matched",result)
                self.assertEqual((result["claims"],result["fieldProofs"]),
                                 (2,24 if app==GO else 27))


if __name__=="__main__":
    unittest.main()
