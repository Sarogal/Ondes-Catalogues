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


class LibreOfficeODSProducerFixtureTests(unittest.TestCase):
    def data(self):
        path=FIXTURE.parent/"libreoffice-25.2.3.2-go.ods.b64"
        data=base64.b64decode(b"".join(path.read_bytes().split()),validate=True)
        self.assertEqual(len(data),10753)
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "373edc0b0326efb846ed2fdd78a3787ad3b0acc8b5d77b0df9b06270c64e92c9")
        return data

    def test_exact_libreoffice_ods_fixture_bytes(self):
        import io
        import zipfile
        from scripts import ondes_mail_spreadsheet_zip as zip_gate
        with zipfile.ZipFile(io.BytesIO(self.data())) as archive:
            entries=archive.infolist()
            self.assertEqual(len(entries),15)
            self.assertEqual(entries[0].filename,"mimetype")
            self.assertEqual(archive.testzip(),None)
            self.assertEqual({i.filename for i in entries if i.is_dir()},
                             zip_gate.ODS_EMPTY_DIRECTORIES)
            self.assertEqual({i.filename for i in entries if i.flag_bits&8},
                             zip_gate.ODS_DESCRIPTOR_MEMBERS)
            self.assertEqual(hashlib.sha256(archive.read("content.xml")).hexdigest(),
                             "fec37d20f8c911f528ff50eb7d68bd08e8a41138141857829d01c006c3570e05")
            self.assertEqual(hashlib.sha256(archive.read("styles.xml")).hexdigest(),
                             "3d48dc1e4a9e86d143df9582398e6e6326c2af3ca7e0eb4e44a730fe9078ec89")

    def test_libreoffice_ods_full_workbook_parity(self):
        report=audit.compare(self.data(),"ods",GO)
        self.assertEqual(report["status"],"matched",report)
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])

    def test_libreoffice_ods_full_worker_protocol(self):
        mode="spreadsheet:ods:grossesondes:discovery"
        data=self.data()
        report=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
        self.assertEqual(report["status"],"review",report["reason"])
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(report))

    def test_libreoffice_ods_wrong_application_held(self):
        report=worker.research("spreadsheet:ods:ptitesondes:discovery",self.data())
        self.assertEqual(report["status"],"held")
        self.assertEqual(report["claims"],0)
        self.assertIsNone(report["extractionDigest"])


class LibreOfficeXLSProducerFixtureTests(unittest.TestCase):
    def data(self):
        from tests.test_ondes_mail_xls_cfb import CFBTests
        return CFBTests.libreoffice()

    def test_native_xls_full_event_and_provenance_parity(self):
        report=audit.compare(self.data(),"xls",GO)
        self.assertEqual(report["status"],"matched",report)
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])

    def test_native_xls_worker_and_wrong_application(self):
        data=self.data()
        mode="spreadsheet:xls:grossesondes:discovery"
        report=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
        self.assertEqual(report["status"],"review",report["reason"])
        self.assertEqual((report["claims"],report["fieldProofs"]),(1,5))
        self.assertFalse(report["publicationAllowed"])
        self.assertNotIn("Fixture Alpha",repr(report))
        wrong=worker.research("spreadsheet:xls:ptitesondes:discovery",data)
        self.assertEqual(wrong["status"],"held")
        self.assertEqual(wrong["claims"],0)
        self.assertIsNone(wrong["extractionDigest"])


if __name__=="__main__":
    unittest.main()
