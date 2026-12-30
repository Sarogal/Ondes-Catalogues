"""First XLS binary preflight, strictly offline and synthetic.

Header checks do NOT validate the CFB sector graph. The BIFF gate operates
on a separately supplied raw stream, NOT on an extracted or trusted XLS.
No OLE reader, workbook calculation, dependency install or event extraction.
A pass of either gate alone is never permission to parse a real attachment.
"""
import struct
import unicodedata

MAX_BYTES=384_000
MAX_RECORDS=12_000
MAX_RECORD_BYTES=8224
MAX_SHEETS=12
MAGIC=bytes.fromhex("D0CF11E0A1B11AE1")
FREE=0xffffffff
END=0xfffffffe
BOF=0x0809
EOF=0x000a
BOUND=0x0085
# BIFF8 passive-profile candidate records only. Their payloads are not
# semantically validated here except for BOF, EOF and BoundSheet8.
GLOBAL={0x0042,0x003d,0x0022,0x0031,0x041e,0x00e0,0x0293,
        0x00fc,0x00ff,0x008c,0x008d,0x009c,0x00e1,0x00e2,
        0x005c,0x0161,0x013d,0x000d,0x000c,0x000f,0x0011,
        0x0010,0x005f,0x0080,0x0083,0x0084,0x0092,0x00da,
        0x01b7,0x01bc,0x01c1,0x00d3,0x000e,0x0040}
SHEET={0x0200,0x0208,0x0203,0x027e,0x00bd,0x00be,0x00fd,
       0x0201,0x0204,0x0205,0x007d,0x023e,0x0041,0x001d,
       0x0055,0x0225,0x0081,0x020b,0x00d7,0x002a,0x002b,
       0x0014,0x0015,0x0026,0x0027,0x0028,0x0029,0x00a1,0x00e5}
# Formula variants, array/shared formulas, external links, names,
# encryption, drawing/object, macros and hyperlinks. Unknown IDs also fail.
ACTIVE={0x0006,0x0206,0x0406,0x0221,0x0021,0x04bc,0x0236,
        0x002f,0x0017,0x01ae,0x0023,0x0018,0x00d3,0x00d5,
        0x0059,0x005d,0x00eb,0x00ec,0x01b8,0x01ba,0x00d8}
# Exact passive defaults observed in the native LibreOffice fixture.
# These record IDs are not generally admitted; scope, payload and singleton
# occurrence must all match. No setting is applied by the reader.
EXACT_DEFAULTS={
    "globals":{
        0x00c1:bytes.fromhex("0000"),
        0x01c0:b"",
        0x01af:bytes.fromhex("0000"),
        0x0160:bytes.fromhex("0000"),
        0x0863:bytes.fromhex("630800000000000000000000150000000000000002"),
    },
    "sheet":{
        0x000c:bytes.fromhex("6400"),
        0x000f:bytes.fromhex("0100"),
        0x0011:bytes.fromhex("0000"),
        0x0010:bytes.fromhex("fca9f1d24d62503f"),
        0x005f:bytes.fromhex("0100"),
        0x0080:bytes(8),
        0x0082:bytes.fromhex("0100"),
        0x0083:bytes.fromhex("0000"),
        0x0084:bytes.fromhex("0000"),
        0x0867:bytes.fromhex("670800000000000000000000020001ffffffff00000000"),
    },
}
# Exact OfficeArt scaffold emitted by the original LibreOffice 25.2.3.2
# single-sheet fixture. Not a general OfficeArt parser: all bytes, order,
# scope and the pair are fixed. OBJ, TXO, arbitrary drawings and CONTINUE
# remain prohibited. The cell reader does not consume these records yet.
LO_DRAWING_GROUP=bytes.fromhex(
    "0f0000f052000000000006f018000000000400000200000001000000010000000100000001000000"
    "33000bf012000000bf0008000800810109000008c0014000000840001ef1100000000d0000080c00000817000008f7000010")
LO_DRAWING=bytes.fromhex(
    "0f0002f048000000100008f00800000001000000000400000f0003f0300000000f0004f028000000"
    "010009f0100000000000000000000000000000000000000002000af0080000000004000005000000")
# CONTINUE is withheld until a bounded payload decoder understands it.


class Held(ValueError):
    """Fixed diagnostic only; no source content."""


def require(ok,reason="xls_binary_structure"):
    if not ok:
        raise Held(reason)


def header_preflight(body):
    """Check only the CFB v3 header and its bounded sector references."""
    require(type(body) is bytes and 1536<=len(body)<=MAX_BYTES and
            len(body)%512==0,"xls_cfb_size")
    require(body[:8]==MAGIC and body[8:24]==bytes(16),"xls_cfb_signature")
    minor,major,order,shift,mini=struct.unpack_from("<5H",body,24)
    require(minor in {0x003e,0x003b} and major==3 and order==0xfffe and shift==9 and
            mini==6 and body[34:40]==bytes(6),"xls_cfb_profile")
    sectors=len(body)//512-1
    directory_count,fat_count,first_dir,transaction,cutoff,first_mini,mini_count,first_difat,difat_count=struct.unpack_from("<9I",body,40)
    require(directory_count==0 and cutoff==4096 and
            1<=fat_count<=min(109,sectors) and first_dir<sectors,
            "xls_cfb_header")
    require(first_difat==END and difat_count==0,"xls_cfb_difat")
    require((mini_count==0 and first_mini==END) or
            (1<=mini_count<=sectors and first_mini<sectors),"xls_cfb_header")
    fat=struct.unpack_from("<109I",body,76)
    used=fat[:fat_count]
    require(all(i<sectors for i in used) and len(set(used))==fat_count and
            all(i==FREE for i in fat[fat_count:]) and first_dir not in used and
            (mini_count==0 or (first_mini not in used and first_mini!=first_dir)),
            "xls_cfb_difat")
    require(fat_count*128>=sectors,"xls_cfb_header")
    return {"format":"xls","cfbVersion":3,"sectorCount":sectors,
            "headerPreflightOnly":True,"publicationAllowed":False}


def bound_sheet(payload):
    require(len(payload)>=8,"xls_biff_sheet")
    offset,state,kind,length,flags=struct.unpack_from("<IBBBB",payload)
    require(state==0 and kind==0,"xls_biff_hidden_or_active_sheet")
    require(1<=length<=31 and flags in {0,1},"xls_biff_sheet")
    require(len(payload)==8+length*(2 if flags else 1),"xls_biff_sheet")
    try:
        name=payload[8:].decode("utf-16-le" if flags else "latin-1",errors="strict")
    except UnicodeError:
        raise Held("xls_biff_sheet") from None
    require(bool(name.strip()) and not any(unicodedata.category(c) in {"Cc","Cf","Cs"}
            or c in "[]:*?/\\" for c in name),"xls_biff_sheet")
    return offset,name.casefold()


def stream_preflight(stream):
    """Check BIFF8 record boundaries and visible worksheet topology only."""
    require(type(stream) is bytes and 0<len(stream)<=MAX_BYTES,"xls_biff_size")
    pos=0
    count=0
    current=None
    globals_done=False
    sheet_offsets=[]
    declared=[]
    exact_seen=set()
    drawing_group=False
    drawing_sheet=False
    previous=None
    previous_payload=None
    expected_next=None
    while pos<len(stream):
        # CFB workbook streams may be padded by zeroes after their last EOF.
        if current is None and globals_done and len(sheet_offsets)==len(declared) and not any(stream[pos:]):
            break
        require(pos+4<=len(stream),"xls_biff_truncated")
        record,length=struct.unpack_from("<HH",stream,pos)
        end=pos+4+length
        count+=1
        require(count<=MAX_RECORDS and length<=MAX_RECORD_BYTES,"xls_biff_limit")
        require(end<=len(stream),"xls_biff_truncated")
        payload=stream[pos+4:end]
        if expected_next is not None:
            require(record==expected_next,"xls_biff_drawing_binding")
            expected_next=None
        if record==0x00eb:
            require(current=="globals" and not drawing_group and
                    previous==0x01c1 and previous_payload==bytes.fromhex("c1010000548d0100")
                    and payload==LO_DRAWING_GROUP and len(declared)==1,
                    "xls_biff_active_record")
            drawing_group=True
            expected_next=0x00fc
        elif record==0x00ec:
            require(current=="sheet" and drawing_group and not drawing_sheet
                    and len(sheet_offsets)==1 and previous in {0x00fd,0x027e,0x0203}
                    and payload==LO_DRAWING,"xls_biff_active_record")
            drawing_sheet=True
            expected_next=0x023e
        elif record in ACTIVE:
            raise Held("xls_biff_active_record")
        elif record==BOF:
            require(current is None and length==16,"xls_biff_substream")
            exact_seen=set()
            version,kind=struct.unpack_from("<HH",payload)
            require(version==0x0600,"xls_biff_version")
            if not globals_done:
                require(pos==0 and kind==0x0005,"xls_biff_substream")
                current="globals"
            else:
                require(kind==0x0010 and len(sheet_offsets)<MAX_SHEETS,
                        "xls_biff_hidden_or_active_sheet")
                sheet_offsets.append(pos)
                current="sheet"
        elif record==EOF:
            require(current is not None and length==0,"xls_biff_substream")
            if current=="globals":
                require(1<=len(declared)<=MAX_SHEETS,"xls_biff_sheet")
                globals_done=True
            current=None
        elif record==BOUND:
            require(current=="globals" and len(declared)<MAX_SHEETS,"xls_biff_sheet")
            declared.append(bound_sheet(payload))
        else:
            require(current is not None,"xls_biff_substream")
            exact=EXACT_DEFAULTS[current]
            if record in exact:
                require(record not in exact_seen and payload==exact[record],
                        "xls_biff_passive_default")
                exact_seen.add(record)
            else:
                require(record in (GLOBAL if current=="globals" else SHEET),
                        "xls_biff_unknown_record")
        previous,previous_payload=record,payload
        pos=end
    require(globals_done and current is None,"xls_biff_substream")
    require(expected_next is None and drawing_group==drawing_sheet and
            (not drawing_group or len(declared)==len(sheet_offsets)==1),
            "xls_biff_drawing_binding")
    offsets=[x[0] for x in declared]
    names=[x[1] for x in declared]
    require(len(offsets)==len(sheet_offsets)==len(set(offsets)) and
            set(offsets)==set(sheet_offsets) and len(names)==len(set(names)),
            "xls_biff_sheet_binding")
    return {"format":"biff8","sheetCount":len(sheet_offsets),"recordCount":count,
            "recordPreflightOnly":True,"publicationAllowed":False}
