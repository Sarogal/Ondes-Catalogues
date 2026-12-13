"""Authentic quarterly Calc XML members in a synthetic ODS envelope.

This is not a full native archive test. The complete native producer test
is opt-in in test_ondes_mail_native_ods_programme.
"""
import base64
import hashlib
from pathlib import Path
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
SIZES=(27423,628,4731,30145,628,4731)
DIGESTS=(
    "5280bccdd5bb46eebf90841798183bd5d26b1b9f2441b533bf7babedca180e15",
    "af8d8c9c2199759d8129d2f2b5033cfb6ff1d46655d955e26b98f3fa48f23dc8",
    "067d7bbb83f9b9115ed51670606c81b9f3f5cbe2d5b13671342c42c740b98e92",
    "de40c1f7f01514a74d7a0d34ca53b0a3e1fbb42da51a8d1f476a06e5c2fc85cb",
    "4730e52af2e71e1797522c95fe79544f5fc2528a4cc26217bcc285f29e26cd5e",
    "639aa9908fc0faa9d9c2ff8668eb0765b9b9aba96a8603b30490f5d8c68ea387",
)
MANIFEST="META-INF/manifest.xml"


class NativeQuarterlyODSXMLTests(unittest.TestCase):
    def archives(self):
        path=FIXTURES/"libreoffice-25.2.3.2-trimestre-ods-xml.zlib.b64"
        encoded=b"".join(path.read_bytes().split())
        self.assertEqual(len(encoded),6220)
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         "f098b5b8fbc7c369d8a0c4103d4d52d7900fc08c44b24c6794570fa7409573e1")
        raw=zlib.decompress(base64.b64decode(encoded,validate=True))
        self.assertEqual(len(raw),68286)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "d7a6da97f1ad24cdb336a6f53c5d84e1de2b88be11e238d0696ad45bfa263d54")
        styles=zlib.decompress(base64.b64decode(b"".join(
            (FIXTURES/"libreoffice-25.2.3.2-styles.xml.zlib.b64").read_bytes().split()),validate=True))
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

    def test_quarterly_native_xml_exact_parity(self):
        for app,parts in self.archives():
            with self.subTest(app=app):
                data=pack(parts)
                typed=ods_reader.read(data)
                self.assertEqual(typed["classification"],"private_typed_cell_research",
                                 typed["quarantineReason"])
                self.assertEqual(len(typed["sheets"]),1)
                cells=typed["sheets"][0]["cells"]
                rows=audit.QUARTERLY[app]
                expected=[(i,j,value) for i,row in enumerate(rows,1)
                          for j,value in enumerate(row,1)]
                self.assertEqual(len(cells),168 if app==GO else 189)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells],expected)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells
                                  if c["kind"]=="date"],
                                 [(i,2,row[1]) for i,row in enumerate(rows[1:],2)])
                self.assertFalse(typed["publicationAllowed"])
                result=audit.compare(data,"ods",app,scenario="trimestre")
                self.assertEqual(result["status"],"matched",result)
                self.assertEqual((result["claims"],result["fieldProofs"]),
                                 (18,180 if app==GO else 200))
                self.assertFalse(result["publicationAllowed"])

    def test_quarterly_native_xml_worker_and_metadata(self):
        for app,parts in self.archives():
            with self.subTest(app=app):
                data=pack(parts)
                mode="spreadsheet:ods:"+app+":discovery"
                raw=worker.encode(worker.research(mode,data))
                report=worker.validate(raw,mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),
                                 (18,180 if app==GO else 200))
                self.assertFalse(report["publicationAllowed"])
                for value in ("Fixture Alpha","Conte fictif","Salle A","Ville A"):
                    self.assertNotIn(value,raw)
                other=PO if app==GO else GO
                wrong=worker.research("spreadsheet:ods:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual((wrong["claims"],wrong["fieldProofs"]),(0,0))
                self.assertIsNone(wrong["extractionDigest"])
                self.assertFalse(wrong["publicationAllowed"])
                count=168 if app==GO else 189
                bad=dict(parts)
                bad["meta.xml"]=parts["meta.xml"].replace(
                    ('meta:cell-count="%d"'%count).encode(),b'meta:cell-count="10"')
                self.assertNotEqual(bad["meta.xml"],parts["meta.xml"])
                held=ods_reader.read(pack(bad))
                self.assertEqual(held["quarantineReason"],"spreadsheet_xml_ods_metadata")
                self.assertEqual(held["sheets"],[])
                self.assertFalse(held["publicationAllowed"])
