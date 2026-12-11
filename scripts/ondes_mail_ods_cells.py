"""Minimal ODS typed-cell fixture reader, no office engine or network.

The same immutable bytes must pass both ZIP and XML gates. This deliberately
supports an unstyled subset and a gated ODF 1.4 style profile, not arbitrary
LibreOffice documents. No names
of sheets, raw documents, or private cell values may be logged or persisted.
"""
import io
import re
import zipfile
from xml.etree import ElementTree as ET

from scripts import ondes_mail_spreadsheet_xml as gate
from scripts import ondes_mail_spreadsheet_zip as envelope
from scripts import ondes_mail_xlsx_cells as cells
from scripts import ondes_mail_xlsx_typed as typed
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_html_tables as html

O="{"+gate.O+"}"
T="{"+gate.T+"}"
TEXT="{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
SCHEMA="ondes.mail.ods.typed-cells.v1"
MAX_SHEETS=cells.MAX_SHEETS
MAX_ROW=cells.MAX_ROW
MAX_COLUMN=cells.MAX_COLUMN
MAX_CELLS=cells.MAX_CELLS


class Held(ValueError):
    """Fixed diagnostic only."""


def require(ok,reason="ods_structure"):
    if not ok:
        raise Held(reason)


def attributes(node,allowed,required=()):
    require(set(required)<=set(node.attrib)<=set(allowed))


def repeat(node,key,limit):
    value=node.get(T+key,"1")
    require(re.fullmatch(r"[1-9][0-9]{0,5}",value) and
            1<=int(value)<=limit,"ods_repeat_limit")
    return int(value)


def paragraph(node,budget):
    require(node.tag==TEXT+"p" and len(node)==0 and not node.attrib,
            "ods_text_structure")
    return cells.text_value(node.text or "",budget)


def time_value(raw):
    # ODF time values are ISO durations. Accept only within-day clock values
    # at exact minute precision, never negative or >=24-hour durations.
    match=re.fullmatch(r"PT(?:(\d{1,2})H)?(?:(\d{1,2})M)?(?:(0{1,2})(?:\.0{1,6})?S)?",raw)
    require(match is not None and any(v is not None for v in match.groups()),
            "ods_time")
    h,m=int(match[1] or "0"),int(match[2] or "0")
    require(h<24 and m<60,"ods_time")
    return f"{h:02d}:{m:02d}"


def decode_cell(node,budget):
    require(node.tag==T+"table-cell","ods_merged_or_unknown_cell")
    attributes(node,{T+"number-columns-repeated",T+"number-rows-spanned",O+"value-type",O+"value",
                     O+"string-value",O+"date-value",O+"time-value",
                     O+"currency",O+"boolean-value"})
    cells.no_text(node)
    kind=node.get(O+"value-type")
    keys=set(node.attrib)-{T+"number-columns-repeated",T+"number-rows-spanned",O+"value-type"}
    if kind is None:
        require(not keys and len(node)==0,"ods_cell_type")
        return "blank",None,"number"
    expected={
        "string":set(),"float":{O+"value"},"percentage":{O+"value"},
        "currency":{O+"value",O+"currency"},"date":{O+"date-value"},
        "time":{O+"time-value"},"boolean":{O+"boolean-value"},
    }
    require(kind in expected,"ods_cell_type")
    require(keys==expected[kind] or (kind=="string" and keys=={O+"string-value"}),
            "ods_cell_type")
    # Typed cells in the first profile contain no separate rendered label.
    # This avoids disagreeing stored values and display text. A text cell
    # may have one simple paragraph and/or an exactly matching string value.
    if kind=="string":
        require(len(node)<=1,"ods_text_structure")
        visible=paragraph(node[0],budget) if len(node) else None
        stored=node.get(O+"string-value")
        if stored is not None:
            stored=cells.text_value(stored,budget)
        require(visible is not None or stored is not None,"ods_text_structure")
        require(visible is None or stored is None or visible==stored,"ods_display_conflict")
        return "text",visible if visible is not None else stored,"text"
    require(len(node)==0,"ods_display_unsupported")
    if kind in {"float","percentage","currency"}:
        raw=node.attrib[O+"value"]
        require(len(raw)<=64 and cells.NUMBER.fullmatch(raw),"ods_number")
        value=typed.numeric(raw)
        if kind=="currency":
            require(node.attrib[O+"currency"]=="EUR","ods_currency")
            amount=value*100
            require(amount.denominator==1 and 0<=amount<=99_999_999,"ods_currency")
            return "eur",int(amount),"eur"
        return "number",raw,"percent" if kind=="percentage" else "number"
    if kind=="date":
        normalized,value=typed.iso_value(node.attrib[O+"date-value"])
        return normalized,value,normalized
    if kind=="time":
        return "time",time_value(node.attrib[O+"time-value"]),"time"
    raw=node.attrib[O+"boolean-value"]
    require(raw in {"true","false"},"ods_boolean")
    return "boolean",raw=="true","number"


def table(node,index,budget):
    attributes(node,{T+"name"},{T+"name"})
    name=cells.text_value(node.attrib[T+"name"],budget)
    html.guards(name)
    require(bool(name.strip()) and len(name)<=100,"ods_sheet_name")
    cells.no_text(node)
    result=[]
    merges=[]
    expected=set()
    covered=set()
    row_number=0
    declared_cols=0
    for row in node:
        if row.tag==T+"table-column":
            require(row_number==0 and len(row)==0,"ods_column_structure")
            attributes(row,{T+"number-columns-repeated"})
            cells.no_text(row)
            declared_cols+=repeat(row,"number-columns-repeated",MAX_COLUMN)
            require(declared_cols<=MAX_COLUMN,"ods_repeat_limit")
            continue
        require(row.tag==T+"table-row","ods_row_structure")
        attributes(row,{T+"number-rows-repeated"})
        cells.no_text(row)
        row_count=repeat(row,"number-rows-repeated",MAX_ROW)
        require(row_number+row_count<=MAX_ROW,"ods_repeat_limit")
        column=0
        row_values=[]
        for item in row:
            count=repeat(item,"number-columns-repeated",MAX_COLUMN)
            require(column+count<=MAX_COLUMN,"ods_repeat_limit")
            position=(row_number+1,column+1)
            if item.tag==T+"covered-table-cell":
                require(not item.attrib and len(item)==0 and
                        not (item.text or "").strip() and row_count==1 and count==1,
                        "ods_covered_cell")
                require(position in expected and position not in covered,"ods_merged_or_unknown_cell")
                covered.add(position)
                column+=1
                continue
            require(all((r,c) not in expected
                        for r in range(row_number+1,row_number+row_count+1)
                        for c in range(column+1,column+count+1)),
                    "ods_merge_covered_value")
            kind,value,meaning=decode_cell(item,budget)
            if T+"number-rows-spanned" in item.attrib:
                height=repeat(item,"number-rows-spanned",cells.MAX_MERGE_HEIGHT)
                require(height>=2 and row_count==count==1 and
                        row_number+height<=MAX_ROW and kind!="blank" and
                        (kind!="text" or bool(value.strip())),"ods_merge_geometry")
                require(len(merges)<cells.MAX_MERGES,"ods_merge_limit")
                budget["merged"]=budget.get("merged",0)+height
                require(budget["merged"]<=cells.MAX_MERGED_COORDINATES,"ods_merge_limit")
                targets={(r,column+1) for r in range(row_number+2,row_number+height+1)}
                require(not targets&expected,"ods_merge_overlap")
                expected.update(targets)
                merges.append({"column":column+1,"firstRow":row_number+1,
                               "lastRow":row_number+height})
            if kind!="blank":
                require(count==1 and row_count==1,"ods_repeated_value")
                row_values.append({"row":row_number+1,"column":column+1,
                                   "kind":kind,"value":value,"formatMeaning":meaning})
            column+=count
        # Bound logical expansion before any subsequent processing, even
        # for runs of empty cells. No materialization of repeated blanks.
        budget["cells"]+=row_count*column
        require(budget["cells"]<=MAX_CELLS,"ods_cell_limit")
        row_number+=row_count
        result.extend(row_values)
    require(expected==covered,"ods_merge_missing_covered")
    cells.guard_values([c["value"] for c in result if c["kind"]=="text"],budget)
    sheet={"sheetIndex":index,"cells":result}
    if merges:
        sheet["verticalMerges"]=merges
    return name,sheet


def styled_tables(root,budget):
    """Adapt only the already validated ODF 1.4 graph in a fresh DOM.

    Caller must have passed the XML gate on the exact immutable archive.
    Strip only proven passive attributes; keep physical cell coordinates.
    Native date text must agree with the stored canonical date before removal.
    """
    ce="{"+gate.CALCEXT+"}"
    spreadsheet=root[3][0]
    tables=list(spreadsheet)[1:-1]
    require(1<=len(tables)<=MAX_SHEETS,"ods_sheet_limit")
    for node in tables:
        require(node.tag==T+"table" and T+"style-name" in node.attrib)
        del node.attrib[T+"style-name"]
        column_defaults=[]
        for row in node:
            require(T+"style-name" in row.attrib)
            del row.attrib[T+"style-name"]
            if row.tag==T+"table-column":
                default=row.attrib.pop(T+"default-cell-style-name",None)
                require(default is not None)
                column_defaults.append(default)
                require(len(column_defaults)<=MAX_COLUMN,"ods_repeat_limit")
                continue
            require(row.tag==T+"table-row" and 0<len(column_defaults)==len(row),
                    "ods_column_structure")
            for column,item in enumerate(row):
                kind=item.get(O+"value-type")
                require(item.attrib.pop(ce+"value-type",None)==kind and
                        kind in {"string","date"},"ods_cell_type")
                # XML gate has already proved that every non-Default
                # style is an ISO date style with Default as sole parent.
                # Recheck effective type before dropping style attributes.
                effective=item.attrib.pop(T+"style-name",column_defaults[column])
                require((kind=="date" and effective!="Default") or
                        (kind=="string" and effective=="Default"),"ods_display_conflict")
                if kind=="date":
                    require(len(item)==1)
                    raw=item.attrib[O+"date-value"]
                    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",raw),
                            "ods_display_conflict")
                    meaning,value=typed.iso_value(raw)
                    require(meaning=="date" and value==raw and
                            paragraph(item[0],budget)==value,"ods_display_conflict")
                    item.remove(item[0])
    return tables


def read(body,*,_change_research=False):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "sheets":[],"privateTransientOnly":True,"publicationAllowed":False}
    try:
        gate.preflight(body,"ods")
        with zipfile.ZipFile(io.BytesIO(body),"r",allowZip64=False) as archive:
            members=set(archive.namelist())
            root=ET.fromstring(archive.read("content.xml"))
        budget={"cells":0,"text":0,"changeResearch":_change_research is True}
        minimal={"mimetype","content.xml","META-INF/manifest.xml"}
        attributes(root,{O+"version"})
        require(root.tag==O+"document-content","ods_version")
        if root.get(O+"version")=="1.4":
            # Every optional passive part has its own XML/ZIP gate.
            required=minimal|{"styles.xml"}
            allowed=required|{"settings.xml","meta.xml","manifest.rdf",gate.ODS_THUMBNAIL}|envelope.ODS_EMPTY_DIRECTORIES
            require(required<=members<=allowed,"ods_extra_parts")
            spreadsheet=styled_tables(root,budget)
        else:
            require(members==minimal,"ods_extra_parts")
            require(root.get(O+"version","1.2") in {"1.2","1.3"},"ods_version")
            cells.no_text(root)
            require(len(root)==1 and root[0].tag==O+"body","ods_structure")
            b=root[0]
            attributes(b,set())
            cells.no_text(b)
            require(len(b)==1 and b[0].tag==O+"spreadsheet","ods_structure")
            spreadsheet=b[0]
            attributes(spreadsheet,set())
            cells.no_text(spreadsheet)
            require(1<=len(spreadsheet)<=MAX_SHEETS,"ods_sheet_limit")
        names=set()
        sheets=[]
        for index,node in enumerate(spreadsheet,1):
            require(node.tag==T+"table","ods_sheet_structure")
            name,result=table(node,index,budget)
            require(name.casefold() not in names,"ods_sheet_name")
            names.add(name.casefold())
            sheets.append(result)
        return {**base,"classification":("private_change_typed_cell_research" if _change_research is True else "private_typed_cell_research"),"sheets":sheets}
    except (Held,gate.Held,envelope.Held,cells.Held,typed.Held,blocks.Held) as exc:
        return {**base,"quarantineReason":str(exc)}
    except (ET.ParseError,zipfile.BadZipFile,ValueError,TypeError,KeyError,IndexError,
            ArithmeticError,RuntimeError):
        return {**base,"quarantineReason":"ods_structure"}
