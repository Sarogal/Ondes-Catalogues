import io
import stat
import struct
import unittest
import warnings
import zipfile
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_zip as guard


XLSX=[(n,b"<fixture/>") for n in sorted(guard.XLSX_REQUIRED)]
ODS=[("mimetype",guard.ODS_MIME),("content.xml",b"<fixture/>"),
     ("META-INF/manifest.xml",b"<fixture/>")]


def package(entries,compression=zipfile.ZIP_STORED,comment=b""):
    stream=io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore",UserWarning)
        with zipfile.ZipFile(stream,"w",compression=compression) as z:
            z.comment=comment
            for name,data in entries:
                z.writestr(name,data)
    return stream.getvalue()


class SpreadsheetZipTests(unittest.TestCase):
    def held(self,data,kind="xlsx",reason=None):
        with self.assertRaises(guard.Held) as err:
            guard.preflight(data,kind)
        if reason:
            self.assertEqual(str(err.exception),reason)

    def test_xlsx_stored_and_deflated(self):
        for compression in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
            result=guard.preflight(package(XLSX,compression),"xlsx")
            self.assertEqual(result["memberCount"],4)
            self.assertTrue(result["containerPreflightOnly"])
            self.assertFalse(result["publicationAllowed"])
            self.assertNotIn("members",result)

    def test_ods_format(self):
        self.assertEqual(guard.preflight(package(ODS),"ods")["memberCount"],3)
        self.held(package(ODS),"xlsx","spreadsheet_zip_format")
        self.held(package(XLSX),"ods","spreadsheet_zip_format")

    def test_ods_mimetype_exact_first_stored(self):
        self.held(package(ODS[1:]+ODS[:1]),"ods","spreadsheet_zip_format")
        self.held(package(ODS,zipfile.ZIP_DEFLATED),"ods","spreadsheet_zip_format")
        self.held(package([("mimetype",b"fake")]+ODS[1:]),"ods","spreadsheet_zip_format")

    def test_path_traversal_and_aliases(self):
        for name in ("../escape","/absolute","xl/../x","xl\\a","C:/file",
                     "xl//a","xl/a.","xl/a ","xl/\u00e9.xml","xl/"):
            self.held(package(XLSX+[(name,b"x")]),reason="spreadsheet_zip_path")

    def test_duplicate_and_case_alias(self):
        for name in (XLSX[0][0],XLSX[0][0].upper()):
            self.held(package(XLSX+[(name,b"x")]),reason="spreadsheet_zip_duplicate")

    def test_active_member_paths(self):
        for name in ("xl/vbaProject.bin","xl/externalLinks/link.xml",
                     "xl/activeX/control.xml","xl/embeddings/file.xml",
                     "xl/connections.xml","xl/queryTables/table.xml","Basic/code.xml"):
            self.held(package(XLSX+[(name,b"x")]),reason="spreadsheet_zip_active_member")

    def test_symlink(self):
        info=zipfile.ZipInfo("xl/link.xml")
        info.create_system=3
        info.external_attr=(stat.S_IFLNK|0o777)<<16
        self.held(package(XLSX+[(info,b"/etc/passwd")]),reason="spreadsheet_zip_path")

    def test_ratio_and_entry_limit(self):
        data=package(XLSX+[("xl/big.xml",b"A"*200_000)],zipfile.ZIP_DEFLATED)
        self.held(data,reason="spreadsheet_zip_expansion")
        with patch.object(guard,"MAX_ENTRY_BYTES",9):
            self.held(package(XLSX),reason="spreadsheet_zip_expansion")

    def test_cumulative_budget(self):
        with patch.object(guard,"MAX_TOTAL_BYTES",25):
            self.held(package(XLSX),reason="spreadsheet_zip_expansion")

    def test_count_and_input_limits(self):
        with patch.object(guard,"MAX_ENTRIES",3):
            self.held(package(XLSX),reason="spreadsheet_zip_directory")
        self.held(b"0"*(guard.MAX_BYTES+1),reason="spreadsheet_zip_size")
        self.held(b"not zip",reason="spreadsheet_zip_size")

    def test_prefix_suffix_comment_and_truncation(self):
        data=package(XLSX)
        for value in (b"prefix"+data,data+b"suffix",data[:-1],package(XLSX,comment=b"comment")):
            self.held(value)

    def test_local_header_disagreement(self):
        data=bytearray(package(XLSX))
        data[30]=ord("Z")
        self.held(bytes(data))
        data=bytearray(package(XLSX))
        struct.pack_into("<L",data,22,1)
        self.held(bytes(data))

    def test_payload_crc(self):
        data=bytearray(package(XLSX))
        offset=30+len(XLSX[0][0])
        data[offset]^=1
        self.held(bytes(data),reason="spreadsheet_zip_integrity")

    def test_unsupported_method_and_flags(self):
        self.held(package(XLSX,zipfile.ZIP_BZIP2),reason="spreadsheet_zip_unsupported")
        data=bytearray(package(XLSX))
        central=data.index(b"PK\x01\x02")
        struct.pack_into("<H",data,central+8,1)
        self.held(bytes(data),reason="spreadsheet_zip_unsupported")

    @staticmethod
    def streaming_package(entries,compression=zipfile.ZIP_DEFLATED):
        class NonSeekable(io.BytesIO):
            def seek(self,*args):
                raise io.UnsupportedOperation("not seekable")
            def tell(self):
                raise io.UnsupportedOperation("not seekable")
        out=NonSeekable()
        with zipfile.ZipFile(out,"w",compression=compression) as archive:
            for name,data in entries:
                archive.writestr(name,data)
        return out.getvalue()

    def test_signed_streaming_deflate_xlsx(self):
        data=self.streaming_package(XLSX)
        self.assertEqual(guard.preflight(data,"xlsx")["memberCount"],4)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertTrue(all(i.flag_bits&8 for i in archive.infolist()))

    def test_descriptor_crc_size_and_signature_mismatch(self):
        original=self.streaming_package(XLSX)
        with zipfile.ZipFile(io.BytesIO(original)) as archive:
            info=archive.infolist()[0]
            offset=info.header_offset+30+len(info.filename)+info.compress_size
        self.assertEqual(original[offset:offset+4],b"PK\x07\x08")
        for field in (0,4,8,12):
            data=bytearray(original)
            data[offset+field]^=1
            self.held(bytes(data),reason="spreadsheet_zip_descriptor")

    def test_descriptor_nonzero_local_placeholders(self):
        original=self.streaming_package(XLSX)
        for offset in (14,18,22):
            data=bytearray(original)
            struct.pack_into("<L",data,offset,1)
            self.held(bytes(data),reason="spreadsheet_zip_descriptor")

    def test_streaming_stored_and_ods_remain_held(self):
        self.held(self.streaming_package(XLSX,zipfile.ZIP_STORED),
                  reason="spreadsheet_zip_descriptor")
        self.held(self.streaming_package(ODS),"ods","spreadsheet_zip_unsupported")

    def test_streaming_payload_still_integrity_checked(self):
        data=bytearray(self.streaming_package(XLSX))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info=archive.infolist()[0]
        offset=info.header_offset+30+len(info.filename)
        data[offset]^=0xff
        self.held(bytes(data))

    def test_streaming_expansion_limits_unchanged(self):
        data=self.streaming_package(XLSX+[("xl/big.xml",b"A"*200_000)])
        self.held(data,reason="spreadsheet_zip_expansion")

    def test_untrusted_xml_is_not_certified(self):
        # The envelope guard does not inspect XML declarations, formulas or
        # relationships: subsequent XML gates are mandatory.
        entries=[(n,b"<!DOCTYPE x><x/>" if n=="xl/workbook.xml" else d) for n,d in XLSX]
        result=guard.preflight(package(entries),"xlsx")
        self.assertTrue(result["containerPreflightOnly"])
        self.assertFalse(result["publicationAllowed"])

    def test_deflate_declared_size_lie(self):
        data=bytearray(package(XLSX,zipfile.ZIP_DEFLATED))
        central=data.index(b"PK\x01\x02")
        struct.pack_into("<L",data,22,1)
        struct.pack_into("<L",data,central+24,1)
        self.held(bytes(data),reason="spreadsheet_zip_inflate")


if __name__=="__main__":
    unittest.main()
