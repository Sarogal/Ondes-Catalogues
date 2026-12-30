"""Synthetic-only explicit event-block extraction, not connected to IMAP.

Output contains transient PRIVATE research fields, including names. Do not
persist, log, transmit or publish it. There is no sender/public-use proof.
No free-text inference, network, geocoding, or catalogue mutation.
"""
import datetime as dt
import re
from urllib.parse import urlsplit

from scripts import ondes_mail_content as content

MAX_BLOCKS=40
MAX_LINE=500
MAX_NAMES=30
SCHEMA="ondes.mail.explicit-event-research.v1"
KINDS={
    "grossesondes":{"concert":"concert","festival":"festival"},
    "ptitesondes":{"sortie":"outing","sortie jeunesse":"outing",
                   "spectacle jeunesse":"outing","lieu permanent":"permanent_place"},
}
ALIASES={
    "type":"kind","artiste":"artists","artistes":"artists",
    "groupe":"artists","groupes":"artists","programmation":"artists",
    "nom du festival":"title","festival":"title","titre":"title",
    "nom":"title","edition":"edition","date":"date","date de debut":"date",
    "date de fin":"endDate","horaire":"time","heure":"time",
    "salle":"venue","lieu":"venue","adresse":"address","commune":"city",
    "ville":"city","code postal":"postalCode","organisateur":"organizer",
    "tarif":"price","prix":"price","age":"age","tranche d'age":"age",
    "reservation":"reservation","billetterie":"ticketUrl","site officiel":"officialUrl",
}
COMMON={"kind","title","venue","address","city","postalCode","organizer",
        "officialUrl","reservation"}
EVENT={"date","time","endDate","price","ticketUrl"}
FIELDS={
    "concert":COMMON|EVENT|{"artists"},
    "festival":COMMON|EVENT|{"artists","edition"},
    "outing":COMMON|EVENT|{"age"},
    "permanent_place":COMMON|{"age"},
}
PERSONAL=re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|"
                    r"(?<!\d)(?:\+33[ .-]?[1-9]|0[1-9])(?:[ .-]?\d{2}){4}(?!\d)")
URLISH=re.compile(r"(?i)(?:https?://|www\.|mailto:)")
RESERVATION={"obligatoire":"required","conseillee":"recommended",
             "sans reservation":"not_required"}
FLAGS={"senderAuthenticated":False,"publicUseVerified":False,
       "eventIdentityVerified":False,"publicationAllowed":False}


class Held(ValueError):
    pass


def require(ok,reason="ambiguous_block"):
    if not ok:
        raise Held(reason)


def field_text(value):
    require(0<len(value)<=200 and not PERSONAL.search(value)
            and not URLISH.search(value)
            and not any(ord(c)<32 or ord(c)==127 for c in value),
            "unsafe_free_field")
    return value


def day(value):
    folded=content.folded(value)
    require(content.DATE_RE.fullmatch(folded) or content.FRENCH_DATE.fullmatch(folded),
            "date_not_explicit")
    values=content.date_hints(folded)
    require(len(values)==1,"date_not_explicit")
    return values[0]


def hour(value):
    match=content.TIME_RE.fullmatch(content.folded(value))
    require(match is not None,"time_not_explicit")
    h,m1,m2=match.groups()
    return f"{int(h):02d}:{m1 or m2 or '00'}"


def cents(value):
    text=content.folded(value)
    if text in {"gratuit","gratuite","entree libre"}:
        return 0
    match=re.fullmatch(r"(\d{1,4})(?:[,.](\d{2}))?\s*(?:€|eur|euros?)",text)
    require(match is not None,"price_ambiguous")
    return int(match[1])*100+int(match[2] or 0)


def age(value):
    text=content.folded(value)
    pair=re.fullmatch(r"(\d{1,2})\s*(?:-|a)\s*(\d{1,2})\s*ans",text)
    lower=re.fullmatch(r"a partir de (\d{1,2})\s*ans",text)
    if pair:
        lo,hi=int(pair[1]),int(pair[2])
    elif lower:
        lo,hi=int(lower[1]),None
    else:
        raise Held("age_ambiguous")
    require(0<=lo<=18 and (hi is None or lo<=hi<=18),"age_ambiguous")
    return {"minimumYears":lo,"maximumYears":hi}


def link_present(value):
    """Only recognize syntax; never return URL or assume a public link."""
    try:
        require(value.isascii() and len(value)<=400 and not any(c.isspace() for c in value),
                "link_held")
        url=urlsplit(value)
        require(url.scheme=="https" and url.netloc==url.hostname
                and url.hostname is not None
                and bool(re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,24}",url.hostname))
                and not url.query and not url.fragment and "\\" not in value,
                "link_held")
        require(not url.hostname.endswith((".local",".internal",".localhost"))
                and not any(p in {".",".."} for p in url.path.split("/"))
                and "%" not in url.path,"link_held")
    except (ValueError,TypeError):
        raise Held("link_held") from None
    return True


def parse_block(lines,app):
    values={}
    for line in lines:
        label,sep,value=line.partition(":")
        require(bool(sep) and len(line)<=MAX_LINE)
        label=content.folded(label.strip().replace("’","'"))
        key=ALIASES.get(label)
        require(key is not None and key not in values and bool(value.strip()))
        values[key]=value.strip()
    kind=KINDS[app].get(content.folded(values.get("kind","")))
    require(kind is not None,"kind_outside_scope")
    require(set(values)<=FIELDS[kind],"field_outside_scope")
    required={"kind","venue","city"}
    if kind!="permanent_place":
        required.add("date")
    if kind=="concert":
        required.add("artists")
    else:
        required.add("title")
    require(required<=set(values),"incomplete_block")
    row={"kind":kind,"app":app,**FLAGS}
    for key,value in values.items():
        if key=="kind":
            continue
        if key in {"date","endDate"}:
            row[key]=day(value)
        elif key=="time":
            row[key]=hour(value)
        elif key=="price":
            row["priceCents"]=cents(value)
            row["currency"]="EUR"
        elif key=="age":
            row["ageYears"]=age(value)
        elif key=="postalCode":
            require(bool(re.fullmatch(r"\d{5}",value)),"postal_code_ambiguous")
            row[key]=value
        elif key=="edition":
            require(bool(re.fullmatch(r"\d{1,4}",value)),"edition_ambiguous")
            row[key]=int(value)
        elif key=="artists":
            # Semicolon or explicitly separated plus, never split punctuation
            # within the artist's name; do not assume an alias is identical.
            names=[field_text(n.strip()) for n in re.split(r";| \+ ",value)]
            require(0<len(names)<=MAX_NAMES and
                    len({content.folded(n) for n in names})==len(names),
                    "artist_list_ambiguous")
            row[key]=names
        elif key in {"ticketUrl","officialUrl"}:
            row[key+"Present"]=link_present(value)
        elif key=="reservation":
            mode=RESERVATION.get(content.folded(value))
            require(mode is not None,"reservation_ambiguous")
            row["reservationMode"]=mode
        else:
            row[key]=field_text(value)
    if "endDate" in row:
        start=dt.date.fromisoformat(row["date"])
        end=dt.date.fromisoformat(row["endDate"])
        require(start<=end and (end-start).days<=31,"date_order")
    return row


def analyze(text,app):
    """Recognize only complete, separately labelled blocks of announcements.

    Blank lines are block boundaries; no inherited tour fields or guessing.
    A restriction anywhere holds the entire input. No partial output when a
    block cannot be interpreted. For synthetic private simulation only.
    """
    base={"schema":SCHEMA,"classification":"quarantined","events":[],
          "quarantineReason":None,"privateTransientOnly":True,**FLAGS}
    try:
        require(app in KINDS and isinstance(text,str) and
                0<len(text)<=content.MAX_TEXT,"content_limit")
        require(not any(ord(c)<32 and c not in "\r\n\t" for c in text),
                "content_limit")
        folded=content.folded(text)
        require(not content.RESTRICTED.search(folded),"restricted_notice")
        require(not content.CHILD_PRIVATE.search(folded),"child_privacy_risk")
        require(not (content.CANCEL.search(folded) or content.POSTPONE.search(folded)),
                "event_change_unverified")
        require(not PERSONAL.search(text),"personal_contact_risk")
        text=text.replace("\r\n","\n")
        require("\r" not in text,"ambiguous_block")
        blocks=[block.splitlines() for block in re.split(r"\n[ \t]*\n+",text.strip())]
        require(0<len(blocks)<=MAX_BLOCKS,"block_limit")
        rows=[parse_block(lines,app) for lines in blocks]
        # An exact duplicate within one message is not a second candidate.
        unique=[]
        for row in rows:
            if row not in unique:
                unique.append(row)
        return {**base,"classification":"structured_research","events":unique,
                "duplicateBlocks":len(rows)-len(unique)}
    except Held as exc:
        return {**base,"quarantineReason":str(exc)}
    except (ValueError,TypeError,OverflowError):
        return {**base,"quarantineReason":"ambiguous_block"}
