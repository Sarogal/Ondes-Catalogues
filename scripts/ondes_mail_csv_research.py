"""CSV table research, synthetic/offline only; not connected to MIME or IMAP.

No network, spreadsheet engine, formula evaluation or persistent fields.
Return private transient claims and physical row/column positions; never log.
Native document isolation and production provenance must precede integration.
"""
import csv
import io
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_html_tables as tables
from scripts import ondes_mail_spreadsheet_events as events

MAX_BYTES=100_000
MAX_ROWS=21  # Legacy CSV change-research ceiling (header included).
DISCOVERY_MAX_ROWS=81  # Header + at most 80 explicit announcements.
MAX_COLUMNS=18
DELIMITERS=(";",",","\t")
SCHEMA="ondes.mail.csv.research.v1"


def require(ok,reason="csv_structure_held"):
    blocks.require(ok,reason)


def read_rows(text,delimiter,*,max_rows=MAX_ROWS):
    require(max_rows in {MAX_ROWS,DISCOVERY_MAX_ROWS},"csv_limit")
    reader=csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True)
    rows=[]
    for row in reader:
        require(reader.line_num==len(rows)+1,"csv_multiline_held")
        require(len(rows)<max_rows and 0<len(row)<=MAX_COLUMNS,"csv_limit")
        clean=[]
        for cell in row:
            require(len(cell)<=blocks.MAX_LINE,"csv_limit")
            require(not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in cell)
                    and '"' not in cell,"csv_cell_held")
            cell=cell.strip()
            require(not cell.startswith(("=","+","-","@")),"csv_active_cell")
            clean.append(cell)
        rows.append(clean)
    require(2<=len(rows)<=max_rows and len(rows[0])>=2)
    require(all(len(row)==len(rows[0]) and any(row) for row in rows))
    return rows


def header_matches(text,delimiter):
    try:
        labels=next(csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True))
    except (csv.Error,StopIteration):
        return False
    keys=[events.ALIASES.get(events.label(s)) for s in labels]
    if not (2<=len(keys)<=MAX_COLUMNS and all(keys) and "kind" in keys):
        return False
    expanded=set()
    for key in keys:
        targets=events.header_targets(key)
        if targets&expanded:
            return False
        expanded.update(targets)
    return True


def analyze(body,app):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "events":[],"rowProvenance":[],"fieldProvenance":[],"privateTransientOnly":True,**blocks.FLAGS}
    try:
        require(app in blocks.KINDS,"csv_scope")
        require(type(body) is bytes and 0<len(body)<=MAX_BYTES,"csv_limit")
        text=body.decode("utf-8-sig",errors="strict")
        require(0<len(text)<=content.MAX_TEXT,"csv_limit")
        require(not any(unicodedata.category(c) in {"Cf","Cs"} or
                        (unicodedata.category(c)=="Cc" and c not in "\r\n\t")
                        for c in text),"csv_cell_held")
        # No bare CR or hidden/multiline rows. The CSV parser never evaluates cells.
        require("\r" not in text.replace("\r\n",""),"csv_structure_held")
        tables.guards(text)
        formats=[d for d in DELIMITERS if header_matches(text,d)]
        require(len(formats)==1,"csv_header_held")
        rows=read_rows(text,formats[0],max_rows=DISCOVERY_MAX_ROWS)
        tables.spreadsheet_guards([cell for row in rows for cell in row])
        # CSV has no intrinsic numeric or temporal cell types. Preserve every
        # field as text and let only the shared explicit field rules interpret it.
        result=events.analyze_typed({
            "classification":"private_typed_cell_research",
            "publicationAllowed":False,
            "sheets":[{"sheetIndex":1,"cells":[
                {"row":number,"column":column,"kind":"text","value":value,
                 "formatMeaning":"text"}
                for number,row in enumerate(rows,1)
                for column,value in enumerate(row,1)]}],
        },app)
        if result["classification"]!="structured_research":
            # Preserve the previous conflict diagnostic for legacy CSV clients.
            reason=result["quarantineReason"]
            if reason=="spreadsheet_slot_conflict":
                reason="html_slot_conflict"
            return {**base,"quarantineReason":reason}
        provenance=result["fieldProvenance"]
        return {**base,"classification":"structured_research",
                "events":result["events"],"fieldProvenance":provenance,
                "rowProvenance":[[origin["kind"]["row"] for origin in group]
                                 for group in provenance],
                "duplicateBlocks":result["duplicateRows"]}
    except blocks.Held as exc:
        return {**base,"quarantineReason":str(exc)}
    except (UnicodeError,csv.Error,ValueError,TypeError,OverflowError,KeyError,IndexError):
        return {**base,"quarantineReason":"csv_structure_held"}
