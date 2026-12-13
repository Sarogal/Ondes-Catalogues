"""Conservative XLSX style and temporal normalization for offline fixtures.

The underlying cell reader checks the exact ZIP/XML bytes. No formula
evaluation, locale inference, currency inference, event claims or publishing.
Only explicit supported format codes are interpreted. All outputs are private
transient research, not a rendering of Excel or proof of visible content.
"""
import datetime as dt
from decimal import Decimal
from fractions import Fraction
import io
import re
import zipfile
from xml.etree import ElementTree as ET

from scripts import ondes_mail_xlsx_cells as cells

S=cells.S
SCHEMA="ondes.mail.xlsx.typed-cells.v1"
MAX_FORMATS=256
MAX_FORMAT_ID=65535
MAX_STYLES=4096
MAX_DAY=2_958_465
# One millisecond tolerance solely for minute values serialized as decimals.
MINUTE_TOLERANCE=Fraction(1,60_000)
BUILTIN={0:"number",1:"number",2:"number",3:"number",4:"number",
         9:"percent",10:"percent",11:"number",14:"date",15:"date",
         16:"partialDate",17:"partialDate",18:"time",19:"time",20:"time",
         21:"time",22:"datetime",37:"number",38:"number",39:"number",
         40:"number",45:"time",46:"duration",47:"duration",48:"number",49:"text"}
CUSTOM={
    "yyyy-mm-dd":"date",r"yyyy\-mm\-dd":"date","dd/mm/yyyy":"date","d/m/yyyy":"date",
    "dd/mm/yy":"date","d/m/yy":"date","mm/dd/yyyy":"date",
    "m/d/yy":"date","dd-mm-yyyy":"date","d-mmm-yy":"date",
    "dd.mm.yyyy":"date","dd/mm":"partialDate","dd-mmm":"partialDate",
    "hh:mm":"time","h:mm":"time","hh:mm:ss":"time","h:mm:ss":"time",
    "h:mm am/pm":"time","hh:mm am/pm":"time",
    "yyyy-mm-dd hh:mm":"datetime","dd/mm/yyyy hh:mm":"datetime",
    "dd/mm/yyyy h:mm":"datetime","dd/mm/yy h:mm":"datetime",
    "yyyy-mm-dd h:mm:ss":"datetime",
    "0":"number","0.00":"number","#,##0":"number","#,##0.00":"number",
    "general":"number","@":"text","0%":"percent","0.00%":"percent",
    "[h]:mm":"duration","[h]:mm:ss":"duration",
    '0.00 "€"':"eur",'#,##0.00 "€"':"eur",'0 "€"':"eur",
    '0.00"€"':"eur",'#,##0.00"€"':"eur",
    '€0.00':"eur",'€#,##0.00':"eur",
}


class Held(ValueError):
    """Fixed diagnostic only."""


def require(ok,reason="xlsx_style"):
    if not ok:
        raise Held(reason)


def uint(value,maximum,minimum=0):
    return cells.uint(value,maximum,minimum)


def counted(node,tag,maximum,*,allow_empty=False):
    cells.attrs(node,{"count"})
    cells.no_text(node)
    require((0<len(node)<=maximum or
             (allow_empty and len(node)==0 and node.get("count")=="0")) and
            all(x.tag==S+tag for x in node))
    if "count" in node.attrib:
        require(uint(node.attrib["count"],maximum)==len(node))
    return list(node)


def xf_format(node,custom,parents=None,*,general_ids=frozenset()):
    cells.attrs(node,{"numFmtId","fontId","fillId","borderId","xfId",
                      "applyNumberFormat","applyFont","applyFill","applyBorder",
                      "applyAlignment","applyProtection","quotePrefix","pivotButton"})
    cells.no_text(node)
    seen=set()
    for child in node:
        require(child.tag in {S+"alignment",S+"protection"} and
                child.tag not in seen and len(child)==0)
        cells.no_text(child)
        seen.add(child.tag)
    ident=uint(node.get("numFmtId","0"),MAX_FORMAT_ID)
    if ident>=164:
        require(ident in custom,"xlsx_format_missing")
    apply=node.get("applyNumberFormat")
    if apply is not None:
        apply=cells.boolean(apply)
    if parents is None:
        require("xfId" not in node.attrib)
        require(apply is not False or ident==0,"xlsx_style_inheritance")
    else:
        if "xfId" in node.attrib:
            parent=parents[uint(node.attrib["xfId"],len(parents)-1)]
        else:
            require(len(parents)<=1,"xlsx_style_inheritance")
            parent=parents[0] if parents else 0
        # A differing direct format with no flag is a common OOXML producer
        # convention; explicit false or an ambiguous nondefault base is held.
        require(apply is not False or ident==parent,"xlsx_style_inheritance")
        require(apply is True or parent==0 or parent in general_ids or ident==parent,
                "xlsx_style_inheritance")
    return ident


def style_table(archive):
    if "xl/styles.xml" not in archive.namelist():
        return [(0,"number")]
    root=ET.fromstring(archive.read("xl/styles.xml"))
    require(root.tag==S+"styleSheet")
    cells.attrs(root,())
    nodes=cells.children(root,{S+x for x in ("numFmts","fonts","fills","borders",
        "cellStyleXfs","cellXfs","cellStyles","dxfs","tableStyles","colors")})
    custom={}
    general_ids=set()
    if S+"numFmts" in nodes:
        for node in counted(nodes[S+"numFmts"],"numFmt",MAX_FORMATS,allow_empty=True):
            cells.attrs(node,{"numFmtId","formatCode"},{"numFmtId","formatCode"})
            cells.no_text(node)
            require(len(node)==0)
            ident=uint(node.attrib["numFmtId"],MAX_FORMAT_ID,164)
            code=node.attrib["formatCode"]
            require(ident not in custom and 0<len(code)<=128)
            custom[ident]=CUSTOM.get(code.casefold(),"unsupported")
            if code.casefold()=="general":
                general_ids.add(ident)
    parents=[]
    if S+"cellStyleXfs" in nodes:
        parents=[xf_format(node,custom) for node in
                 counted(nodes[S+"cellStyleXfs"],"xf",MAX_STYLES)]
    require(S+"cellXfs" in nodes)
    ids=[xf_format(node,custom,parents,general_ids=general_ids) for node in
         counted(nodes[S+"cellXfs"],"xf",MAX_STYLES)]
    return [(ident,custom.get(ident,BUILTIN.get(ident,"unsupported"))) for ident in ids]


def serial_day(value,date1904):
    require(0<=value<=MAX_DAY,"xlsx_date_range")
    if date1904:
        base=dt.date(1904,1,1)
    else:
        require(value!=60 and value>=1,"xlsx_1900_leap")
        base=dt.date(1899,12,31) if value<60 else dt.date(1899,12,30)
    try:
        return (base+dt.timedelta(days=value)).isoformat()
    except OverflowError:
        raise Held("xlsx_date_range") from None


def minute_time(value):
    require(0<=value<1,"xlsx_time_range")
    exact=value*1440
    nearest=(exact+Fraction(1,2))//1
    require(0<=nearest<1440 and abs(exact-nearest)<=MINUTE_TOLERANCE,
            "xlsx_time_precision")
    return f"{nearest//60:02d}:{nearest%60:02d}"


def numeric(raw):
    value=Decimal(raw)
    require(value.is_finite() and len(value.as_tuple().digits)<=32 and
            -32<=value.as_tuple().exponent<=32,"xlsx_number_range")
    return Fraction(value)


def temporal(raw,kind,date1904):
    value=numeric(raw)
    if kind=="time":
        return minute_time(value)
    require(0<=value<=MAX_DAY+1,"xlsx_date_range")
    day=value//1
    fraction=value-day
    date=serial_day(day,date1904)
    if kind=="date":
        require(fraction==0,"xlsx_date_fraction")
        return date
    return date+"T"+minute_time(fraction)


def iso_value(raw):
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",raw):
            return "date",dt.date.fromisoformat(raw).isoformat()
        require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::00(?:\.0{1,6})?)?",raw),
                "xlsx_iso_date")
        value=dt.datetime.fromisoformat(raw)
        return "datetime",value.isoformat(timespec="minutes")
    except ValueError as exc:
        if isinstance(exc,Held):
            raise
        raise Held("xlsx_iso_date") from None


def normalize(item,styles,date1904):
    index=item["styleIndex"]
    require(0<=index<len(styles),"xlsx_style_index")
    fmt,meaning=styles[index]
    kind=item["kind"]
    value=item["value"]
    result={**item,"formatId":fmt,"formatMeaning":meaning}
    if kind=="number":
        require(meaning not in {"unsupported","text","partialDate","duration"},
                "xlsx_format_unsupported")
        if meaning in {"date","time","datetime"}:
            result.update(kind=meaning,value=temporal(value,meaning,date1904))
        elif meaning=="eur":
            amount=numeric(value)*100
            require(amount.denominator==1 and 0<=amount<=999_999_99,"xlsx_price_range")
            result.update(kind="eur",value=int(amount))
        # Number and percentage remain lexical; never infer a tariff.
    elif kind=="dateLexical":
        normalized,date=iso_value(value)
        require(meaning in {"number",normalized},"xlsx_format_conflict")
        result.update(kind=normalized,value=date)
    elif kind!="blank":
        require(meaning in {"number","text"},"xlsx_format_conflict")
    return result


def sheet_defaults(archive):
    # The cell reader does not expose inherited row/column formatting.
    # Hold these overrides until a tested precedence contract exists.
    for path in archive.namelist():
        if not re.fullmatch(r"xl/worksheets/sheet[1-9][0-9]{0,3}\.xml",path):
            continue
        root=ET.fromstring(archive.read(path))
        for node in root.iter():
            if node.tag==S+"row":
                require(node.get("s","0")=="0" and
                        not cells.boolean(node.get("customFormat","0")),
                        "xlsx_style_inheritance")
                if "ht" in node.attrib:
                    require(numeric(node.attrib["ht"])>0,"xlsx_hidden")
            if node.tag==S+"col":
                require(node.get("style","0")=="0","xlsx_style_inheritance")
                if "width" in node.attrib:
                    require(numeric(node.attrib["width"])>0,"xlsx_hidden")


def read(body,*,_change_research=False):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "sheets":[],"date1904":None,"privateTransientOnly":True,"publicationAllowed":False}
    result=cells.read(body,_change_research=_change_research)
    expected="private_change_cell_research" if _change_research is True else "private_cell_research"
    if result["classification"]!=expected:
        return {**base,"quarantineReason":result["quarantineReason"]}
    try:
        with zipfile.ZipFile(io.BytesIO(body),"r",allowZip64=False) as archive:
            styles=style_table(archive)
            sheet_defaults(archive)
        date1904=result["date1904"]
        sheets=[{"sheetIndex":sheet["sheetIndex"],
                 "cells":[normalize(item,styles,date1904) for item in sheet["cells"]],
                 **({"verticalMerges":sheet["verticalMerges"]} if "verticalMerges" in sheet else {})}
                for sheet in result["sheets"]]
        return {**base,"classification":("private_change_typed_cell_research" if _change_research is True else "private_typed_cell_research"),"date1904":date1904,
                "sheets":sheets}
    except (Held,cells.Held) as exc:
        return {**base,"quarantineReason":str(exc)}
    except (ET.ParseError,zipfile.BadZipFile,ValueError,TypeError,KeyError,IndexError,
            ArithmeticError,OverflowError,RuntimeError):
        return {**base,"quarantineReason":"xlsx_style"}
