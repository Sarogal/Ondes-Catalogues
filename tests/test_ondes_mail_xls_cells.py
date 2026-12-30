import struct
import unittest

from scripts import ondes_mail_xls_cells as xls
from scripts import ondes_mail_spreadsheet_events as events
from tests.test_ondes_mail_xls_preflight import rec,bof,bound
from tests.test_ondes_mail_xls_cfb import pack


def text(s):
    raw=s.encode("utf-16-le")
    return struct.pack("<HB",len(raw)//2,1)+raw


def xf(fmt=0,parent=False):
    return rec(xls.XF,struct.pack("<HHH",0,fmt,0xfff5 if parent else 1)+
               bytes(3)+bytes([4 if fmt else 0])+bytes(10))


def dim():
    return rec(xls.DIMENSIONS,struct.pack("<IIHHH",0,250,0,64,0))


def label(r,c,i,style=1):
    return rec(xls.LABELSST,struct.pack("<HHHI",r,c,style,i))


def num(r,c,v,style=1):
    return rec(xls.NUMBER,struct.pack("<HHHd",r,c,style,v))


def rk(r,c,v,style=1):
    return rec(xls.RK,struct.pack("<HHHI",r,c,style,v))


def book(sheets,shared=(),total=None,extra=b"",styles=None,epoch=0,reverse=False):
    g=bof(5)+rec(xls.CODEPAGE,b"\xb0\x04")+rec(xls.DATEMODE,struct.pack("<H",epoch))
    g+=extra+(xf(parent=True)+xf() if styles is None else styles)
    if shared or total is not None:
        g+=rec(xls.SST,struct.pack("<II",len(shared) if total is None else total,len(shared))
               +b"".join(text(s) for s in shared))
    names=["Fixture"+str(i) for i in range(len(sheets))]
    start=len(g)+sum(len(bound(0,n)) for n in names)+4
    offsets=[]
    chunks=[]
    for sheet in sheets:
        offsets.append(start)
        chunk=bof(0x10)+dim()+sheet+rec(0x000a)
        chunks.append(chunk)
        start+=len(chunk)
    pairs=list(zip(offsets,names))
    if reverse:
        pairs.reverse()
    g+=b"".join(bound(offset,name) for offset,name in pairs)+rec(0x000a)
    return pack(g+b"".join(chunks),mini=False)


class XLSCellsTests(unittest.TestCase):
    def get(self,b):
        r=xls.read(b)
        self.assertEqual(r["classification"],"private_typed_cell_research",r["quarantineReason"])
        self.assertFalse(r["publicationAllowed"])
        return r

    def held(self,b,reason=None):
        r=xls.read(b)
        self.assertEqual(r["classification"],"quarantined")
        self.assertEqual(r["sheets"],[])
        if reason:
            self.assertEqual(r["quarantineReason"],reason)

    def test_text_numbers_boolean_blank(self):
        sheet=label(0,0,0)+num(0,1,15.5)+rec(xls.BOOLERR,struct.pack("<HHHBB",0,2,1,1,0))+rec(xls.BLANK,struct.pack("<HHH",0,3,1))
        r=self.get(book([sheet],["Fixture Alpha"]))["sheets"][0]["cells"]
        self.assertEqual([x["value"] for x in r],["Fixture Alpha","15.5",True,None])

    def test_rk_integer_and_scaled(self):
        r=self.get(book([rk(0,0,(42<<2)|2)+rk(0,1,(1550<<2)|3)]))["sheets"][0]["cells"]
        self.assertEqual([x["value"] for x in r],["42","15.5"])

    def test_date_time_and_epoch(self):
        styles=xf(parent=True)+xf(14)+xf(20)+xf(22)
        r=self.get(book([num(0,0,46000)+num(0,1,.75,2)+num(0,2,46000.75,3)],styles=styles))
        self.assertEqual([x["value"] for x in r["sheets"][0]["cells"]],["2025-12-09","18:00","2025-12-09T18:00"])
        r=self.get(book([num(0,0,0)],styles=styles,epoch=1))
        self.assertEqual(r["sheets"][0]["cells"][0]["value"],"1904-01-01")
        self.held(book([num(0,0,60)],styles=styles),"xlsx_1900_leap")

    def test_explicit_currency(self):
        fmt=rec(xls.FORMAT,struct.pack("<H",164)+text('0.00 "€"'))
        r=self.get(book([num(0,0,15.5)],styles=xf(parent=True)+xf(164),extra=fmt))
        self.assertEqual(r["sheets"][0]["cells"][0]["value"],1550)

    def test_sheet_order_from_bound_records(self):
        r=self.get(book([label(0,0,0),label(0,0,1)],["Fixture A","Fixture B"],reverse=True))
        self.assertEqual([s["cells"][0]["value"] for s in r["sheets"]],["Fixture B","Fixture A"])

    def test_coordinates_sorted_and_duplicates_held(self):
        r=self.get(book([num(0,3,4)+num(0,0,1)]))
        self.assertEqual([x["column"] for x in r["sheets"][0]["cells"]],[1,4])
        self.held(book([num(0,0,1)+num(0,0,2)]),"xls_coordinate")
        self.held(book([num(250,0,1)]),"xls_cell_limit")

    def test_bad_string_index_and_count(self):
        self.held(book([label(0,0,1)],["Fixture"]),"xls_string_index")
        self.held(book([label(0,0,0)],["Fixture"],total=2),"xls_string_count")

    def test_rich_string_and_continuation_rejected(self):
        rich=rec(xls.SST,struct.pack("<IIHBH",1,1,1,8,1)+b"A")
        self.held(book([num(0,0,1)],extra=rich),"xls_string")
        self.held(book([num(0,0,1)],extra=rec(0x003c,b"abc")),"xls_biff_unknown_record")

    def test_unrecognized_passive_record_held(self):
        self.held(book([rec(0x0208,bytes(16))]),"xls_record_outside_cell_profile")

    def test_native_libreoffice_passive_records_exact_and_unique(self):
        from tests.test_ondes_mail_xls_cfb import CFBTests
        from scripts import ondes_mail_xls_cfb as cfb
        from scripts import ondes_mail_xls_preflight as gate
        data=CFBTests.libreoffice()
        stream,_=cfb.workbook_bytes(data)
        gate.stream_preflight(stream)
        scope="globals"
        seen=set()
        checked=0
        for _,code,payload in xls.records(stream):
            if code==gate.EOF:
                scope="sheet"
                seen=set()
                continue
            if not xls.lo_passive_record(scope,code,payload,seen):
                continue
            checked+=1
            with self.assertRaisesRegex(gate.Held,"xls_lo_passive_record"):
                xls.lo_passive_record(scope,code,payload,seen)
            for i in range(len(payload)):
                wrong=payload[:i]+bytes([payload[i]^1])+payload[i+1:]
                with self.assertRaisesRegex(gate.Held,"xls_lo_passive_record"):
                    xls.lo_passive_record(scope,code,wrong,set())
            with self.assertRaisesRegex(gate.Held,"xls_lo_passive_record"):
                xls.lo_passive_record(scope,code,payload+b"\x00",set())
        self.assertEqual(checked,46)
        self.assertEqual(len(self.get(data)["sheets"][0]["cells"]),10)

    def test_native_libreoffice_style_graph_exact_and_cell_formats(self):
        from tests.test_ondes_mail_xls_cfb import CFBTests
        from scripts import ondes_mail_xls_cfb as cfb
        from scripts import ondes_mail_xls_preflight as gate
        data=CFBTests.libreoffice()
        stream,_=cfb.workbook_bytes(data)
        gate.stream_preflight(stream)
        table=xls.lo_style_table(stream)
        self.assertEqual(len(table),22)
        self.assertEqual(table[15],(164,"number"))
        self.assertEqual(table[21],(165,"date"))
        self.assertTrue(all(v[1]=="unsupported" for i,v in enumerate(table)
                            if i not in (15,21)))
        self.assertEqual(xls.LO_CELL_STYLES,frozenset({15,21}))
        style_records=[(pos,code,payload) for pos,code,payload in xls.records(stream)
                       if code in {0x0031,0x041e,0x00e0,0x0293}]
        self.assertEqual(len(style_records),34)
        for pos,code,payload in style_records:
            for index in range(len(payload)):
                wrong=bytearray(stream)
                wrong[pos+4+index]^=1
                with self.assertRaisesRegex(gate.Held,"xls_lo_style_profile"):
                    xls.lo_style_table(bytes(wrong))
        # Two same-length but distinct font declarations exchanged.
        wrong=bytearray(stream)
        wrong[250:280],wrong[280:310]=wrong[280:310],wrong[250:280]
        with self.assertRaisesRegex(gate.Held,"xls_lo_style_profile"):
            xls.lo_style_table(bytes(wrong))
        # An otherwise permitted nonstyle record cannot split the sequence.
        wrong=bytearray(stream)
        struct.pack_into("<H",wrong,455,0x005c)
        with self.assertRaisesRegex(gate.Held,"xls_lo_style_profile"):
            xls.lo_style_table(bytes(wrong))
        # Reuse the common cell normalizer for the actual native numeric date.
        record=next((c,p) for _,c,p in xls.records(stream) if c==xls.RK)
        item=xls.cell_record(*record,table,[],{"cells":0,"text":0,"references":0},False)
        self.assertEqual((item["row"],item["column"],item["kind"],item["value"]),
                         (2,2,"date","2027-05-01"))
        self.assertEqual(len(self.get(data)["sheets"][0]["cells"]),10)

    def test_native_libreoffice_extsst_bound_to_decoded_strings(self):
        from tests.test_ondes_mail_xls_cfb import CFBTests
        from scripts import ondes_mail_xls_cfb as cfb
        from scripts import ondes_mail_xls_preflight as gate
        data=CFBTests.libreoffice()
        stream,_=cfb.workbook_bytes(data)
        gate.stream_preflight(stream)
        pos,_,payload=next(r for r in xls.records(stream) if r[1]==xls.SST)
        index_pos,_,index=next(r for r in xls.records(stream) if r[1]==xls.EXTSST)
        starts=[]
        total,values=xls.strings(payload,{"text":0},starts=starts)
        self.assertEqual((pos,index_pos,total,len(values)),(1124,1221,9,9))
        self.assertEqual(starts,[8,15,22,31,39,47,57,73,83])
        self.assertEqual(index,bytes.fromhex("0900700400000c000000"))
        xls.validate_extsst(index,pos,starts)
        for i in range(len(index)):
            wrong=index[:i]+bytes([index[i]^1])+index[i+1:]
            # Changing stride 9 to 8 requires two buckets; changing 9
            # to another valid one-bucket interval is semantically safe.
            if i==0 and 8<=struct.unpack_from("<H",wrong)[0]<=128 and len(starts)<=struct.unpack_from("<H",wrong)[0]:
                continue
            with self.assertRaisesRegex(gate.Held,"xls_lo_extsst"):
                xls.validate_extsst(wrong,pos,starts)
        for invalid in (b"",index[:-1],index+b"\x00",index+index[2:]):
            with self.assertRaisesRegex(gate.Held,"xls_lo_extsst"):
                xls.validate_extsst(invalid,pos,starts)
        with self.assertRaisesRegex(gate.Held,"xls_lo_extsst"):
            xls.validate_extsst(index,pos+1,starts)
        self.assertEqual(len(self.get(data)["sheets"][0]["cells"]),10)

    def test_extsst_multiple_buckets_are_checked_not_followed(self):
        from scripts import ondes_mail_xls_preflight as gate
        strings=[str(i) for i in range(17)]
        payload=struct.pack("<II",17,17)+b"".join(text(s) for s in strings)
        starts=[]
        xls.strings(payload,{"text":0},starts=starts)
        pos=400
        idx=struct.pack("<H",8)+b"".join(
            struct.pack("<IHH",pos+4+s,4+s,0) for s in starts[::8])
        xls.validate_extsst(idx,pos,starts)
        for wrong in (idx[:10]+idx[2:10]+idx[18:],idx[:10]+idx[18:]+idx[10:18],
                      idx[:-8],idx+idx[-8:]):
            with self.assertRaisesRegex(gate.Held,"xls_lo_extsst"):
                xls.validate_extsst(wrong,pos,starts)
        # Legacy profile does not accept ExtSST even if present.
        self.held(book([num(0,0,1)],extra=rec(xls.EXTSST,idx)),
                  "xls_record_outside_cell_profile")

    def test_native_libreoffice_geometry_is_visible_and_bound(self):
        from tests.test_ondes_mail_xls_cfb import CFBTests
        from scripts import ondes_mail_xls_cfb as cfb
        data=CFBTests.libreoffice()
        stream,_=cfb.workbook_bytes(data)
        # Exact physical layout verified by the fixture's SHA-256.
        self.assertEqual(data[2048:2048+len(stream)],stream)
        entries=[(pos,code,payload) for pos,code,payload in xls.records(stream)
                 if code in {xls.COLINFO,xls.ROW}]
        self.assertEqual([code for _,code,_ in entries],
                         [xls.COLINFO]*6+[xls.ROW]*2)
        r=self.get(data)
        self.assertEqual([(c["row"],c["column"]) for c in r["sheets"][0]["cells"]],
                         [(i//5+1,i%5+1) for i in range(10)])
        # Mutate full CFB bytes, keeping stream lengths unchanged.
        for pos,code,payload in entries:
            if code==xls.COLINFO:
                edits=((0,"<H",65535),(2,"<H",65535),(4,"<H",0),
                       (6,"<H",21),(8,"<H",1),(8,"<H",0x1000),(10,"<H",1))
                reason="xls_lo_column"
            else:
                edits=((0,"<H",250),(2,"<H",5),(4,"<H",0),(6,"<H",0),
                       (8,"<H",1),(10,"<H",1),(12,"<I",0x000f0120),
                       (12,"<I",0x00150180))
                reason="xls_lo_row"
            for off,fmt,value in edits:
                with self.subTest(pos=pos,off=off,value=value):
                    b=bytearray(data)
                    struct.pack_into(fmt,b,2048+pos+4+off,value)
                    self.held(bytes(b),reason)
        # Change the last cell to a valid but already used SST index.
        b=bytearray(data)
        struct.pack_into("<I",b,2048+1833+4+6,7)
        self.held(bytes(b),"xls_string_count")

    def test_geometry_coverage_and_terminal_range(self):
        from scripts.ondes_mail_xls_preflight import Held
        bounds=(0,2,0,2)
        columns=[]
        for first,last in ((0,0),(1,1),(2,256)):
            xls.lo_column(struct.pack("<6H",first,last,2048,15,0,0),columns)
        rows={}
        for row in (0,1):
            xls.lo_row(struct.pack("<6HI",row,0,2,256,0,0,0x000f0100),bounds,rows)
        coords={(r,c) for r in range(2) for c in range(2)}
        xls.lo_geometry_complete(bounds,columns,rows,coords)
        for cols,rs,cs in ((columns[:-1],rows,coords),
                           (columns,{0:rows[0]},coords),
                           (columns,rows,coords-{(1,1)})):
            with self.assertRaises(Held):
                xls.lo_geometry_complete(bounds,cols,rs,cs)
        self.held(book([rec(xls.COLINFO,struct.pack("<6H",0,0,2048,15,0,0))]),
                  "xls_record_outside_cell_profile")

    def test_calc_row_blocks_complete_and_bounded(self):
        for size in (2,21,32,33,41,64,65,81,250):
            with self.subTest(size=size):
                bounds=(0,size,0,2)
                rows={}
                blocks=xls.LORowBlocks()
                for first in range(0,size,32):
                    stop=min(first+32,size)
                    for r in range(first,stop):
                        blocks.declare(struct.pack("<6HI",r,0,2,256,0,0,
                                                   0x000f0100),bounds,rows)
                    for r in range(first,stop):
                        for c in range(2):
                            blocks.consume(r,c,bounds)
                blocks.finish()
                self.assertEqual(set(rows),set(range(size)))

    def test_calc_row_blocks_reject_incomplete_or_cross_block_cells(self):
        from scripts.ondes_mail_xls_preflight import Held
        bounds=(0,65,0,2)
        def setup(count):
            rows={}
            blocks=xls.LORowBlocks()
            for r in range(count):
                blocks.declare(struct.pack("<6HI",r,0,2,256,0,0,
                                           0x000f0100),bounds,rows)
            return blocks,rows
        def add(blocks,rows,r):
            blocks.declare(struct.pack("<6HI",r,0,2,256,0,0,
                                       0x000f0100),bounds,rows)
        blocks,rows=setup(31)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            blocks.consume(0,0,bounds)
        blocks,rows=setup(32)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            add(blocks,rows,32)
        blocks,rows=setup(32)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            blocks.consume(32,0,bounds)
        blocks.consume(0,0,bounds)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            blocks.consume(0,0,bounds)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            add(blocks,rows,32)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            blocks.finish()
        for r in range(32):
            for c in range(2):
                if (r,c)!=(0,0):
                    blocks.consume(r,c,bounds)
        add(blocks,rows,32)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            blocks.consume(31,1,bounds)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            blocks.consume(32,0,bounds)
        with self.assertRaisesRegex(Held,"xls_lo_row"):
            add(blocks,rows,34)

    def test_passive_settings_do_not_expand_legacy_reader(self):
        self.held(book([num(0,0,1)],extra=rec(0x00c1,bytes(2))),
                  "xls_record_outside_cell_profile")
        self.held(book([num(0,0,1)+rec(0x0014,xls.LO_PASSIVE["sheet"][0x0014])]),
                  "xls_record_outside_cell_profile")
        self.assertFalse(xls.lo_passive_record("globals",0x0014,b"",set()))
        self.assertFalse(xls.lo_passive_record("sheet",0x005c,b"",set()))

    def test_formula_and_cell_error(self):
        self.held(book([rec(0x0006,bytes(24))]),"xls_biff_active_record")
        self.held(book([rec(xls.BOOLERR,struct.pack("<HHHBB",0,0,1,7,1))]),"xls_cell_error")

    def test_bad_style_and_nonfinite(self):
        self.held(book([num(0,0,1,0)]),"xls_style_index")
        self.held(book([num(0,0,1,2)]),"xls_style_index")
        self.held(book([num(0,0,float("inf"))]),"xls_number")

    def test_restricted_text_and_all_or_nothing(self):
        for value in ("embargo","usage interne","fixture@example.org","=Fixture"):
            self.held(book([num(0,0,1),label(0,0,0)],[value]))

    def test_go_common_adapter_and_coordinates(self):
        values=["Type","Date","Groupe","Salle","Ville","Concert","2027-05-01","Fixture Alpha","Salle A","Ville A"]
        body=book([b"".join(label(i//5,i%5,i) for i in range(10))],values)
        r=events.analyze_xls(body,"grossesondes")
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertEqual(r["events"][0]["artists"],["Fixture Alpha"])
        self.assertEqual(r["fieldProvenance"][0][0]["artists"],{"sheetIndex":1,"row":2,"column":3})
        self.assertEqual(events.analyze_xls(body,"ptitesondes")["events"],[])

    def test_po_common_adapter(self):
        values=["Type","Date","Spectacle","Lieu","Commune","Sortie","2027-05-01","Fixture jeunesse","Salle A","Ville A"]
        body=book([b"".join(label(i//5,i%5,i) for i in range(10))],values)
        r=events.analyze_xls(body,"ptitesondes")
        self.assertEqual(r["classification"],"structured_research",r["quarantineReason"])
        self.assertEqual(r["events"][0]["kind"],"outing")


if __name__=="__main__":
    unittest.main()
