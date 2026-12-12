"""Separate, offline CSV event-change claim research.

Never changes a catalogue, never turns a cancellation into an announcement.
No sender authentication or event identity proof. Existing readers and
their default cancellation guards remain active. Only an explicit old event
identity and, for a reschedule, a distinct new date are accepted.
"""
import csv
import io
import unicodedata

from scripts import ondes_mail_csv_research as reader
from scripts import ondes_mail_spreadsheet_events as events
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_content as content
from scripts import ondes_mail_html_tables as html

SCHEMA="ondes.mail.spreadsheet.changes.v1"
ALIASES={
    "type":"kind","type d'evenement":"kind",
    "statut":"status","statut de l'evenement":"status",
    "ancienne date":"date","date initiale":"date","date d'origine":"date",
    "nouvelle date":"newDate","date de report":"newDate",
    "groupe":"artists","groupes":"artists","artiste":"artists","artistes":"artists",
    "titre":"title","spectacle":"title","nom du festival":"title",
    "salle":"venue","lieu":"venue","ville":"city","commune":"city",
}
STATUS={"annule":"cancel","annulee":"cancel","reporte":"reschedule","reportee":"reschedule"}
REQUIRED={"kind","status","date","venue","city"}
OPTIONAL={"artists","title","newDate"}


def require(ok,reason="spreadsheet_change_structure"):
    blocks.require(ok,reason)


def privacy(value):
    folded=content.folded(value)
    require(not content.RESTRICTED.search(folded),"restricted_notice")
    require(not content.CHILD_PRIVATE.search(folded),"child_privacy_risk")
    require(not blocks.PERSONAL.search(value),"personal_contact_risk")


def header(labels):
    keys=[ALIASES.get(events.label(v)) for v in labels]
    require(all(keys) and len(keys)==len(set(keys)) and REQUIRED<=set(keys)
            and set(keys)<=REQUIRED|OPTIONAL,"spreadsheet_change_header")
    return keys


def decode(body):
    require(type(body) is bytes and 0<len(body)<=reader.MAX_BYTES,"csv_limit")
    text=body.decode("utf-8-sig",errors="strict")
    require(0<len(text)<=content.MAX_TEXT,"csv_limit")
    require(not any(unicodedata.category(c) in {"Cf","Cs"} or
                    (unicodedata.category(c)=="Cc" and c not in "\r\n\t")
                    for c in text),"csv_cell_held")
    require("\r" not in text.replace("\r\n",""),"csv_structure_held")
    privacy(text)
    candidates=[]
    for delimiter in reader.DELIMITERS:
        try:
            labels=next(csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True))
            header(labels)
            candidates.append(delimiter)
        except (blocks.Held,csv.Error,StopIteration):
            continue
    require(len(candidates)==1,"spreadsheet_change_header")
    rows=reader.read_rows(text,candidates[0])
    html.spreadsheet_guards([cell for row in rows for cell in row],allow_change_status=True)
    return header(rows[0]),rows[1:]


def claim(keys,row,number,app,*,sheet_index=1,columns=None):
    values={key:value for key,value in zip(keys,row) if value}
    require(REQUIRED<=set(values),"spreadsheet_change_incomplete")
    change=STATUS.get(events.label(values["status"]))
    require(change is not None,"spreadsheet_change_status")
    require(("newDate" in values)==(change=="reschedule"),"spreadsheet_change_new_date")
    # Only the exact status field may contain change vocabulary. The
    # remainder must pass the original content guards, even when joined.
    html.spreadsheet_guards([v for k,v in values.items() if k!="status"])
    old={k:v for k,v in values.items() if k not in {"status","newDate"}}
    event=blocks.parse_block([events.LABELS[k]+" : "+v for k,v in old.items()],app)
    require(event["kind"] in {"concert","festival","outing"},"spreadsheet_change_kind")
    result={"change":change,"oldEvent":event,"newDate":None,
            "requiresIndependentVerification":True,"mutationAllowed":False}
    if change=="reschedule":
        new=blocks.day(values["newDate"])
        require(new!=event["date"],"spreadsheet_change_new_date")
        result["newDate"]=new
    columns=list(range(1,len(keys)+1)) if columns is None else columns
    origin={k:{"sheetIndex":sheet_index,"row":number,"column":i}
            for i,k in zip(columns,keys) if k in values}
    return result,origin


def analyze_csv(body,app):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "changes":[],"fieldProvenance":[],"privateTransientOnly":True,
          "mutationAllowed":False,**blocks.FLAGS}
    try:
        require(app in blocks.KINDS,"spreadsheet_scope")
        keys,rows=decode(body)
        changes=[]
        origins=[]
        slots={}
        for number,row in enumerate(rows,2):
            item,source=claim(keys,row,number,app)
            slot=events.slot(item["oldEvent"])
            if slot in slots:
                index=slots[slot]
                require(changes[index]==item,"spreadsheet_change_conflict")
                origins[index].append(source)
            else:
                slots[slot]=len(changes)
                changes.append(item)
                origins.append([source])
        require(bool(changes),"spreadsheet_change_incomplete")
        return {**base,"classification":"private_change_research",
                "changes":changes,"fieldProvenance":origins,
                "duplicateRows":len(rows)-len(changes)}
    except blocks.Held as exc:
        return {**base,"quarantineReason":str(exc)}
    except (UnicodeError,csv.Error,ValueError,TypeError,KeyError,IndexError,OverflowError):
        return {**base,"quarantineReason":"spreadsheet_change_structure"}


def workbook_claims(result,app):
    """Only the distinct change-reader contract is admissible here."""
    require(result.get("classification")=="private_change_typed_cell_research" and
            result.get("publicationAllowed") is False,"spreadsheet_change_reader_held")
    for sheet in result["sheets"]:
        require(not sheet.get("verticalMerges"),"spreadsheet_change_merge_held")
        rows={}
        for item in sheet["cells"]:
            if item["kind"]=="blank" or (item["kind"]=="text" and not item["value"].strip()):
                continue
            row=rows.setdefault(item["row"],{})
            require(item["column"] not in row,"spreadsheet_change_structure")
            row[item["column"]]=item
        numbers=sorted(rows)
        require(len(numbers)>=2,"spreadsheet_change_header")
        h=rows[numbers[0]]
        columns=sorted(h)
        require(len(columns)<=events.MAX_COLUMNS and
                all(h[col]["kind"]=="text" for col in columns),"spreadsheet_change_header")
        keys=header([h[col]["value"] for col in columns])
        for number in numbers[1:]:
            data=rows[number]
            require(set(data)<=set(columns),"spreadsheet_change_unlabelled_cell")
            values=[]
            for col,key in zip(columns,keys):
                item=data.get(col)
                if item is None:
                    values.append("")
                    continue
                require(item["kind"]=="text" or
                        (key in {"date","newDate"} and item["kind"]=="date"),
                        "spreadsheet_change_cell_type")
                values.append(item["value"].strip())
            yield claim(keys,values,number,app,sheet_index=sheet["sheetIndex"],columns=columns)


def analyze_workbook(body,app,kind):
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "changes":[],"fieldProvenance":[],"privateTransientOnly":True,
          "mutationAllowed":False,**blocks.FLAGS}
    try:
        require(app in blocks.KINDS,"spreadsheet_scope")
        from scripts import ondes_mail_xlsx_typed as xlsx
        from scripts import ondes_mail_ods_cells as ods
        from scripts import ondes_mail_xls_cells as xls
        readers={"xlsx":xlsx.read,"ods":ods.read,"xls":xls.read}
        require(kind in readers,"spreadsheet_change_format")
        result=readers[kind](body,_change_research=True)
        if result["classification"]=="quarantined":
            return {**base,"quarantineReason":result["quarantineReason"]}
        changes=[]
        origins=[]
        slots={}
        total=0
        for item,origin in workbook_claims(result,app):
            total+=1
            require(total<=events.MAX_EVENTS,"spreadsheet_event_limit")
            slot=events.slot(item["oldEvent"])
            if slot in slots:
                index=slots[slot]
                require(changes[index]==item,"spreadsheet_change_conflict")
                origins[index].append(origin)
            else:
                slots[slot]=len(changes)
                changes.append(item)
                origins.append([origin])
        require(bool(changes),"spreadsheet_change_incomplete")
        return {**base,"classification":"private_change_research",
                "changes":changes,"fieldProvenance":origins,
                "duplicateRows":total-len(changes)}
    except blocks.Held as exc:
        return {**base,"quarantineReason":str(exc)}
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,AttributeError):
        return {**base,"quarantineReason":"spreadsheet_change_structure"}


def analyze_xlsx(body,app):
    return analyze_workbook(body,app,"xlsx")


def analyze_ods(body,app):
    return analyze_workbook(body,app,"ods")


def analyze_xls(body,app):
    return analyze_workbook(body,app,"xls")
