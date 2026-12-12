import struct
import unittest

from scripts import ondes_mail_xls_preflight as gate
from scripts import ondes_mail_xls_cfb as cfb
from tests.test_ondes_mail_xls_preflight import workbook,rec

F=gate.FREE
E=gate.END


def entry(name,kind,start,size,child=F):
    raw=bytearray(128)
    text=(name+"\x00").encode("utf-16-le")
    raw[:len(text)]=text
    struct.pack_into("<HBBIII",raw,64,len(text),kind,1,F,F,child)
    struct.pack_into("<IQ",raw,116,start,size)
    return bytes(raw)


def pack(stream=None,mini=True):
    stream=workbook() if stream is None else stream
    if mini:
        size=len(stream)
        units=(size+63)//64
        root_size=units*64
        assert root_size<=512
        sectors=[None,None,None,stream.ljust(512,b"\x00")]
        fat=[cfb.FAT,E,E,E]
        mf=[i+1 for i in range(units-1)]+[E]
        sectors[2]=struct.pack("<128I",*(mf+[F]*(128-len(mf))))
        root=entry("Root Entry",5,3,root_size,1)
        book=entry("Workbook",2,0,size)
        first_mini,mini_count=2,1
    else:
        stream=stream.ljust(max(4096,len(stream)),b"\x00")
        size=len(stream)
        blocks=(size+511)//512
        sectors=[None,None]+[stream[i*512:(i+1)*512].ljust(512,b"\x00")
                             for i in range(blocks)]
        fat=[cfb.FAT,E]+list(range(3,2+blocks))+[E]
        root=entry("Root Entry",5,E,0,1)
        book=entry("Workbook",2,2,size)
        first_mini,mini_count=E,0
    sectors[0]=struct.pack("<128I",*(fat+[F]*(128-len(fat))))
    sectors[1]=(root+book).ljust(512,b"\x00")
    h=bytearray(512)
    h[:8]=gate.MAGIC
    struct.pack_into("<5H",h,24,0x3e,3,0xfffe,9,6)
    struct.pack_into("<9I",h,40,0,1,1,0,4096,first_mini,mini_count,E,0)
    struct.pack_into("<109I",h,76,0,*([F]*108))
    return bytes(h)+b"".join(sectors)


def edit(body,offset,fmt,*values):
    b=bytearray(body)
    struct.pack_into(fmt,b,offset,*values)
    return bytes(b)


class CFBTests(unittest.TestCase):
    def held(self,body,reason=None):
        with self.assertRaises(gate.Held) as err:
            cfb.preflight(body)
        if reason:
            self.assertEqual(str(err.exception),reason)

    @staticmethod
    def libreoffice():
        import base64
        import hashlib
        from pathlib import Path
        import zlib
        path=Path(__file__).parent/"fixtures"/"ondes_mail_office"/"libreoffice-25.2.3.2-go.xls.zlib.b64"
        data=zlib.decompress(base64.b64decode(b"".join(path.read_bytes().split()),validate=True))
        if len(data)!=5632 or hashlib.sha256(data).hexdigest()!=(
                "0cfbe59daa9dce6958ca348346e343725c4dcf72fdc5b5da671b0bd392fd55b6"):
            raise AssertionError("fixture integrity")
        return data

    def test_original_libreoffice_cfb_exact_workbook(self):
        import hashlib
        b=self.libreoffice()
        stream,storage=cfb.workbook_bytes(b)
        self.assertEqual((len(stream),storage),(2003,"mini"))
        self.assertEqual(hashlib.sha256(stream).hexdigest(),
                         "8ad1fc884a1dee73b9f6769e216863cba1b61822cfa12080e5bc63b2f32705c8")
        facts=cfb.preflight(b)
        self.assertEqual((facts["sheetCount"],facts["recordCount"]),(1,108))
        self.assertTrue(facts["recordPreflightOnly"])
        self.assertFalse(facts["publicationAllowed"])

    def test_libreoffice_cfb_does_not_admit_other_metadata(self):
        b=self.libreoffice()
        for offset,fmt,value in (
                (24,"<H",0x3e),
                (4608+80,"<B",0),
                (4736+68,"<I",F),
                (4864+116,"<I",0),
                (4864+120,"<Q",74),
                (5376+68,"<I",0),
                (2048+32*64+1,"<B",0xff),
                (2048+34*64+4,"<B",1),
                (2048+35*64+20,"<B",1),
                (2048+38*64+20,"<B",1),
                (2048+32*64+73,"<B",1),
                (1024+10,"<B",1),
                (512+4,"<I",E)):
            with self.subTest(offset=offset):
                with self.assertRaises(gate.Held):
                    cfb.workbook_bytes(edit(b,offset,fmt,value))
        with self.assertRaises(gate.Held):
            cfb.workbook_bytes(edit(pack(),24,"<H",0x3b))

    def test_regular_and_mini_are_bound_to_biff(self):
        for mini in (True,False):
            r=cfb.preflight(pack(mini=mini))
            self.assertEqual(r["storage"],"mini" if mini else "regular")
            self.assertEqual(r["sheetCount"],1)
            self.assertFalse(r["publicationAllowed"])
            self.assertNotIn("Fixture",str(r))

    def test_exact_stream_bytes(self):
        data=workbook(sheet_records=rec(0x0203,bytes(14)))
        self.assertEqual(cfb.workbook_bytes(pack(data))[0],data)

    def test_active_biff_not_hidden_by_container(self):
        for mini in (True,False):
            self.held(pack(workbook(sheet_records=rec(0x0006,bytes(24))),mini),
                      "xls_biff_active_record")

    def test_fat_marker_and_padding(self):
        self.held(edit(pack(),512,"<I",E),"xls_cfb_fat_marker")
        self.held(edit(pack(),512+20*4,"<I",E),"xls_cfb_fat_padding")

    def test_cycle_and_sector_overlap(self):
        self.held(edit(pack(),512+4,"<I",1),"xls_cfb_sector_overlap")
        self.held(edit(pack(),512+4,"<I",0),"xls_cfb_sector_overlap")

    def test_bad_chain_lengths_and_free_edge(self):
        b=pack(mini=False)
        self.held(edit(b,512+2*4,"<I",E),"xls_cfb_chain_length")
        self.held(edit(b,512+2*4,"<I",F),"xls_cfb_sector")

    def test_directory_tree_and_name(self):
        self.held(edit(pack(),1024+76,"<I",2),"xls_cfb_directory_tree")
        self.held(edit(pack(),1024+128,"<H",ord("X")),"xls_cfb_directory_name")
        self.held(edit(pack(),1024+128+68,"<I",2),"xls_cfb_directory_tree")

    def test_extra_stream_even_unreachable(self):
        b=bytearray(pack())
        b[1024+256:1024+384]=entry("VBA",2,E,0)
        self.held(bytes(b),"xls_cfb_extra_directory")

    def test_invalid_stream_sizes(self):
        self.held(edit(pack(),1024+128+120,"<Q",0),"xls_cfb_stream_size")
        self.held(edit(pack(),1024+128+120,"<Q",2**32),"xls_cfb_stream_size")

    def test_mini_chain_cycle_and_length(self):
        self.held(edit(pack(),1536,"<I",0),"xls_cfb_sector_overlap")
        self.held(edit(pack(),1536,"<I",E),"xls_cfb_chain_length")

    def test_mini_root_overlap(self):
        self.held(edit(pack(),1024+116,"<I",1),"xls_cfb_sector_overlap")

    def test_mini_padding_and_orphan(self):
        b=pack()
        self.held(edit(b,2048+len(workbook()),"<B",1),"xls_cfb_stream_padding")
        # Grow mini-stream by one zero mini-sector and mark it allocated.
        b=edit(b,1024+120,"<Q",192)
        b=edit(b,1536+2*4,"<I",E)
        self.held(b,"xls_cfb_orphan_minisector")

    def test_unreachable_regular_sector(self):
        b=pack()+bytes(512)
        self.assertEqual(cfb.preflight(b)["sheetCount"],1)
        self.held(edit(b,512+4*4,"<I",E),"xls_cfb_orphan_sector")
        self.held(edit(b,len(b)-1,"<B",1),"xls_cfb_orphan_sector")

    def test_unexpected_mini_metadata_for_regular_stream(self):
        b=edit(pack(mini=False),1024+120,"<Q",64)
        self.held(b,"xls_cfb_unexpected_ministream")

    def test_container_does_not_certify_biff_payloads(self):
        r=cfb.preflight(pack(workbook(sheet_records=rec(0x0203,b"x"))))
        self.assertTrue(r["containerPreflightOnly"])
        self.assertTrue(r["recordPreflightOnly"])
        self.assertFalse(r["publicationAllowed"])


if __name__=="__main__":
    unittest.main()
