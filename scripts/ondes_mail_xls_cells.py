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
MERGECELLS=0x00e5


def require(ok,reason="xls_cell_structure"):
    gate.require(ok,reason)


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


def unicode_string(payload,pos,limit):
    require(pos+3<=len(payload),"xls_string")
    length,flag=struct.unpack_from("<HB",payload,pos)
    require(length<=limit and flag in {0,1},"xls_string")
    end=pos+3+length*(2 if flag else 1)
    require(end<=len(payload),"xls_string")
    return payload[pos+3:end].decode("utf-16-le" if flag else "latin-1"),end


def strings(payload,budget):
    require(len(payload)>=8,"xls_string")
    total,unique=struct.unpack_from("<II",payload)
    require(0<=unique<=total<=cells.MAX_CELLS and unique<=cells.MAX_STRINGS,
            "xls_string_limit")
    pos=8
    values=[]
    for _ in range(unique):
        value,pos=unicode_string(payload,pos,cells.MAX_VALUE)
        values.append(cells.text_value(value,budget))
    require(pos==len(payload),"xls_string")
    return total,values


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
        budget={"cells":0,"text":0,"references":0,"changeResearch":_change_research is True}
        declared=[]
        sheets={}
        merges={}
        custom={}
        styles=[]
        shared=[]
        total=0
        epoch=None
        current=None
        globals_done=False
        singleton=set()
        bounds=None
        coords=set()
        for pos,code,payload in records(stream):
            if code==gate.BOF:
                current=pos
                if globals_done:
                    sheets[pos]=[]
                    merges[pos]=[]
                    coords=set()
                    bounds=None
                continue
            if code==gate.EOF:
                if not globals_done:
                    require(epoch is not None and len(styles)>=2,"xls_globals")
                    globals_done=True
                else:
                    require(bounds is not None,"xls_dimensions")
                    validate_merges(merges[current],sheets[current])
                current=None
                continue
            if not globals_done:
                if code in {SST,DATEMODE,CODEPAGE}:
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
                    total,shared=strings(payload,budget)
                else:
                    raise gate.Held("xls_record_outside_cell_profile")
            else:
                if code==DIMENSIONS:
                    require(bounds is None and not coords and len(payload)==14,
                            "xls_dimensions")
                    r0,r1,c0,c1,reserved=struct.unpack("<IIHHH",payload)
                    require(0<=r0<=r1<=cells.MAX_ROW and 0<=c0<=c1<=cells.MAX_COLUMN
                            and reserved==0,"xls_dimensions")
                    bounds=(r0,r1,c0,c1)
                    continue
                if code==MERGECELLS:
                    require(not merges[current],"xls_merge_duplicate_record")
                    merges[current]=merge_ranges(payload,bounds,budget)
                    continue
                require(not merges[current],"xls_merge_record_order")
                require(code in {LABELSST,NUMBER,RK,BLANK,BOOLERR},
                        "xls_record_outside_cell_profile")
                require(bounds is not None,"xls_dimensions")
                item=cell_record(code,payload,styles,shared,budget,epoch)
                coord=(item["row"]-1,item["column"]-1)
                require(coord not in coords and
                        bounds[0]<=coord[0]<bounds[1] and bounds[2]<=coord[1]<bounds[3],
                        "xls_coordinate")
                coords.add(coord)
                sheets[current].append(item)
        require(budget["references"]==total,"xls_string_count")
        ordered=[]
        for index,offset in enumerate(declared,1):
            values=sorted(sheets[offset],key=lambda item:(item["row"],item["column"]))
            cells.guard_values([item["value"] for item in values if item["kind"]=="text"],budget)
            sheet={"sheetIndex":index,"cells":values}
            if merges[offset]:
                sheet["verticalMerges"]=merges[offset]
            ordered.append(sheet)
        return {**base,"classification":("private_change_typed_cell_research" if _change_research is True else "private_typed_cell_research"),
                "sheets":ordered,"date1904":epoch}
    except (gate.Held,cells.Held,typed.Held,blocks.Held) as exc:
        return {**base,"quarantineReason":str(exc)}
    except (UnicodeError,struct.error,ValueError,TypeError,KeyError,IndexError,
            ArithmeticError,RuntimeError):
        return {**base,"quarantineReason":"xls_cell_structure"}
