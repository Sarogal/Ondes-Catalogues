"""Minimal XLSX cell reader for private synthetic research only.

Always validate the exact immutable package with both security gates first.
No calculation, format guessing, disk extraction, network or event claims.
Return transient coordinates and typed lexical values; never log or persist.
The worker isolation and durable provenance contracts are not yet integrated.
"""
import io
import posixpath
import re
import unicodedata
import zipfile
from xml.etree import ElementTree as ET

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_spreadsheet_zip as envelope
from scripts import ondes_mail_html_tables as tables
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_content as content

MAX_SHEETS=12
MAX_ROW=250
MAX_COLUMN=64
MAX_CELLS=4000
MAX_STRINGS=4000
MAX_TEXT=100_000
MAX_VALUE=500
MAX_STYLE=4095
SCHEMA="ondes.mail.xlsx.cells.v1"
S="{"+gate.S+"}"
R="{"+gate.R+"}"
P="{"+gate.P+"}"
XML="{"+gate.XML+"}"
NUMBER=re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?")
ADDRESS=re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,5})")
ESCAPED=re.compile(r"_x[0-9A-Fa-f]{4}_",re.I)


class Held(ValueError):
    """Fixed diagnostic only; no source content in exception messages."""


def require(ok,reason="xlsx_structure"):
    if not ok:
        raise Held(reason)


def uint(value,maximum,minimum=0):
    require(isinstance(value,str) and re.fullmatch(r"0|[1-9][0-9]{0,8}",value)
            and minimum<=int(value)<=maximum,"xlsx_index")
    return int(value)


def boolean(value):
    require(value in {"0","1","false","true"},"xlsx_boolean")
    return value in {"1","true"}


def no_text(node):
    require(not (node.text or "").strip() and
            all(not (child.tail or "").strip() for child in node))


def attrs(node,allowed,required=()):
    require(set(required)<=set(node.attrib)<=set(allowed))


def children(node,allowed):
    no_text(node)
    found={}
    for child in node:
        require(child.tag in allowed and child.tag not in found)
        found[child.tag]=child
    return found


CHANGE_STATUS={"annule","annulee","reporte","reportee"}


def privacy_guard(value):
    folded=content.folded(value)
    blocks.require(not content.RESTRICTED.search(folded),"restricted_notice")
    blocks.require(not content.CHILD_PRIVATE.search(folded),"child_privacy_risk")
    blocks.require(not blocks.PERSONAL.search(value),"personal_contact_risk")


def guard_values(values,budget):
    # The change-specific reader may retain exact status tokens only.
    # All privacy guards still inspect the entire text, including statuses.
    # The change adapter must subsequently prove the column role.
    if budget.get("changeResearch") is True:
        tables.spreadsheet_guards(values,allow_change_status=True)
    else:
        tables.spreadsheet_guards(values)


def guard_workbook(sheets,budget):
    """Bound and scan physical text across the entire workbook.

    A shared string referenced repeatedly must consume the expanded
    text budget, not only its original storage size. No joining of event
    fields across sheets; this is solely a conservative rejection scan.
    """
    values=[]
    size=0
    for sheet in sheets:
        for item in sheet["cells"]:
            if item["kind"]!="text":
                continue
            value=item["value"]
            size+=len(value)+(1 if values else 0)
            require(size<=MAX_TEXT,"xlsx_limit")
            values.append(value)
    guard_values(values,budget)


def text_value(value,budget):
    require(isinstance(value,str) and len(value)<=MAX_VALUE and
            not ESCAPED.search(value) and
            not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value),
            "xlsx_text")
    require(not value.lstrip().startswith(("=","+","-","@")),"xlsx_active_text")
    budget["text"]+=len(value)
    require(budget["text"]<=MAX_TEXT,"xlsx_limit")
    guard_values([value],budget)
    return value


def simple_text(node,budget):
    # Rich text and phonetic runs are intentionally outside the first profile.
    attrs(node,())
    no_text(node)
    require(len(node)==1 and node[0].tag==S+"t","xlsx_string")
    t=node[0]
    attrs(t,{XML+"space"})
    require(t.get(XML+"space","default") in {"default","preserve"} and len(t)==0)
    return text_value(t.text or "",budget)


def shared_strings(archive,budget):
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root=ET.fromstring(archive.read("xl/sharedStrings.xml"))
    attrs(root,{"count","uniqueCount"})
    no_text(root)
    require(root.tag==S+"sst" and len(root)<=MAX_STRINGS,"xlsx_limit")
    values=[]
    for node in root:
        require(node.tag==S+"si","xlsx_string")
        values.append(simple_text(node,budget))
    if "uniqueCount" in root.attrib:
        require(uint(root.attrib["uniqueCount"],MAX_STRINGS)==len(values),"xlsx_string")
    if "count" in root.attrib:
        require(uint(root.attrib["count"],MAX_CELLS)>=len(values),"xlsx_string")
    return values


def sheet_binding(archive,budget):
    rels=ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    paths={}
    for node in rels:
        if node.attrib["Type"]==gate.R+"/worksheet":
            target=node.attrib["Target"]
            paths[node.attrib["Id"]]=target[1:] if target.startswith("/") else posixpath.join("xl",target)
    root=ET.fromstring(archive.read("xl/workbook.xml"))
    attrs(root,{"conformance"})
    allowed={S+x for x in ("fileVersion","workbookPr","bookViews","sheets","calcPr",
                           "definedNames","workbookProtection","extLst")}
    nodes=children(root,allowed)
    require(S+"sheets" in nodes)
    for name in ("definedNames","workbookProtection"):
        if S+name in nodes:
            node=nodes[S+name]
            attrs(node,())
            no_text(node)
            require(len(node)==0)
    if S+"extLst" in nodes:
        # The XML gate already validates the exact LibreOffice extension.
        # Independently recheck structure before ignoring it.
        ext=nodes[S+"extLst"]
        attrs(ext,())
        no_text(ext)
        require(len(ext)==1 and ext[0].tag==S+"ext")
        node=ext[0]
        require(node.attrib=={"uri":gate.LO_CALC_URI})
        no_text(node)
        require(len(node)==1 and node[0].tag=="{"+gate.LO+"}extCalcPr")
        leaf=node[0]
        require(leaf.attrib=={"stringRefSyntax":"CalcA1"} and len(leaf)==0)
        no_text(leaf)
    date1904=False
    if S+"workbookPr" in nodes:
        props=nodes[S+"workbookPr"]
        require(len(props)==0)
        no_text(props)
        date1904=boolean(props.get("date1904","0"))
    for name in ("fileVersion","calcPr"):
        if S+name in nodes:
            node=nodes[S+name]
            require(len(node)==0)
            no_text(node)
    if S+"bookViews" in nodes:
        view=nodes[S+"bookViews"]
        no_text(view)
        require(all(c.tag==S+"workbookView" and len(c)==0 and
                    c.get("visibility","visible")=="visible" for c in view))
    sheets=nodes[S+"sheets"]
    attrs(sheets,())
    no_text(sheets)
    require(1<=len(sheets)<=MAX_SHEETS,"xlsx_limit")
    ordered=[]
    names=set()
    ids=set()
    refs=set()
    for node in sheets:
        require(node.tag==S+"sheet" and len(node)==0)
        no_text(node)
        attrs(node,{"name","sheetId","state",R+"id"},{"name","sheetId",R+"id"})
        require(node.get("state","visible")=="visible","xlsx_hidden")
        name=text_value(node.attrib["name"],budget)
        tables.guards(name)
        ident=uint(node.attrib["sheetId"],2**31-1,1)
        ref=node.attrib[R+"id"]
        require(0<len(name)<=31 and name.casefold() not in names and
                ident not in ids and ref in paths and ref not in refs,"xlsx_sheet_binding")
        names.add(name.casefold())
        ids.add(ident)
        refs.add(ref)
        ordered.append(paths[ref])
    require(refs==set(paths),"xlsx_sheet_binding")
    return date1904,ordered


def column(value):
    number=0
    for ch in value:
        number=number*26+ord(ch)-64
    require(1<=number<=MAX_COLUMN,"xlsx_limit")
    return number


def cell(node,row,strings,budget):
    attrs(node,{"r","s","t"},{"r"})
    match=ADDRESS.fullmatch(node.attrib["r"])
    require(match is not None and int(match[2])==row,"xlsx_coordinate")
    col=column(match[1])
    style=uint(node.get("s","0"),MAX_STYLE)
    kind=node.get("t","n")
    no_text(node)
    budget["cells"]+=1
    require(budget["cells"]<=MAX_CELLS,"xlsx_limit")
    if len(node)==0:
        require(kind=="n","xlsx_cell_type")
        return {"row":row,"column":col,"styleIndex":style,"kind":"blank","value":None}
    require(len(node)==1)
    child=node[0]
    if kind=="inlineStr":
        require(child.tag==S+"is")
        value=simple_text(child,budget)
        kind="text"
    else:
        require(child.tag==S+"v" and len(child)==0)
        attrs(child,())
        raw=child.text or ""
        require(0<len(raw)<=MAX_VALUE,"xlsx_cell_type")
        if kind=="s":
            index=uint(raw,len(strings)-1)
            value=text_value(strings[index],budget)
            kind="text"
        elif kind=="n":
            require(len(raw)<=64 and NUMBER.fullmatch(raw),"xlsx_number")
            value=raw
            kind="number"
        elif kind=="b":
            require(raw in {"0","1"},"xlsx_boolean")
            value=raw=="1"
            kind="boolean"
        elif kind=="d":
            # Preserve the typed ISO lexical form, never guess serial dates.
            require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9:.+-]+Z?)?",raw),
                    "xlsx_date_lexical")
            value=raw
            kind="dateLexical"
        else:
            raise Held("xlsx_cell_type")
    return {"row":row,"column":col,"styleIndex":style,"kind":kind,"value":value}


MAX_MERGES=32
MAX_MERGE_HEIGHT=32
MAX_MERGED_COORDINATES=256


def vertical_merges(node,items,budget):
    """Retain explicit geometry only, never fill cells in the raw reader."""
    if node is None:
        return []
    attrs(node,{"count"})
    no_text(node)
    require(1<=len(node)<=MAX_MERGES,"xlsx_merge_limit")
    if "count" in node.attrib:
        require(uint(node.attrib["count"],MAX_MERGES)==len(node),"xlsx_merge_structure")
    occupied={(item["row"],item["column"]):item for item in items}
    claimed=set()
    ranges=[]
    for child in node:
        require(child.tag==S+"mergeCell" and len(child)==0,"xlsx_merge_structure")
        attrs(child,{"ref"},{"ref"})
        no_text(child)
        parts=child.attrib["ref"].split(":")
        require(len(parts)==2,"xlsx_merge_structure")
        start,end=[ADDRESS.fullmatch(part) for part in parts]
        require(start is not None and end is not None,"xlsx_merge_structure")
        col=column(start[1])
        first,last=int(start[2]),int(end[2])
        require(start[1]==end[1] and 1<=first<last<=MAX_ROW,
                "xlsx_merge_geometry")
        require(last-first+1<=MAX_MERGE_HEIGHT,"xlsx_merge_limit")
        coords={(row,col) for row in range(first,last+1)}
        require(not claimed&coords,"xlsx_merge_overlap")
        claimed.update(coords)
        budget["merged"] = budget.get("merged",0)+len(coords)
        require(budget["merged"]<=MAX_MERGED_COORDINATES,"xlsx_merge_limit")
        anchor=occupied.get((first,col))
        require(anchor is not None and anchor["kind"]!="blank" and
                (anchor["kind"]!="text" or bool(anchor["value"].strip())),
                "xlsx_merge_anchor")
        for coordinate in coords-{(first,col)}:
            target=occupied.get(coordinate)
            require(target is None or target["kind"]=="blank",
                    "xlsx_merge_covered_value")
        ranges.append({"column":col,"firstRow":first,"lastRow":last})
    return sorted(ranges,key=lambda m:(m["firstRow"],m["column"],m["lastRow"]))


# Exact passive default print profile observed in a LibreOffice XLSX export.
# Do not interpret or render arbitrary header/footer format codes or text.
PRINT_DEFAULTS={
    "printOptions":{"headings":"false","gridLines":"false","gridLinesSet":"true",
                    "horizontalCentered":"false","verticalCentered":"false"},
    "pageSetup":{"paperSize":"9","scale":"100","fitToWidth":"1","fitToHeight":"1",
                 "pageOrder":"downThenOver","orientation":"portrait","blackAndWhite":"false",
                 "draft":"false","cellComments":"none","firstPageNumber":"1",
                 "useFirstPageNumber":"true","horizontalDpi":"300","verticalDpi":"300","copies":"1"},
}
PRINT_HEADER='&C&"Times New Roman,Regular"&12&A'
PRINT_FOOTER='&C&"Times New Roman,Regular"&12Page &P'


def passive_print(nodes):
    for name,expected in PRINT_DEFAULTS.items():
        node=nodes.get(S+name)
        if node is not None:
            require(node.attrib==expected and len(node)==0,"xlsx_print_profile")
            no_text(node)
    footer=nodes.get(S+"headerFooter")
    if footer is not None:
        require(footer.attrib=={"differentFirst":"false","differentOddEven":"false"}
                and len(footer)==2,"xlsx_print_profile")
        no_text(footer)
        for node,tag,value in zip(footer,("oddHeader","oddFooter"),(PRINT_HEADER,PRINT_FOOTER)):
            require(node.tag==S+tag and not node.attrib and len(node)==0 and
                    node.text==value,"xlsx_print_profile")


def worksheet(archive,path,strings,budget):
    root=ET.fromstring(archive.read(path))
    attrs(root,())
    # Bounded vertical merges and one exact passive print profile; no tables or comments.
    allowed={S+x for x in ("sheetPr","dimension","sheetViews","sheetFormatPr",
                           "cols","sheetData","pageMargins","mergeCells",
                           "printOptions","pageSetup","headerFooter")}
    nodes=children(root,allowed)
    require(S+"sheetData" in nodes)
    passive_print(nodes)
    for name,allowed_children in (
            ("sheetPr",{"outlinePr","pageSetUpPr"}),
            ("sheetViews",{"sheetView"}),("dimension",set()),
            ("sheetFormatPr",set()),("pageMargins",set()),("cols",{"col"})):
        node=nodes.get(S+name)
        if node is None:
            continue
        no_text(node)
        if name=="sheetFormatPr":
            require(not boolean(node.get("zeroHeight","0")),"xlsx_hidden")
        for child in node:
            require(child.tag in {S+x for x in allowed_children})
            no_text(child)
            if name=="cols":
                require(not boolean(child.get("hidden","0")) and
                        not boolean(child.get("collapsed","0")),"xlsx_hidden")
                require(uint(child.get("min"),16384,1)<=uint(child.get("max"),16384,1))
            if name=="sheetViews":
                require(all(g.tag in {S+"pane",S+"selection"} and len(g)==0
                            and not (g.text or "").strip() for g in child))
            else:
                require(len(child)==0)
    data=nodes[S+"sheetData"]
    attrs(data,())
    no_text(data)
    last_row=0
    cells=[]
    for node in data:
        require(node.tag==S+"row")
        attrs(node,{"r","spans","s","customFormat","ht","customHeight","hidden",
                    "outlineLevel","collapsed","thickTop","thickBot","ph"},{"r"})
        require(not boolean(node.get("hidden","0")) and
                not boolean(node.get("collapsed","0")),"xlsx_hidden")
        require(node.get("ht") not in {"0","0.0"},"xlsx_hidden")
        no_text(node)
        row=uint(node.attrib["r"],MAX_ROW,1)
        require(row>last_row,"xlsx_coordinate")
        last_row=row
        last_col=0
        for item in node:
            require(item.tag==S+"c")
            result=cell(item,row,strings,budget)
            require(result["column"]>last_col,"xlsx_coordinate")
            last_col=result["column"]
            cells.append(result)
    merges=vertical_merges(nodes.get(S+"mergeCells"),cells,budget)
    return cells,merges


def read(body,*,_change_research=False):
    """All-or-nothing private transient fixture output. No automatic handoff."""
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "sheets":[],"date1904":None,"privateTransientOnly":True,"publicationAllowed":False}
    try:
        gate.preflight(body,"xlsx")
        budget={"cells":0,"text":0,"changeResearch":_change_research is True}
        with zipfile.ZipFile(io.BytesIO(body),"r",allowZip64=False) as archive:
            date1904,paths=sheet_binding(archive,budget)
            strings=shared_strings(archive,budget)
            sheets=[]
            for index,path in enumerate(paths,1):
                values,merges=worksheet(archive,path,strings,budget)
                sheet={"sheetIndex":index,"cells":values}
                if merges:
                    sheet["verticalMerges"]=merges
                sheets.append(sheet)
        # Recheck physical text including boundaries between visible sheets.
        guard_workbook(sheets,budget)
        return {**base,"classification":("private_change_cell_research" if _change_research is True else "private_cell_research"),"date1904":date1904,
                "sheets":sheets}
    except (Held,gate.Held,envelope.Held,blocks.Held) as exc:
        return {**base,"quarantineReason":str(exc)}
    except (ET.ParseError,zipfile.BadZipFile,ValueError,TypeError,KeyError,IndexError,
            OverflowError,RuntimeError):
        return {**base,"quarantineReason":"xlsx_structure"}
