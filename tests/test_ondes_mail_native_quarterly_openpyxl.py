"""Immutable native openpyxl quarterly fixtures; no optional runtime dependency.

Both archives are genuine, unmodified XLSX outputs from openpyxl 3.1.5,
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

FIXTURE=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"openpyxl-3.1.5-trimestre-go-po.xlsx.zlib.b64"
GO="grossesondes"
PO="ptitesondes"


class NativeQuarterlyOpenpyxlTests(unittest.TestCase):
    CASES=(
        (GO,0,5758,8,180,"62c80c1da9e832dfdf24655d5e733959cdcbe2ee180cfb35720121134c2d5f37"),
        (PO,5758,5921,9,200,"e139476243c6f559991d75c3cc0d9c74c50909968b22a1ce6636634d474e2c52"),
    )

    def archives(self):
        encoded=b"".join(FIXTURE.read_bytes().split())
        self.assertEqual(len(encoded),8944)
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         "72f42fd58a92dd03f52bf1ce1782a1a5fdcd260cc8f7121269de69808e64ebd4")
        raw=zlib.decompress(base64.b64decode(encoded,validate=True))
        self.assertEqual(len(raw),11679)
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
                typed=xlsx.read(data)
                self.assertEqual(typed["classification"],"private_typed_cell_research",
                                 typed["quarantineReason"])
                self.assertEqual(len(typed["sheets"]),1)
                cells=typed["sheets"][0]["cells"]
                expected=[(i,j,value) for i,row in enumerate(audit.QUARTERLY[app],1)
                          for j,value in enumerate(row,1)]
                self.assertEqual(len(expected),21*width)
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells],expected)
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
