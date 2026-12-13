"""Narrow BIFF8 typed-cell research reader over the exact CFB bytes.

This is a synthetic subset, NOT general XLS compatibility. All records
outside the explicitly decoded subset are held, even if the outer BIFF
preflight permits them. No third-party engine, disk, network or publication.
"""
import math
import struct
from decimal import Decimal

from scripts import ondes_mail_xls_preflight as gate
from scripts import ondes_mail_xls_cfb as cfb
from scripts import ondes_mail_xlsx_cells as cells
from scripts import ondes_mail_xlsx_typed as typed
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_html_tables as html

SCHEMA="ondes.mail.xls.typed-cells.v1"
SST=0x00fc
EXTSST=0x00ff
XF=0x00e0
FORMAT=0x041e
DATEMODE=0x0022
CODEPAGE=0x0042
LABELSST=0x00fd
NUMBER=0x0203
RK=0x027e
BLANK=0x0201
BOOLERR=0x0205
DIMENSIONS=0x0200
COLINFO=0x007d
ROW=0x0208
MERGECELLS=0x00e5


def require(ok,reason="xls_cell_structure"):
    gate.require(ok,reason)


# Exact configuration records of the observed LibreOffice profile.
# These are ignored only after CFB and BIFF have passed on the same bytes.
# No settings are applied and no printer, drawing or office engine is used.
LO_PASSIVE={
    "globals":{
        **gate.EXACT_DEFAULTS["globals"],
        0x00e1:bytes.fromhex("b004"),
        0x00e2:b"",
        0x005c:b"\x04\x00\x00Calc"+b" "*105,
        0x0161:bytes(2),
        0x013d:bytes.fromhex("0100"),
        0x009c:bytes.fromhex("0e00"),
        0x01bc:bytes(2),
        0x003d:bytes.fromhex("000000000040002038000000000001005802"),
        0x0040:bytes(2),
        0x008d:bytes(2),
        0x000e:bytes.fromhex("0100"),
        0x01b7:bytes(2),
        0x00da:bytes(2),
        0x008c:bytes.fromhex("01000100"),
        0x01c1:bytes.fromhex("c1010000548d0100"),
        0x00eb:gate.LO_DRAWING_GROUP,
    },
    "sheet":{
        **gate.EXACT_DEFAULTS["sheet"],
        0x0225:bytes.fromhex("00000001"),
        0x0081:bytes.fromhex("c104"),
        0x002a:bytes(2),
        0x002b:bytes(2),
        0x0014:bytes.fromhex("2100002643262254696d6573204e657720526f6d616e2c526567756c6172222631322641"),
        0x0015:bytes.fromhex("2600002643262254696d6573204e657720526f6d616e2c526567756c61722226313250616765202650"),
        0x0026:bytes.fromhex("333333333333e93f"),
        0x0027:bytes.fromhex("333333333333e93f"),
        0x0028:bytes.fromhex("832dd8822dd8f03f"),
        0x0029:bytes.fromhex("832dd8822dd8f03f"),
        0x00a1:bytes.fromhex("0900640001000100010082002c012c01333333333333e93f333333333333e93f0100"),
        0x0055:bytes.fromhex("0800"),
        0x00ec:gate.LO_DRAWING,
        0x023e:bytes.fromhex("b60600000000400000003c00640000000000"),
        0x001d:bytes.fromhex("030000000000000100000000000000"),
    },
}


def lo_passive_record(scope,code,payload,seen):
    expected=LO_PASSIVE[scope]
    if code not in expected:
        return False
    require(code not in seen and payload==expected[code],
            "xls_lo_passive_record")
    seen.add(code)
    return True


def records(stream):
    # Caller first validates framing via stream_preflight. Stop only at
    # zero padding after the final EOF.
    pos=0
    while pos<len(stream):
        if not any(stream[pos:]):
            break
        code,size=struct.unpack_from("<HH",stream,pos)
        yield pos,code,stream[pos+4:pos+4+size]
        pos+=4+size


# Exact ordered style graph from the native LibreOffice 25.2.3.2 XLS.
# Match unused parent/named styles as well: they cannot silently introduce
# new formatting, hiding, inheritance, or arbitrary format strings.
LO_STYLE_CODES={0x0031,FORMAT,XF,0x0293}
LO_STYLE_PROFILE=tuple(
    [(0x0031,bytes.fromhex(v)) for v in (
        "c8000000ff7f9001000000020000050141007200690061006c00",
        *("c8000000ff7f9001000000000000050141007200690061006c00",)*3,
    )]+
    [(FORMAT,bytes.fromhex(v)) for v in (
        "a40007000047656e6572616c",
        "a5000c0000797979795c2d6d6d5c2d6464",
    )]+
    [(XF,bytes.fromhex(v)) for v in (
        "0000a400f5ff200000000000000000000000c020",
        *("01000000f5ff200000f40000000000000000c020",)*2,
        *("02000000f5ff200000f40000000000000000c020",)*2,
        *("00000000f5ff200000f40000000000000000c020",)*10,
        "0000a4000100200000000000000000000000c020",
        "01002b00f5ff200000f00000000000000000c020",
        "01002900f5ff200000f00000000000000000c020",
        "01002c00f5ff200000f00000000000000000c020",
        "01002a00f5ff200000f00000000000000000c020",
        "01000900f5ff200000f00000000000000000c020",
        "0000a5000100200000040000000000000000c020",
    )]+
    [(0x0293,bytes.fromhex(v)) for v in (
        "008000ff","108003ff","118006ff","128004ff","138007ff","148005ff",
    )]
)
LO_CELL_STYLES=frozenset({15,21})


def lo_style_table(stream):
    """Match the entire global style graph, then expose only safe cell formats.

    Must follow the CFB/BIFF gates on the same immutable bytes. No rendering,
    arbitrary font parser, style inheritance engine or general BIFF XF support.
    """
    observed=[]
    started=False
    finished=False
    for _,code,payload in records(stream):
        if code==gate.EOF:
            break
        if code in LO_STYLE_CODES:
            require(not finished and len(observed)<len(LO_STYLE_PROFILE),
                    "xls_lo_style_profile")
            observed.append((code,payload))
            started=True
        elif started:
            finished=True
    require(tuple(observed)==LO_STYLE_PROFILE,"xls_lo_style_profile")
    # Keep physical XF indices, but never let a cell use a parent style.
    formats=[(struct.unpack_from("<H",p,2)[0],"unsupported")
             for code,p in observed if code==XF]
    formats[15]=(164,"number")
    formats[21]=(165,"date")
    return formats


def unicode_string(payload,pos,limit):
    require(pos+3<=len(payload),"xls_string")
    length,flag=struct.unpack_from("<HB",payload,pos)
    require(length<=limit and flag in {0,1},"xls_string")
    end=pos+3+length*(2 if flag else 1)
    require(end<=len(payload),"xls_string")
    return payload[pos+3:end].decode("utf-16-le" if flag else "latin-1"),end


def strings(payload,budget,*,starts=None):
    require(len(payload)>=8,"xls_string")
    total,unique=struct.unpack_from("<II",payload)
    require(0<=unique<=total<=cells.MAX_CELLS and unique<=cells.MAX_STRINGS,
            "xls_string_limit")
    pos=8
    values=[]
    for _ in range(unique):
        if starts is not None:
            starts.append(pos)
        value,pos=unicode_string(payload,pos,cells.MAX_VALUE)
        values.append(cells.text_value(value,budget))
    require(pos==len(payload),"xls_string")
    return total,values


def validate_extsst(payload,sst_pos,starts):
    """Check a passive index against decoded SST boundaries; never seek via it.

    Only the non-CONTINUE LibreOffice profile is accepted. Offsets refer
    to the first byte of a string, both absolute and SST-header-relative.
    """
    require(type(sst_pos) is int and sst_pos>=0 and
            0<len(starts)<=cells.MAX_STRINGS and len(payload)>=2,
            "xls_lo_extsst")
    stride=struct.unpack_from("<H",payload)[0]
    require(8<=stride<=128,"xls_lo_extsst")
    buckets=starts[::stride]
    require(len(payload)==2+8*len(buckets),"xls_lo_extsst")
    for start,(absolute,relative,reserved) in zip(
            buckets,struct.iter_unpack("<IHH",payload[2:])):
        require(relative==4+start and absolute==sst_pos+relative
                and reserved==0,"xls_lo_extsst")


def formats(payload,custom):
    require(len(payload)>=5 and len(custom)<typed.MAX_FORMATS,"xls_format")
    ident=struct.unpack_from("<H",payload)[0]
    value,end=unicode_string(payload,2,128)
    require(164<=ident<=typed.MAX_FORMAT_ID and ident not in custom and
            bool(value) and end==len(payload),"xls_format")
    custom[ident]=typed.CUSTOM.get(value.casefold(),"unsupported")


def style(payload,styles,custom):
    # Extremely narrow XF subset: one neutral parent style, no font,
    # border, fill or alignment variation; only number format may vary.
    require(len(payload)==20 and len(styles)<typed.MAX_STYLES,"xls_style")
    font,fmt,flags=struct.unpack_from("<HHH",payload)
    require(font==0 and payload[6:9]==bytes(3) and
            payload[10:]==bytes(10) and payload[9] in {0,4},"xls_style")
    if not styles:
        require(flags in {0xfff4,0xfff5} and fmt==0 and payload[9]==0,
                "xls_style_parent")
    else:
        require(flags in {0,1} and (fmt==0 or payload[9]==4),"xls_style_parent")
    require(fmt<164 or fmt in custom,"xls_format_missing")
    styles.append((fmt,custom.get(fmt,typed.BUILTIN.get(fmt,"unsupported"))))


def number(value):
    require(math.isfinite(value),"xls_number")
    raw=repr(value)
    # Use the shortest round-tripping decimal representation; exact
    # integral doubles are lexical integers for postal codes, edition etc.
    if value.is_integer() and abs(value)<10**16:
        raw=str(int(value))
    typed.numeric(raw)
    return raw


def rk_number(raw):
    if raw&2:
        signed=struct.unpack("<i",struct.pack("<I",raw))[0]>>2
        value=Decimal(signed)/100 if raw&1 else Decimal(signed)
        result=str(value)
        typed.numeric(result)
        return result
    value=struct.unpack("<d",struct.pack("<Q",(raw&0xfffffffc)<<32))[0]
    return number(value/100 if raw&1 else value)


def cell_record(code,payload,styles,shared,budget,epoch):
    lengths={NUMBER:14,RK:10,LABELSST:10,BLANK:6,BOOLERR:8}
    require(code in lengths and len(payload)==lengths[code],"xls_cell_record")
    row,col,style_index=struct.unpack_from("<HHH",payload)
    require(row<cells.MAX_ROW and col<cells.MAX_COLUMN,"xls_cell_limit")
    require(1<=style_index<len(styles),"xls_style_index")
    budget["cells"]+=1
    require(budget["cells"]<=cells.MAX_CELLS,"xls_cell_limit")
    if code==LABELSST:
        index=struct.unpack_from("<I",payload,6)[0]
        require(index<len(shared),"xls_string_index")
        value=cells.text_value(shared[index],budget)
        budget["references"]+=1
        if "usedStrings" in budget:
            budget["usedStrings"].add(index)
        kind="text"
    elif code==NUMBER:
        kind,value="number",number(struct.unpack_from("<d",payload,6)[0])
    elif code==RK:
        kind,value="number",rk_number(struct.unpack_from("<I",payload,6)[0])
    elif code==BLANK:
        kind,value="blank",None
    else:
        value,error=payload[6:8]
        require(error==0 and value in {0,1},"xls_cell_error")
        kind,value="boolean",bool(value)
    return typed.normalize({"row":row+1,"column":col+1,"styleIndex":style_index,
                            "kind":kind,"value":value},styles,epoch)


def lo_column(payload,columns):
    """Visible neutral column ranges, including Calc's terminal sentinel."""
    require(len(payload)==12,"xls_lo_column")
    first,last,width,xf,flags,reserved=struct.unpack("<6H",payload)
    require(0<=first<=last<=256 and first<cells.MAX_COLUMN and
            (last<cells.MAX_COLUMN or last==256) and
            256<=width<=16384 and xf==15 and flags==reserved==0,
            "xls_lo_column")
    require(first==(columns[-1][1]+1 if columns else 0),
            "xls_lo_column")
    columns.append((first,last))


def lo_column_bounds(columns,bounds):
    require(bounds[2]==0 and 0<bounds[3]<=cells.MAX_COLUMN and
            len(columns)>=2 and columns[-1]==(bounds[3],256)
            and all(last<bounds[3] for _,last in columns[:-1]),
            "xls_lo_column")


def lo_row(payload,bounds,rows):
    require(bounds is not None and len(payload)==16,"xls_lo_row")
    row,first,last,height,unused1,unused2,flags=struct.unpack("<6HI",payload)
    require(bounds[0]<=row<bounds[1] and row not in rows and
            row==(max(rows)+1 if rows else bounds[0]) and
            bounds[2]<=first<last<=bounds[3] and
            120<=height<=1440 and unused1==unused2==0 and
            flags==0x000f0100,"xls_lo_row")
    rows[row]=(first,last)


class LORowBlocks:
    """Calc's bounded ROW runs followed by their complete cell coverage.

    No DBCELL, INDEX, hidden rows or additional BIFF records admitted.
    Each nonterminal run has exactly 32 ROW records; the final run is
    bounded by DIMENSIONS. Global row and coordinate checks remain.
    """
    def __init__(self):
        self.first=None
        self.count=0
        self.pending=set()
        self.started=False

    def declare(self,payload,bounds,rows):
        if self.started:
            require(not self.pending,"xls_lo_row")
            self.first=None
            self.count=0
            self.started=False
        require(self.count<32,"xls_lo_row")
        lo_row(payload,bounds,rows)
        row=struct.unpack_from("<H",payload)[0]
        if self.first is None:
            self.first=row
        self.count+=1
        first,last=rows[row]
        self.pending.update((row,col) for col in range(first,last))

    def consume(self,row,col,bounds):
        require(self.first is not None and
                self.count==min(32,bounds[1]-self.first) and
                (row,col) in self.pending,"xls_lo_row")
        self.started=True
        self.pending.remove((row,col))

    def finish(self):
        require(self.started and not self.pending,"xls_lo_row")


def lo_geometry_complete(bounds,columns,rows,coords):
    lo_column_bounds(columns,bounds)
    require(set(rows)==set(range(bounds[0],bounds[1])),"xls_lo_row")
    actual={}
    for row,col in coords:
        actual.setdefault(row,set()).add(col)
    require(set(actual)==set(rows),"xls_lo_row")
    for row,(first,last) in rows.items():
        require(actual[row]==set(range(first,last)),"xls_lo_row")


def merge_ranges(payload,bounds,budget):
    """Decode one bounded BIFF8 MergeCells record; inclusive zero-based Ref8."""
    require(bounds is not None and len(payload)>=2,"xls_merge_structure")
    count=struct.unpack_from("<H",payload)[0]
    require(1<=count<=cells.MAX_MERGES and len(payload)==2+8*count,
            "xls_merge_structure")
    claimed=set()
    ranges=[]
    for first,last,col,end_col in struct.iter_unpack("<4H",payload[2:]):
        require(col==end_col and bounds[0]<=first<last<bounds[1] and
                bounds[2]<=col<bounds[3],"xls_merge_geometry")
        height=last-first+1
        require(height<=cells.MAX_MERGE_HEIGHT,"xls_merge_limit")
        budget["merged"]=budget.get("merged",0)+height
        require(budget["merged"]<=cells.MAX_MERGED_COORDINATES,"xls_merge_limit")
        coords={(row,col) for row in range(first,last+1)}
        require(not claimed&coords,"xls_merge_overlap")
        claimed.update(coords)
        ranges.append({"column":col+1,"firstRow":first+1,"lastRow":last+1})
    return sorted(ranges,key=lambda m:(m["firstRow"],m["column"],m["lastRow"]))


def validate_merges(ranges,items):
    """Preserve geometry only; never manufacture a physical cell."""
    occupied={(item["row"],item["column"]):item for item in items}
    for merge in ranges:
        col,first,last=(merge[k] for k in ("column","firstRow","lastRow"))
        anchor=occupied.get((first,col))
        require(anchor is not None and anchor["kind"]!="blank" and
                (anchor["kind"]!="text" or bool(anchor["value"].strip())),
                "xls_merge_anchor")
        for row in range(first+1,last+1):
            target=occupied.get((row,col))
            require(target is None or target["kind"]=="blank",
                    "xls_merge_covered_value")


def read(body,*,_change_research=False):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "sheets":[],"date1904":None,"privateTransientOnly":True,"publicationAllowed":False}
    try:
        stream,_=cfb.workbook_bytes(body)
        gate.stream_preflight(stream)
        lo=struct.unpack_from("<H",body,24)[0]==0x003b
        passive_seen=set()
        budget={"cells":0,"text":0,"references":0,"changeResearch":_change_research is True}
        declared=[]
        sheets={}
        merges={}
        custom={}
        styles=lo_style_table(stream) if lo else []
        shared=[]
        total=0
        sst_pos=None
        sst_end=None
        sst_starts=[]
        if lo:
            budget["usedStrings"]=set()
        epoch=None
        current=None
        globals_done=False
        singleton=set()
        bounds=None
        coords=set()
        columns=[]
        rows={}
        row_blocks=LORowBlocks() if lo else None
        for pos,code,payload in records(stream):
            if code==gate.BOF:
                passive_seen=set()
                current=pos
                if globals_done:
                    sheets[pos]=[]
                    merges[pos]=[]
                    coords=set()
                    columns=[]
                    rows={}
                    row_blocks=LORowBlocks() if lo else None
                    bounds=None
                continue
            if code==gate.EOF:
                if not globals_done:
                    require(epoch is not None and len(styles)>=2,"xls_globals")
                    if lo:
                        require({SST,EXTSST}<=singleton,"xls_lo_extsst")
                    globals_done=True
                else:
                    require(bounds is not None,"xls_dimensions")
                    if lo:
                        row_blocks.finish()
                        lo_geometry_complete(bounds,columns,rows,coords)
                    validate_merges(merges[current],sheets[current])
                current=None
                continue
            if lo and lo_passive_record("sheet" if globals_done else "globals",
                                        code,payload,passive_seen):
                continue
            if not globals_done:
                if lo and code in LO_STYLE_CODES:
                    # All global style bytes were bound before iteration.
                    continue
                if code in {SST,DATEMODE,CODEPAGE} or (lo and code==EXTSST):
                    require(code not in singleton,"xls_duplicate_record")
                    singleton.add(code)
                if code==gate.BOUND:
                    offset,name=gate.bound_sheet(payload)
                    cells.text_value(name,budget)
                    html.guards(name)
                    declared.append(offset)
                elif code==CODEPAGE:
                    require(payload==b"\xb0\x04","xls_codepage")
                elif code==DATEMODE:
                    require(payload in {b"\x00\x00",b"\x01\x00"},"xls_epoch")
                    epoch=payload[0]==1
                elif code==FORMAT:
                    formats(payload,custom)
                elif code==XF:
                    style(payload,styles,custom)
                elif code==SST:
                    total,shared=strings(payload,budget,starts=sst_starts if lo else None)
                    if lo:
                        sst_pos=pos
                        sst_end=pos+4+len(payload)
                elif lo and code==EXTSST:
                    require(sst_pos is not None and pos==sst_end,"xls_lo_extsst")
                    validate_extsst(payload,sst_pos,sst_starts)
                else:
                    raise gate.Held("xls_record_outside_cell_profile")
            else:
                if lo and code==COLINFO:
                    require(bounds is None and not rows and not coords,"xls_lo_column")
                    lo_column(payload,columns)
                    continue
                if lo and code==ROW:
                    require(not merges[current],"xls_lo_row")
                    row_blocks.declare(payload,bounds,rows)
                    continue
                if code==DIMENSIONS:
                    require(bounds is None and not coords and len(payload)==14,
                            "xls_dimensions")
                    r0,r1,c0,c1,reserved=struct.unpack("<IIHHH",payload)
                    require(0<=r0<=r1<=cells.MAX_ROW and 0<=c0<=c1<=cells.MAX_COLUMN
                            and reserved==0,"xls_dimensions")
                    bounds=(r0,r1,c0,c1)
                    if lo:
                        lo_column_bounds(columns,bounds)
                    continue
                if code==MERGECELLS:
                    require(not merges[current],"xls_merge_duplicate_record")
                    merges[current]=merge_ranges(payload,bounds,budget)
                    continue
                require(not merges[current],"xls_merge_record_order")
                require(code in {LABELSST,NUMBER,RK,BLANK,BOOLERR},
                        "xls_record_outside_cell_profile")
                require(bounds is not None,"xls_dimensions")
                if lo:
                    require(len(payload)>=6 and
                            struct.unpack_from("<H",payload,4)[0] in LO_CELL_STYLES,
                            "xls_lo_cell_style")
                    r,c=struct.unpack_from("<HH",payload)
                    require(r in rows and rows[r][0]<=c<rows[r][1],
                            "xls_lo_row")
                item=cell_record(code,payload,styles,shared,budget,epoch)
                coord=(item["row"]-1,item["column"]-1)
                require(coord not in coords and
                        bounds[0]<=coord[0]<bounds[1] and bounds[2]<=coord[1]<bounds[3],
                        "xls_coordinate")
                if lo:
                    row_blocks.consume(*coord,bounds)
                coords.add(coord)
                sheets[current].append(item)
        require(budget["references"]==total,"xls_string_count")
        if lo:
            require(budget["usedStrings"]==set(range(len(shared))),"xls_string_count")
        ordered=[]
        for index,offset in enumerate(declared,1):
            values=sorted(sheets[offset],key=lambda item:(item["row"],item["column"]))
            sheet={"sheetIndex":index,"cells":values}
            if merges[offset]:
                sheet["verticalMerges"]=merges[offset]
            ordered.append(sheet)
        cells.guard_workbook(ordered,budget)
        return {**base,"classification":("private_change_typed_cell_research" if _change_research is True else "private_typed_cell_research"),
                "sheets":ordered,"date1904":epoch}
    except (gate.Held,cells.Held,typed.Held,blocks.Held) as exc:
        return {**base,"quarantineReason":str(exc)}
    except (UnicodeError,struct.error,ValueError,TypeError,KeyError,IndexError,
            ArithmeticError,RuntimeError):
        return {**base,"quarantineReason":"xls_cell_structure"}
