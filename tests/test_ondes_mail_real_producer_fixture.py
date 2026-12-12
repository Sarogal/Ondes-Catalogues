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


class NativeXLSProgrammeTests(unittest.TestCase):
    CASES=(
        ("go","grossesondes",28,24,"2b0ef49883cf651895751e2935e78260bd2a110ffc885991264b42d12a0cb4b9"),
        ("po","ptitesondes",32,27,"47a62759fb4b8c40e7ba9f7f8a5820ef467ddd97ec1a26862c18d20455085a2c"),
    )

    def data(self,short,sha):
        import zlib
        path=FIXTURE.parent/("libreoffice-25.2.3.2-programme-"+short+".xls.zlib.b64")
        data=zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        self.assertEqual(len(data),6144)
        self.assertEqual(hashlib.sha256(data).hexdigest(),sha)
        return data

    def test_native_programme_exact_parity(self):
        from scripts import ondes_mail_xls_cells as xls
        for short,app,cell_count,proofs,sha in self.CASES:
            with self.subTest(app=app):
                data=self.data(short,sha)
                report=audit.compare(data,"xls",app,scenario="programme")
                self.assertEqual(report["status"],"matched",report)
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])
                typed=xls.read(data)
                self.assertEqual(typed["classification"],"private_typed_cell_research",
                                 typed["quarantineReason"])
                self.assertEqual(len(typed["sheets"]),1)
                self.assertEqual(len(typed["sheets"][0]["cells"]),cell_count)
                self.assertEqual(sum(c["kind"]=="date" for c in typed["sheets"][0]["cells"]),3)

    def test_native_programme_worker_and_scope(self):
        for short,app,_,proofs,sha in self.CASES:
            with self.subTest(app=app):
                data=self.data(short,sha)
                mode="spreadsheet:xls:"+app+":discovery"
                report=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])
                self.assertNotIn("Fixture Alpha",repr(report))
                self.assertNotIn("Conte fictif",repr(report))
                other="ptitesondes" if app==GO else GO
                wrong=worker.research("spreadsheet:xls:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual(wrong["claims"],0)
                self.assertIsNone(wrong["extractionDigest"])


class NativeOpenpyxlProgrammeTests(unittest.TestCase):
    CASES=(
        ("grossesondes",0,5047,28,24,"6174ceb44812a280a26182a4692447ec4e87ded0a474213da9f6f90f9960e1d8"),
        ("ptitesondes",5047,5104,32,27,"d1ea90c3f5ca46cb3ddc5a69fea7553afdf608b38a09bcb3aa25ed40ebf13251"),
    )

    def data(self,offset,size,digest):
        import zlib
        path=FIXTURE.parent/"openpyxl-3.1.5-programmes-go-po.xlsx.zlib.b64"
        raw=zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        self.assertEqual(len(raw),10151)
        data=raw[offset:offset+size]
        self.assertEqual(len(data),size)
        self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
        return data

    def test_native_programmes_integrity_and_parity(self):
        import io
        import zipfile
        from scripts import ondes_mail_xlsx_typed as xlsx
        for app,offset,size,count,proofs,digest in self.CASES:
            with self.subTest(app=app):
                data=self.data(offset,size,digest)
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(len(archive.infolist()),9)
                result=xlsx.read(data)
                self.assertEqual(result["classification"],"private_typed_cell_research",
                                 result["quarantineReason"])
                self.assertEqual(len(result["sheets"]),1)
                self.assertEqual(len(result["sheets"][0]["cells"]),count)
                report=audit.compare(data,"xlsx",app,scenario="programme")
                self.assertEqual(report["status"],"matched",report)
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])

    def test_native_programmes_worker_and_scope(self):
        for app,offset,size,_,proofs,digest in self.CASES:
            with self.subTest(app=app):
                data=self.data(offset,size,digest)
                mode="spreadsheet:xlsx:"+app+":discovery"
                report=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])
                self.assertNotIn("Fixture Alpha",repr(report))
                self.assertNotIn("Conte fictif",repr(report))
                other="ptitesondes" if app==GO else GO
                wrong=worker.research("spreadsheet:xlsx:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual(wrong["claims"],0)
                self.assertIsNone(wrong["extractionDigest"])


class NativeXlsxWriterProgrammeTests(unittest.TestCase):
    CASES=(
        ("grossesondes",0,5509,28,24,"326d695b02b555f5c1475154ed967040e64c9d1601e5f906d73bcdfacb2f4ae1"),
        ("ptitesondes",5509,5572,32,27,"27e628c565226e2e9df0d89786fc9a5ee7b66544d9102e7cf2ea0e028682794e"),
    )

    def data(self,offset,size,digest):
        import zlib
        path=FIXTURE.parent/"xlsxwriter-3.2.9-programmes-go-po.xlsx.zlib.b64"
        raw=zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        self.assertEqual(len(raw),11081)
        data=raw[offset:offset+size]
        self.assertEqual(len(data),size)
        self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
        return data

    def test_native_programmes_shared_strings_and_parity(self):
        import io
        import zipfile
        from scripts import ondes_mail_xlsx_typed as xlsx
        for app,offset,size,count,proofs,digest in self.CASES:
            with self.subTest(app=app):
                data=self.data(offset,size,digest)
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(len(archive.infolist()),10)
                    self.assertIn("xl/sharedStrings.xml",archive.namelist())
                result=xlsx.read(data)
                self.assertEqual(result["classification"],"private_typed_cell_research",
                                 result["quarantineReason"])
                self.assertEqual(len(result["sheets"]),1)
                self.assertEqual(len(result["sheets"][0]["cells"]),count)
                report=audit.compare(data,"xlsx",app,scenario="programme")
                self.assertEqual(report["status"],"matched",report)
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])

    def test_native_programmes_worker_and_scope(self):
        for app,offset,size,_,proofs,digest in self.CASES:
            with self.subTest(app=app):
                data=self.data(offset,size,digest)
                mode="spreadsheet:xlsx:"+app+":discovery"
                report=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])
                self.assertNotIn("Fixture Alpha",repr(report))
                self.assertNotIn("Conte fictif",repr(report))
                other="ptitesondes" if app==GO else GO
                wrong=worker.research("spreadsheet:xlsx:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual(wrong["claims"],0)
                self.assertIsNone(wrong["extractionDigest"])


class NativeLibreOfficeXLSXProgrammeTests(unittest.TestCase):
    CASES=(
        ("grossesondes",0,5862,28,24,"0d107931a7c2421619323fd1de1a16a389b351878aebf28755e29c0aa30e0563"),
        ("ptitesondes",5862,5935,32,27,"760ee1e68a2236b8d4e6089000e2467f38d30987934fcc36869d3d60b04db435"),
    )

    def data(self,offset,size,digest):
        import zlib
        path=FIXTURE.parent/"libreoffice-25.2.3.2-programmes-go-po.xlsx.zlib.b64"
        raw=zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        self.assertEqual(len(raw),11797)
        data=raw[offset:offset+size]
        self.assertEqual(len(data),size)
        self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
        return data

    def test_native_programmes_dates_and_parity(self):
        import io
        import zipfile
        from scripts import ondes_mail_xlsx_typed as xlsx
        for app,offset,size,count,proofs,digest in self.CASES:
            with self.subTest(app=app):
                data=self.data(offset,size,digest)
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(len(archive.infolist()),10)
                    self.assertIn("xl/sharedStrings.xml",archive.namelist())
                result=xlsx.read(data)
                self.assertEqual(result["classification"],"private_typed_cell_research",
                                 result["quarantineReason"])
                self.assertEqual(len(result["sheets"]),1)
                cells=result["sheets"][0]["cells"]
                self.assertEqual(len(cells),count)
                expected=audit.PROGRAMMES[app]
                self.assertEqual([(c["row"],c["column"],c["value"]) for c in cells if c["kind"]=="date"],
                                 [(row,2,expected[row-1][1]) for row in (2,3,4)])
                report=audit.compare(data,"xlsx",app,scenario="programme")
                self.assertEqual(report["status"],"matched",report)
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])

    def test_native_programmes_worker_and_scope(self):
        for app,offset,size,_,proofs,digest in self.CASES:
            with self.subTest(app=app):
                data=self.data(offset,size,digest)
                mode="spreadsheet:xlsx:"+app+":discovery"
                report=worker.validate(worker.encode(worker.research(mode,data)),mode,data)
                self.assertEqual(report["status"],"review",report["reason"])
                self.assertEqual((report["claims"],report["fieldProofs"]),(2,proofs))
                self.assertFalse(report["publicationAllowed"])
                self.assertNotIn("Fixture Alpha",repr(report))
                self.assertNotIn("Conte fictif",repr(report))
                other="ptitesondes" if app==GO else GO
                wrong=worker.research("spreadsheet:xlsx:"+other+":discovery",data)
                self.assertEqual(wrong["status"],"held")
                self.assertEqual(wrong["claims"],0)
                self.assertIsNone(wrong["extractionDigest"])


if __name__=="__main__":
    unittest.main()
