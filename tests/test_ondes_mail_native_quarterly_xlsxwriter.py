"""Immutable native xlsxwriter quarterly fixtures; no optional runtime dependency.

Both archives are genuine, unmodified XLSX outputs from xlsxwriter 3.2.9,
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

FIXTURE=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"xlsxwriter-3.2.9-trimestre-go-po.xlsx.zlib.b64"
GO="grossesondes"
PO="ptitesondes"


class NativeQuarterlyXlsxWriterTests(unittest.TestCase):
    CASES=(
        (GO,0,6160,8,180,"a262f29d7a035790b669c416a00c9e2ecb9d65c7250df7a16b9160327044f70e"),
        (PO,6160,6293,9,200,"7e9eb74b11f8b6ec8e45a32f93f6fad9411fd8cb6c5e1e182d2e1600dd8eb9d9"),
    )

    def archives(self):
        encoded=b"".join(FIXTURE.read_bytes().split())
        self.assertEqual(len(encoded),9480)
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         "f69b54d7478c7d64d6ac2883543413025fa1831f77a00495e7d5c51b61496920")
        raw=zlib.decompress(base64.b64decode(encoded,validate=True))
        self.assertEqual(len(raw),12453)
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
