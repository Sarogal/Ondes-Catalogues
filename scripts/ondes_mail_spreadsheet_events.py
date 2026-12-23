"""Shared spreadsheet row research contract, with first XLSX adapter.

Private transient fixture claims only. No cross-row or cross-sheet inheritance,
source authentication, URL fetching, durable evidence, or publication.
"""
import re
from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_html_tables as html
from scripts import ondes_mail_xlsx_typed as typed

SCHEMA="ondes.mail.spreadsheet.events.v1"
MAX_EVENTS=200
MAX_COLUMNS=18
ALIASES={**blocks.ALIASES,
         "type d'evenement":"kind","categorie d'evenement":"kind",
         "evenement":"title","spectacle":"title","nom du spectacle":"title",
         "nom de l'evenement":"title","nom du lieu":"venue","nom de la salle":"venue",
         "adresse du lieu":"address","lien billetterie":"ticketUrl",
         "lien de billetterie":"ticketUrl","date et heure":"dateTime",
         "tarif (€)":"priceEUR","prix (€)":"priceEUR","tarif en euros":"priceEUR",
         "statut":"status","statut de l'evenement":"status"}
LABELS={v:k for k,v in blocks.ALIASES.items()}
LABELS.update(kind="type",title="titre",artists="artistes",date="date",
              endDate="date de fin",time="horaire",price="tarif",venue="salle",city="commune")
CAPTIONS=html.CAPTIONS
OUTPUT_KEYS={"price":("priceCents","currency"),"age":("ageYears",),
             "reservation":("reservationMode",),"ticketUrl":("ticketUrlPresent",),
             "officialUrl":("officialUrlPresent",)}


def require(ok,reason="spreadsheet_table_structure"):
    blocks.require(ok,reason)


def label(value):
    return content.folded(value.strip().replace("’","'"))


def header_targets(key):
    return {"date","time"} if key=="dateTime" else {"price" if key=="priceEUR" else key}


def coordinate(sheet,item):
    return {"sheetIndex":sheet,"row":item["row"],"column":item["column"]}


def money(cents):
    require(type(cents) is int and 0<=cents<=999999,"spreadsheet_price_range")
    return f"{cents//100}.{cents%100:02d} €"


def value_fields(key,item):
    kind,value=item["kind"],item["value"]
    if kind=="blank" or (kind=="text" and not value.strip()):
        return {}
    if key=="status":
        require(kind=="text" and label(value) in {"confirme","programme","maintenu"},
                "event_change_unverified")
        # A status column is not an authority to publish.
        return {}
    if key=="dateTime":
        if kind=="text":
            kind,value=typed.iso_value(value.strip())
        require(kind=="datetime","spreadsheet_datetime")
        day,time=value.split("T")
        return {"date":day,"time":time}
    if key=="priceEUR":
        # Explicit currency in the header is sufficient only for a plain
        # non-negative decimal amount (no thousands separators or inference).
        if kind=="text" and re.fullmatch(r"[0-9]{1,4}(?:[.,][0-9]{1,2})?",value.strip()):
            amount=typed.numeric(value.strip().replace(",","."))*100
            require(amount.denominator==1,"spreadsheet_price_range")
            return {"price":money(int(amount))}
        if kind=="number" and item["formatMeaning"]=="number":
            amount=typed.numeric(value)*100
            require(amount.denominator==1,"spreadsheet_price_range")
            return {"price":money(int(amount))}
        key="price"
    if kind=="text":
        return {key:value.strip()}
    if key in {"date","endDate"} and kind=="date":
        return {key:value}
    if key=="time" and kind=="time":
        return {key:value}
    if key=="price" and kind=="eur":
        return {key:money(value)}
    if key in {"postalCode","edition"} and kind=="number":
        require(item["formatMeaning"]=="number" and re.fullmatch(r"[0-9]{1,5}",value),
                "spreadsheet_numeric_field")
        return {key:value}
    raise blocks.Held("spreadsheet_cell_type")


# Only independent contextual fields can be shared in this first profile.
# Artist/title, time, tariff, status and links never propagate.
MERGE_FIELDS={"date","venue","city"}
MAX_MERGED_ROWS=256


def apply_vertical_merges(sheet,rows,numbers,keys,header_number,app):
    merges=sheet.get("verticalMerges",[])
    if not merges:
        return {}
    # Do not let a merge manufacture event rows or substitute for an
    # independently stated artist/title. Decide eligibility on raw rows.
    identities={}
    for number in numbers:
        row=rows[number]
        identities[number]={keys.get(col) for col,item in row.items()
                            if item["kind"]=="text" and item["value"].strip()}
    copied={}
    for merge in merges:
        col,first,last=(merge[k] for k in ("column","firstRow","lastRow"))
        require(first>header_number and keys.get(col) in MERGE_FIELDS,
                "spreadsheet_merge_field")
        require(first in identities and col in rows[first],"spreadsheet_merge_anchor")
        anchor=rows[first][col]
        # All rows must already exist and have independently stated
        # identity. A caption cannot substitute for an event identity.
        for number in range(first,last+1):
            require(number in identities and
                    bool(identities[number]&{"artists","title"}),
                    "spreadsheet_merge_missing_identity")
            if number==first:
                continue
            require(col not in rows[number],"spreadsheet_merge_conflict")
            require(len(copied)<MAX_MERGED_ROWS,"spreadsheet_merge_limit")
            rows[number][col]=anchor
            copied[(number,col)]={"targetRow":number,"targetColumn":col,
                                  "mergeFirstRow":first,"mergeLastRow":last}
    return copied


def sheet_rows(sheet,app):
    index=sheet["sheetIndex"]
    rows={}
    for item in sheet["cells"]:
        if item["kind"]=="blank" or (item["kind"]=="text" and not item["value"].strip()):
            continue
        row=rows.setdefault(item["row"],{})
        require(item["column"] not in row)
        row[item["column"]]=item
    require(bool(rows),"spreadsheet_header_unknown")
    numbers=sorted(rows)
    first=rows[numbers[0]]
    caption=None
    if len(first)==1:
        item=next(iter(first.values()))
        if item["kind"]=="text" and label(item["value"]) in CAPTIONS:
            caption=(CAPTIONS[label(item["value"])],coordinate(index,item))
            numbers=numbers[1:]
    require(len(numbers)>=2,"spreadsheet_header_unknown")
    header=rows[numbers[0]]
    require(2<=len(header)<=MAX_COLUMNS,"spreadsheet_header_unknown")
    keys={}
    expanded=set()
    for col,item in header.items():
        require(item["kind"]=="text","spreadsheet_header_unknown")
        key=ALIASES.get(label(item["value"]))
        require(key is not None,"spreadsheet_header_unknown")
        targets=header_targets(key)
        require(not (targets&expanded),"spreadsheet_header_ambiguous")
        expanded.update(targets)
        keys[col]=key
    require(("kind" in expanded)==(caption is None),"spreadsheet_kind_required")
    copied=apply_vertical_merges(sheet,rows,numbers[1:],keys,numbers[0],app)
    result=[]
    for number in numbers[1:]:
        row=rows[number]
        require(set(row)<=set(keys),"spreadsheet_unlabelled_cell")
        values={}
        provenance={}
        if caption:
            values["kind"]=caption[0]
            provenance["kind"]=caption[1]
        for col,item in sorted(row.items()):
            fields=value_fields(keys[col],item)
            require(not (set(fields)&set(values)),"spreadsheet_header_ambiguous")
            for key,value in fields.items():
                values[key]=value
                provenance[key]={**coordinate(index,item),**copied.get((number,col),{})}
        lines=[LABELS[k]+" : "+v for k,v in values.items()]
        event=blocks.parse_block(lines,app)
        # Provenance names match the normalized event, not the input aliases.
        sources={field:source for key,source in provenance.items()
                 for field in OUTPUT_KEYS.get(key,(key,)) if field in event}
        result.append((event,sources))
    return result


def slot(event):
    # Reuse the same conservative event identity granularity as HTML tables.
    folded=content.folded
    if event["kind"]=="festival":
        return ("festival",folded(event["title"]),folded(event["city"]),event["date"][:4])
    return (event["kind"],event.get("date"),folded(event["venue"]),
            folded(event["city"]),folded(event.get("title","")))


def analyze_typed(result,app):
    """Internal adapter contract: only validated typed-cell results, not mail input."""
    base={"schema":SCHEMA,"classification":"quarantined","quarantineReason":None,
          "events":[],"fieldProvenance":[],"privateTransientOnly":True,**blocks.FLAGS}
    try:
        require(app in blocks.KINDS,"spreadsheet_scope")
        require(result.get("classification")=="private_typed_cell_research" and
                result.get("publicationAllowed") is False,"spreadsheet_reader_held")
        events=[]
        origins=[]
        slots={}
        total=0
        for sheet in result["sheets"]:
            for event,sources in sheet_rows(sheet,app):
                total+=1
                require(total<=MAX_EVENTS,"spreadsheet_event_limit")
                key=slot(event)
                if key in slots:
                    pos=slots[key]
                    require(events[pos]==event,"spreadsheet_slot_conflict")
                    origins[pos].append(sources)
                else:
                    slots[key]=len(events)
                    events.append(event)
                    origins.append([sources])
        require(bool(events),"spreadsheet_header_unknown")
        return {**base,"classification":"structured_research","events":events,
                "fieldProvenance":origins,"duplicateRows":total-len(events)}
    except (blocks.Held,typed.Held) as exc:
        return {**base,"quarantineReason":str(exc)}
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError):
        return {**base,"quarantineReason":"spreadsheet_table_structure"}


def analyze_xlsx(body,app):
    return analyze_typed(typed.read(body),app)


def analyze_ods(body,app):
    from scripts import ondes_mail_ods_cells as ods
    return analyze_typed(ods.read(body),app)


def analyze_xls(body,app):
    from scripts import ondes_mail_xls_cells as xls
    return analyze_typed(xls.read(body),app)
