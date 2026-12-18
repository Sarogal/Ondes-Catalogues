"""Immutable native libreoffice quarterly fixtures; no optional runtime dependency.

Both archives are genuine, unmodified XLSX outputs from libreoffice 25.2.3.2,
with 21 rows (one header, 20 announcements, 18 unique events) each.
Only fixed, fictional data from the quarterly office audit scenario.
"""
import base64
import hashlib
import io
from pathlib import Path
import unittest
import zipfile
import zlib

from scripts import ondes_mail_spreadsheet_office_audit as audit
from scripts import ondes_mail_spreadsheet_worker as worker
from scripts import ondes_mail_xlsx_typed as xlsx

FIXTURE=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"libreoffice-25.2.3.2-trimestre-go-po.xlsx.zlib.b64"
GO="grossesondes"
PO="ptitesondes"


class NativeQuarterlyLibreOfficeTests(unittest.TestCase):
    CASES=(
        (GO,0,6597,8,180,"5216ffaeaf08efe787b48d63b8dd7e2ab7e4f01bfa802d5e3dc63994888a6eff"),
        (PO,6597,6758,9,200,"23e6998e8f8c4e5e5ae68b3f4771459ffcf29f9d53c5d60a2db70659b88eab4b"),
    )

    def archives(self):
        encoded=b"".join(FIXTURE.read_bytes().split())
        self.assertEqual(len(encoded),10996)
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         "f6a3ee9cc9e4632d81007c04ab2cebf6666506a82438af908156b248f21039ba")
        raw=zlib.decompress(base64.b64decode(encoded,validate=True))
        self.assertEqual(len(raw),13355)
        for app,offset,size,width,proofs,digest in self.CASES:
            data=raw[offset:offset+size]
            self.assertEqual(len(data),size)
            self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
            yield app,data,width,proofs

    def test_native_quarterly_integrity_and_exact_parity(self):
        for app,data,width,proofs in self.archives():
            with self.subTest(app=app):
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertIn("xl/worksheets/sheet1.xml",archive.namelist())
                    self.assertIn("xl/sharedStrings.xml",archive.namelist())
                    self.assertEqual(len(archive.infolist()),10)
                    from xml.etree import ElementTree as ET
                    ns="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
                    root=ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
                    numeric_dates=[c for c in root.iter(ns+"c")
                                   if c.get("r") in {"B"+str(i) for i in range(2,22)}]
                    self.assertEqual(len(numeric_dates),20)
                    self.assertTrue(all(c.get("t")=="n" and c.get("s") is not None
                                        for c in numeric_dates))
                typed=xlsx.read(data)
                self.assertEqual(typed["classification"],"private_typed_cell_research",
                                 typed["quarantineReason"])
                self.assertEqual(len(typed["sheets"]),1)
                cells=typed["sheets"][0]["cells"]
                expected=[(i,j,value) for i,row in enumerate(audit.QUARTERLY[app],1)
                          for j,value in enumerate(row,1)]
                self.assertEqual(len(expected),21*width)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells],expected)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells
                                  if c["kind"]=="date"],
                                 [(i,2,row[1]) for i,row in enumerate(audit.QUARTERLY[app][1:],2)])
                self.assertFalse(typed["publicationAllowed"])
                result=audit.compare(data,"xlsx",app,scenario="trimestre")
                self.assertEqual(result["status"],"matched",result)
                self.assertEqual((result["claims"],result["fieldProofs"]),(18,proofs))
                self.assertFalse(result["publicationAllowed"])

    def test_native_quarterly_worker_scope_and_no_payload(self):
        for app,data,_,proofs in self.archives():
            with self.subTest(app=app):
                mode="spreadsheet:xlsx:"+app+":discovery"
                raw=worker.encode(worker.research(mode,data))
                report=worker.validate(raw,mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),(18,proofs))
                self.assertFalse(report["publicationAllowed"])
                for value in ("Fixture Alpha","Conte fictif","Salle A","Ville A"):
                    self.assertNotIn(value,raw)
                other=PO if app==GO else GO
                wrong=worker.research("spreadsheet:xlsx:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual((wrong["claims"],wrong["fieldProofs"]),(0,0))
                self.assertIsNone(wrong["extractionDigest"])
                self.assertFalse(wrong["publicationAllowed"])
                self.assertEqual(audit.compare(data,"xlsx",other,scenario="trimestre")["status"],"held")
