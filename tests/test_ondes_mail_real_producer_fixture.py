"""Exact producer-generated XLSX fixture, no optional dependencies required."""
import base64
import hashlib
from pathlib import Path
import unittest

from scripts import ondes_mail_spreadsheet_office_audit as audit
from scripts import ondes_mail_spreadsheet_worker as worker

FIXTURE=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"openpyxl-3.1.5-go.xlsx.b64"
SHA256="3bc0301b91a858602f90f444a779a0c691221ce4a1c354fabbcdea0fd585df0f"
GO="grossesondes"
MODE="spreadsheet:xlsx:grossesondes:discovery"


def load_fixture():
    return base64.b64decode(b"".join(FIXTURE.read_bytes().split()),validate=True)


class RealProducerFixtureTests(unittest.TestCase):
    def test_exact_fixture_bytes(self):
        data=load_fixture()
        self.assertEqual(len(data),4940)
        self.assertEqual(hashlib.sha256(data).hexdigest(),SHA256)

    def test_full_openpyxl_workbook_parity(self):
        data=load_fixture()
        self.assertEqual(hashlib.sha256(data).hexdigest(),SHA256)
        report=audit.compare(data,"xlsx",GO)
        self.assertEqual(report["status"],"matched",report)
        self.assertEqual(report["claims"],1)
        self.assertEqual(report["fieldProofs"],5)
        self.assertFalse(report["publicationAllowed"])

    def test_full_workbook_worker_protocol(self):
        data=load_fixture()
        report=worker.validate(worker.encode(worker.research(MODE,data)),MODE,data)
        self.assertEqual(report["status"],"review",report["reason"])
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(report))

    def test_full_workbook_wrong_application_held(self):
        data=load_fixture()
        report=worker.research("spreadsheet:xlsx:ptitesondes:discovery",data)
        self.assertEqual(report["status"],"held")
        self.assertEqual(report["claims"],0)
        self.assertIsNone(report["extractionDigest"])


class XlsxWriterProducerFixtureTests(unittest.TestCase):
    def data(self):
        path=FIXTURE.parent/"xlsxwriter-3.2.9-go.xlsx.b64"
        data=base64.b64decode(b"".join(path.read_bytes().split()),validate=True)
        self.assertEqual(len(data),5385)
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "96f9fb5a9d96ce9c822606b10a6d27c22a6bcbea1728d63470adbd96a51f771d")
        return data

    def test_exact_xlsxwriter_fixture_bytes(self):
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(self.data())) as archive:
            self.assertIn("xl/sharedStrings.xml",archive.namelist())
            self.assertEqual(len(archive.namelist()),10)

    def test_xlsxwriter_workbook_parity(self):
        report=audit.compare(self.data(),"xlsx",GO)
        self.assertEqual(report["status"],"matched",report)
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])

    def test_xlsxwriter_worker_protocol(self):
        data=self.data()
        report=worker.validate(worker.encode(worker.research(MODE,data)),MODE,data)
        self.assertEqual(report["status"],"review",report["reason"])
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(report))

    def test_xlsxwriter_wrong_application_held(self):
        report=worker.research("spreadsheet:xlsx:ptitesondes:discovery",self.data())
        self.assertEqual(report["status"],"held")
        self.assertEqual(report["claims"],0)
        self.assertIsNone(report["extractionDigest"])


class LibreOfficeProducerFixtureTests(unittest.TestCase):
    def data(self):
        path=FIXTURE.parent/"libreoffice-25.2.3.2-go.xlsx.b64"
        data=base64.b64decode(b"".join(path.read_bytes().split()),validate=True)
        self.assertEqual(len(data),5678)
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "a22b6e50ad1572b060152b87f870aae383ae26e533381d0b3387537f4ffd1124")
        return data

    def test_exact_libreoffice_fixture_bytes(self):
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(self.data())) as archive:
            self.assertEqual(len(archive.infolist()),10)
            self.assertTrue(all(info.flag_bits==0x808 for info in archive.infolist()))
            self.assertIn("xl/sharedStrings.xml",archive.namelist())
            self.assertIn(b'<c r="B2" s="1" t="n"><v>46508</v></c>',
                          archive.read("xl/worksheets/sheet1.xml"))

    def test_libreoffice_workbook_parity(self):
        report=audit.compare(self.data(),"xlsx",GO)
        self.assertEqual(report["status"],"matched",report)
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])

    def test_libreoffice_worker_protocol(self):
        data=self.data()
        report=worker.validate(worker.encode(worker.research(MODE,data)),MODE,data)
        self.assertEqual(report["status"],"review",report["reason"])
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(report))

    def test_libreoffice_wrong_application_held(self):
        report=worker.research("spreadsheet:xlsx:ptitesondes:discovery",self.data())
        self.assertEqual(report["status"],"held")
        self.assertEqual(report["claims"],0)
        self.assertIsNone(report["extractionDigest"])


if __name__=="__main__":
    unittest.main()
