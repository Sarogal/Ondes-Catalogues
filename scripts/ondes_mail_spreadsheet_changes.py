"""Separate, offline CSV event-change claim research.

Never changes a catalogue, never turns a cancellation into an announcement.
No sender authentication or event identity proof. Existing readers and
their cancellation guards are untouched. Only an explicit old event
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
    privacy("\n".join(" ".join(row) for row in rows))
    return header(rows[0]),rows[1:]


def claim(keys,row,number,app):
    values={key:value for key,value in zip(keys,row) if value}
    require(REQUIRED<=set(values),"spreadsheet_change_incomplete")
    change=STATUS.get(events.label(values["status"]))
    require(change is not None,"spreadsheet_change_status")
    require(("newDate" in values)==(change=="reschedule"),"spreadsheet_change_new_date")
    # Only the exact status field may contain change vocabulary. The
    # remainder must pass the original content guards, even when joined.
    html.guards(" ".join(v for k,v in values.items() if k!="status"))
    old={k:v for k,v in values.items() if k not in {"status","newDate"}}
    event=blocks.parse_block([events.LABELS[k]+" : "+v for k,v in old.items()],app)
    require(event["kind"] in {"concert","festival","outing"},"spreadsheet_change_kind")
    result={"change":change,"oldEvent":event,"newDate":None,
            "requiresIndependentVerification":True,"mutationAllowed":False}
    if change=="reschedule":
        new=blocks.day(values["newDate"])
        require(new!=event["date"],"spreadsheet_change_new_date")
        result["newDate"]=new
    origin={k:{"sheetIndex":1,"row":number,"column":i}
            for i,k in enumerate(keys,1) if k in values}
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
