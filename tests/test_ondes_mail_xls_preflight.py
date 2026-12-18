import struct
import unittest
from unittest.mock import patch

from scripts import ondes_mail_xls_preflight as gate


def header():
    b=bytearray(1536)
    b[:8]=gate.MAGIC
    struct.pack_into("<5H",b,24,0x3e,3,0xfffe,9,6)
    struct.pack_into("<9I",b,40,0,1,1,0,4096,gate.END,0,gate.END,0)
    struct.pack_into("<109I",b,76,0,*([gate.FREE]*108))
    return b


def rec(code,data=b""):
    return struct.pack("<HH",code,len(data))+data


def bof(kind,version=0x0600):
    return rec(gate.BOF,struct.pack("<HH",version,kind)+bytes(12))


def bound(offset,name="Fixture",state=0,kind=0):
    raw=name.encode("latin-1")
    return rec(gate.BOUND,struct.pack("<IBBBB",offset,state,kind,len(raw),0)+raw)


def workbook(global_records=b"",sheet_records=b"",state=0,kind=0,
             offset_delta=0,sheet_type=0x0010,name="Fixture",extra=b""):
    start=bof(5)+global_records
    end=rec(gate.EOF)
    offset=len(start)+len(bound(0,name))+len(end)
    return (start+bound(offset+offset_delta,name,state,kind)+end+
            bof(sheet_type)+sheet_records+end+extra)


class XLSPreflightTests(unittest.TestCase):
    def held(self,fn,data,reason=None):
        with self.assertRaises(gate.Held) as err:
            fn(data)
        if reason:
            self.assertEqual(str(err.exception),reason)

    def test_header_only_not_sector_certification(self):
        r=gate.header_preflight(bytes(header()))
        self.assertTrue(r["headerPreflightOnly"])
        self.assertFalse(r["publicationAllowed"])

    def test_header_size_signature_profile(self):
        for data in (b"not xls",bytes(header())+b"x",bytes(1536)):
            self.held(gate.header_preflight,data)
        b=header()
        struct.pack_into("<H",b,26,4)
        self.held(gate.header_preflight,bytes(b),"xls_cfb_profile")

    def test_header_bad_fat_directory_references(self):
        for offset,value in ((48,0),(76,2),(80,1),(68,0),(72,1),(60,0)):
            b=header()
            struct.pack_into("<I",b,offset,value)
            self.held(gate.header_preflight,bytes(b))

    def test_header_mini_fat_conflict(self):
        b=header()
        struct.pack_into("<2I",b,60,1,1)
        self.held(gate.header_preflight,bytes(b),"xls_cfb_difat")

    def test_biff_minimal_aggregate(self):
        r=gate.stream_preflight(workbook(sheet_records=rec(0x0203,bytes(14))))
        self.assertEqual(r["sheetCount"],1)
        self.assertEqual(r["recordCount"],6)
        self.assertTrue(r["recordPreflightOnly"])
        self.assertFalse(r["publicationAllowed"])
        self.assertNotIn("Fixture",str(r))

    def test_padding_and_trailing_nonzero(self):
        self.assertEqual(gate.stream_preflight(workbook(extra=bytes(20)))["sheetCount"],1)
        self.held(gate.stream_preflight,workbook(extra=b"x"),"xls_biff_truncated")

    def test_active_records_rejected_even_with_cache(self):
        for code in (0x0006,0x0206,0x0406,0x0221,0x04bc,0x002f,
                     0x0017,0x01ae,0x0018,0x005d,0x01b8):
            self.held(gate.stream_preflight,workbook(sheet_records=rec(code,bytes(24))),
                      "xls_biff_active_record")

    def test_unknown_and_continue(self):
        for code in (0xffff,0x003c):
            self.held(gate.stream_preflight,workbook(global_records=rec(code)),
                      "xls_biff_unknown_record")

    def test_libreoffice_exact_passive_defaults(self):
        # Independent literal transcription of the observed native records.
        globals_={
            0x00c1:"0000",0x01c0:"",0x01af:"0000",0x0160:"0000",
            0x0863:"630800000000000000000000150000000000000002",
        }
        sheet={
            0x000c:"6400",0x000f:"0100",0x0011:"0000",
            0x0010:"fca9f1d24d62503f",0x005f:"0100",
            0x0080:"0000000000000000",0x0082:"0100",
            0x0083:"0000",0x0084:"0000",
            0x0867:"670800000000000000000000020001ffffffff00000000",
        }
        g=b"".join(rec(k,bytes.fromhex(v)) for k,v in globals_.items())
        s=b"".join(rec(k,bytes.fromhex(v)) for k,v in sheet.items())
        facts=gate.stream_preflight(workbook(global_records=g,sheet_records=s))
        self.assertEqual(facts["recordCount"],20)
        self.assertFalse(facts["publicationAllowed"])
        for scope,values in (("globals",globals_),("sheet",sheet)):
            for code,hexval in values.items():
                payload=bytes.fromhex(hexval)
                wrong=bytes([payload[0]^1])+payload[1:] if payload else b"x"
                for record in (rec(code,wrong),rec(code,payload+b"\x00"),
                               rec(code,payload)*2):
                    with self.subTest(scope=scope,code=code):
                        args={"global_records" if scope=="globals" else "sheet_records":record}
                        self.held(gate.stream_preflight,workbook(**args),
                                  "xls_biff_passive_default")
        for code in (0x00c1,0x01c0,0x01af,0x0160,0x0863):
            self.held(gate.stream_preflight,workbook(sheet_records=rec(code,bytes.fromhex(globals_[code]))),
                      "xls_biff_unknown_record")
        for code in (0x0082,0x0867):
            self.held(gate.stream_preflight,workbook(global_records=rec(code,bytes.fromhex(sheet[code]))),
                      "xls_biff_unknown_record")
        for code in (0x00eb,0x00ec,0x005d,0x0006):
            self.held(gate.stream_preflight,workbook(global_records=g,
                      sheet_records=s+rec(code,b"")),"xls_biff_active_record")

    def test_libreoffice_original_drawing_pair_exact_and_bound(self):
        from tests.test_ondes_mail_xls_cfb import CFBTests
        from scripts import ondes_mail_xls_cfb as cfb
        stream,_=cfb.workbook_bytes(CFBTests.libreoffice())
        # Fixed positions in the SHA-256 verified original fixture.
        self.assertEqual(struct.unpack_from("<HH",stream,1030),(0x00eb,90))
        self.assertEqual(struct.unpack_from("<HH",stream,1847),(0x00ec,80))
        self.assertEqual(gate.stream_preflight(stream)["recordCount"],108)
        for start,size in ((1034,90),(1851,80)):
            for offset in range(start,start+size):
                b=bytearray(stream)
                b[offset]^=1
                self.held(gate.stream_preflight,bytes(b),"xls_biff_active_record")
        # Replace either record with an otherwise allowed record, retaining
        # framing and sheet offsets. The remaining pair cannot pass.
        for start in (1030,1847):
            b=bytearray(stream)
            struct.pack_into("<H",b,start,0x005c if start==1030 else 0x001d)
            self.held(gate.stream_preflight,bytes(b))
        for start in (1018+4,1124,1833,1931):
            b=bytearray(stream)
            b[start]^=1
            self.held(gate.stream_preflight,bytes(b))

    def test_libreoffice_drawing_pair_rejects_reuse_and_wrong_order(self):
        group=rec(0x00eb,gate.LO_DRAWING_GROUP)
        drawing=rec(0x00ec,gate.LO_DRAWING)
        tail=rec(0x01c1,bytes.fromhex("c1010000548d0100"))
        sst=rec(0x00fc,bytes(8))
        cell=rec(0x00fd,bytes(10))
        window=rec(0x023e,bytes(18))
        # The observed group must follow the sole declared BoundSheet.
        # The synthetic builder declares it after global_records, so
        # build the explicit framing here.
        def pair(g,s,second=False):
            prefix=bof(5)
            stop=rec(gate.EOF)
            n=2 if second else 1
            offset=len(prefix)+len(g)+len(stop)+len(bound(0))*n
            one=bof(0x0010)+s+stop
            bounds=bound(offset)
            if second:
                bounds+=bound(offset+len(one),name="Another")
            return prefix+bounds+g+stop+one+(bof(0x0010)+stop if second else b"")
        self.assertEqual(gate.stream_preflight(pair(tail+group+sst,cell+drawing+window))["sheetCount"],1)
        for g,s in (
                (group+sst,cell+drawing+window),
                (tail+group,cell+drawing+window),
                (tail+group+sst,cell+window),
                (tail+sst,cell+drawing+window),
                (tail+group+sst+tail+group+sst,cell+drawing+window),
                (tail+group+sst,cell+drawing+window+cell+drawing+window),
                (tail+group+sst,drawing+window),
                (tail+group+sst,cell+drawing),
                (tail+group+sst,cell+drawing+window+rec(0x005d,b"")),
                (tail+group+sst,cell+drawing+window+rec(0x0006,b"")),
                (tail+group+sst,cell+drawing+window+rec(0x003c,b""))):
            self.held(gate.stream_preflight,pair(g,s))
        self.held(gate.stream_preflight,pair(tail+group+sst,cell+drawing+window,True))

    def test_hidden_and_macro_sheet(self):
        for state,kind in ((1,0),(2,0),(0,1),(0,2),(0,6)):
            self.held(gate.stream_preflight,workbook(state=state,kind=kind),
                      "xls_biff_hidden_or_active_sheet")
        self.held(gate.stream_preflight,workbook(sheet_type=0x0040),
                  "xls_biff_hidden_or_active_sheet")

    def test_sheet_pointer_mismatch(self):
        self.held(gate.stream_preflight,workbook(offset_delta=1),"xls_biff_sheet_binding")

    def test_version_and_nested_bof(self):
        self.held(gate.stream_preflight,bof(5,0x0500),"xls_biff_version")
        self.held(gate.stream_preflight,workbook(sheet_records=bof(0x0010)),"xls_biff_substream")

    def test_truncation_missing_eof_and_record_limits(self):
        self.held(gate.stream_preflight,workbook()[:-1],"xls_biff_truncated")
        self.held(gate.stream_preflight,workbook()[:-4],"xls_biff_substream")
        with patch.object(gate,"MAX_RECORDS",2):
            self.held(gate.stream_preflight,workbook(),"xls_biff_limit")
        self.held(gate.stream_preflight,workbook(sheet_records=rec(0x0203,bytes(8225))),
                  "xls_biff_limit")

    def test_duplicate_sheet_binding(self):
        prefix=bof(5)
        end=rec(gate.EOF)
        start=len(prefix)+2*len(bound(0))+len(end)
        s=bof(0x0010)+end
        b=prefix+bound(start)+bound(start+len(s))+end+s+s
        self.held(gate.stream_preflight,b,"xls_biff_sheet_binding")

    def test_invalid_sheet_name(self):
        self.held(gate.stream_preflight,workbook(name="Bad/Name"),"xls_biff_sheet")

    def test_no_semantic_payload_certification(self):
        r=gate.stream_preflight(workbook(sheet_records=rec(0x0203,b"x")))
        self.assertTrue(r["recordPreflightOnly"])
        self.assertFalse(r["publicationAllowed"])


if __name__=="__main__":
    unittest.main()
