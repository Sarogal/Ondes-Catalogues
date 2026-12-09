"""CSV table research, synthetic/offline only; not connected to MIME or IMAP.

No network, spreadsheet engine, formula evaluation or persistent fields.
Return private transient claims and physical row positions only; never log.
Native document isolation and production provenance must precede integration.
"""
import csv
import io
import unicodedata

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_html_tables as tables

MAX_BYTES=100_000
MAX_ROWS=21
MAX_COLUMNS=18
DELIMITERS=(";",",","\t")
SCHEMA="ondes.mail.csv.research.v1"


def require(ok,reason="csv_structure_held"):
    blocks.require(ok,reason)


def read_rows(text,delimiter):
    reader=csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True)
    rows=[]
    for row in reader:
        require(reader.line_num==len(rows)+1,"csv_multiline_held")
        require(len(rows)<MAX_ROWS and 0<len(row)<=MAX_COLUMNS,"csv_limit")
        clean=[]
        for cell in row:
            require(len(cell)<=blocks.MAX_LINE,"csv_limit")
            require(not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in cell)
                    and '"' not in cell,"csv_cell_held")
            cell=cell.strip()
            require(not cell.startswith(("=","+","-","@")),"csv_active_cell")
            clean.append(cell)
        rows.append(clean)
    require(2<=len(rows)<=MAX_ROWS and len(rows[0])>=2)
    require(all(len(row)==len(rows[0]) and any(row) for row in rows))
    return rows


def header_matches(text,delimiter):
    try:
        labels=next(csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True))
    except (csv.Error,StopIteration):
        return False
    keys=[blocks.ALIASES.get(content.folded(s.strip().replace("’","'"))) for s in labels]
    return 2<=len(keys)<=MAX_COLUMNS and all(keys) and len(keys)==len(set(keys)) and "kind" in keys


def analyze(body,app):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "events":[],"rowProvenance":[],"privateTransientOnly":True,**blocks.FLAGS}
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
        rows=read_rows(text,formats[0])
        tables.guards("\n".join(" ".join(row) for row in rows))
        # Reuse the HTML table profile's exact scope, completeness, duplicate
        # and conflict handling; do not inherit values from adjacent rows.
        events,duplicates=tables.generic("",rows,app)
        provenance=[[] for _ in events]
        for number,values in enumerate(rows[1:],2):
            single,_=tables.generic("",[rows[0],values],app)
            require(len(single)==1)
            provenance[events.index(single[0])].append(number)
        return {**base,"classification":"structured_research","events":events,
                "rowProvenance":provenance,"duplicateBlocks":duplicates}
    except blocks.Held as exc:
        return {**base,"quarantineReason":str(exc)}
    except (UnicodeError,csv.Error,ValueError,TypeError,OverflowError,KeyError,IndexError):
        return {**base,"quarantineReason":"csv_structure_held"}
