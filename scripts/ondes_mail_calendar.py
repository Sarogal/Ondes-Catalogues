"""Bounded iCalendar subset for untrusted professional mail (offline prototype).

No recurrence expansion, network, arbitrary timezone definitions or calendar
mutation. Only explicit event dates and pseudonymous identity hints leave
the parser. All events remain review-only, even CLASS:PUBLIC / CONFIRMED.
"""
import datetime as dt
import hashlib
import hmac
import json
import re
from zoneinfo import ZoneInfo

from scripts import ondes_mail_content as content

MAX_BYTES=128_000
MAX_LINES=2000
MAX_LINE=4096
MAX_EVENTS=40
MAX_SEQUENCE=2**31-1
PARIS=ZoneInfo("Europe/Paris")
UTC=dt.timezone.utc
HEADER_FIELDS={"VERSION","PRODID","CALSCALE","METHOD"}
EVENT_FIELDS={"UID","DTSTAMP","DTSTART","DTEND","SUMMARY","DESCRIPTION",
              "LOCATION","CLASS","STATUS","SEQUENCE","CREATED","LAST-MODIFIED",
              "TRANSP","CATEGORIES","URL"}
TEXT_FIELDS={"SUMMARY","DESCRIPTION","LOCATION","CATEGORIES"}
RECURRING={"RRULE","RDATE","EXDATE","EXRULE","RECURRENCE-ID"}
PRIVATE={"ATTENDEE","CONTACT","ORGANIZER","RELATED-TO"}
ACTIVE={"ATTACH","CONFERENCE","REQUEST-STATUS"}
RECOGNIZED_METHODS={"PUBLISH"}


class Held(ValueError):
    """Fixed internal diagnostic."""


def require(ok,reason="calendar_malformed"):
    if not ok:
        raise Held(reason)


def unfold(raw):
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_BYTES,"calendar_size")
    try:
        text=raw.decode("utf-8-sig",errors="strict")
    except UnicodeError:
        raise Held("calendar_encoding") from None
    require(not any(ord(c)<32 and c not in "\r\n\t" for c in text),"calendar_encoding")
    text=text.replace("\r\n","\n")
    require("\r" not in text)
    lines=text.split("\n")
    require(len(lines)<=MAX_LINES+1,"calendar_limit")
    if lines[-1]=="":
        lines.pop()
    result=[]
    for line in lines:
        if line.startswith((" ","\t")):
            require(bool(result))
            result[-1]+=line[1:]
        else:
            require(bool(line))
            result.append(line)
        require(len(result[-1])<=MAX_LINE,"calendar_limit")
    return result


def property_line(line):
    head,sep,value=line.partition(":")
    require(bool(sep) and bool(value))
    chunks=head.split(";")
    name=chunks[0].upper()
    require(bool(re.fullmatch(r"[A-Z0-9-]+",name)))
    params={}
    for chunk in chunks[1:]:
        k,eq,v=chunk.partition("=")
        k=k.upper()
        require(bool(eq) and k in {"VALUE","TZID"} and k not in params
                and bool(re.fullmatch(r"[A-Za-z0-9/_-]+",v)),"calendar_parameters")
        params[k]=v
    return name,params,value


def unescape(text):
    # Reject ambiguous escapes rather than dropping literal information.
    require(not re.search(r"\\(?![nN,;\\])",text),"calendar_malformed")
    return re.sub(r"\\([nN,;\\])",lambda m:"\n" if m[1] in "nN" else m[1],text)


def guard_text(text):
    folded=content.folded(text)
    require(not content.RESTRICTED.search(folded),"restricted_notice")
    require(not content.CHILD_PRIVATE.search(folded),"child_privacy_risk")
    require(not (content.CANCEL.search(folded) or content.POSTPONE.search(folded)),
            "event_change_unverified")


def temporal(params,value):
    """Convert explicit timestamps to UTC and France-local date/time.

    Reject floating or ambiguous/nonexistent local timestamps rather than
    silently guessing a timezone or daylight-saving transition.
    """
    if params=={"VALUE":"DATE"}:
        require(bool(re.fullmatch(r"\d{8}",value)))
        date=dt.datetime.strptime(value,"%Y%m%d").date()
        return "date",date
    params=dict(params)
    require(params.pop("VALUE","DATE-TIME")=="DATE-TIME","calendar_timezone")
    if not params and re.fullmatch(r"\d{8}T\d{6}Z",value):
        return "datetime",dt.datetime.strptime(value,"%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    require(params=={"TZID":"Europe/Paris"} and
            bool(re.fullmatch(r"\d{8}T\d{6}",value)),"calendar_timezone")
    local=dt.datetime.strptime(value,"%Y%m%dT%H%M%S")
    first=local.replace(tzinfo=PARIS,fold=0)
    second=local.replace(tzinfo=PARIS,fold=1)
    require(first.utcoffset()==second.utcoffset(),"calendar_timezone")
    require(first.astimezone(UTC).astimezone(PARIS).replace(tzinfo=None)==local,
            "calendar_timezone")
    return "datetime",first.astimezone(UTC)


def identity(key,app,uid):
    return hmac.new(key,app.encode()+b"\0calendar-uid\0"+uid.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def event(fields,app,key):
    require({"UID","DTSTART","DTSTAMP","SUMMARY"}<=set(fields))
    uid=fields["UID"][1]
    require(0<len(uid)<=255 and not any(c.isspace() for c in uid))
    for name in TEXT_FIELDS & fields.keys():
        guard_text(unescape(fields[name][1]))
    require(fields.get("CLASS",({},"PUBLIC"))[1].upper()=="PUBLIC","restricted_notice")
    require(fields.get("STATUS",({},"CONFIRMED"))[1].upper()=="CONFIRMED",
            "event_change_unverified")
    seq=fields.get("SEQUENCE",({},"0"))[1]
    require(bool(re.fullmatch(r"\d{1,10}",seq)) and int(seq)<=MAX_SEQUENCE)
    start_kind,start=temporal(*fields["DTSTART"])
    end=None
    if "DTEND" in fields:
        end_kind,end=temporal(*fields["DTEND"])
        require(end_kind==start_kind and end>start,"calendar_date_order")
    for name in ("DTSTAMP","CREATED","LAST-MODIFIED"):
        if name in fields:
            params,value=fields[name]
            require(not params and bool(re.fullmatch(r"\d{8}T\d{6}Z",value)))
            temporal(params,value)
    if start_kind=="date":
        require(end is None or (end-start).days<=31,"calendar_duration")
        start_date=start.isoformat()
        end_date_exclusive=end.isoformat() if end is not None else None
        start_time=end_time=end_date=start_utc=end_utc=None
    else:
        require(end is None or end-start<=dt.timedelta(days=31),"calendar_duration")
        local=start.astimezone(PARIS)
        start_date=local.date().isoformat()
        start_time=local.time().isoformat(timespec="seconds")
        start_utc=start.isoformat()
        end_local=end.astimezone(PARIS) if end is not None else None
        end_time=end_local.time().isoformat(timespec="seconds") if end_local else None
        end_date=end_local.date().isoformat() if end_local else None
        end_utc=end.isoformat() if end is not None else None
        end_date_exclusive=None
    # Summary is required; descriptions and venue never create authority
    # or add free-form data to the result.
    text=content.folded(unescape(fields["SUMMARY"][1])+" "+
                        unescape(fields.get("DESCRIPTION",({},""))[1]))
    relevant=bool(re.search(content.KEYWORDS[app],text))
    # Retain no free fields, but detect conflicting claims about title,
    # location, description or other substantive properties at equal version.
    claim_fields={name:value for name,value in fields.items()
                  if name not in {"UID","SEQUENCE","DTSTAMP","CREATED","LAST-MODIFIED"}}
    payload=json.dumps(claim_fields,ensure_ascii=True,sort_keys=True,
                       separators=(",",":")).encode("ascii")
    claim=hmac.new(key,app.encode()+b"\0calendar-claim\0"+payload,
                   hashlib.sha256).hexdigest()
    return {"uidFingerprint":identity(key,app,uid),"claimFingerprint":claim,"sequence":int(seq),
            "startDate":start_date,"startTime":start_time,"startUtc":start_utc,
            "endDate":end_date,"endTime":end_time,"endUtc":end_utc,
            "endDateExclusive":end_date_exclusive,"allDay":start_kind=="date",
            "editorialHint":relevant,"publicationAllowed":False}


def analyze(raw,app,key):
    result={"classification":"attachment_review","events":[],"eventCount":0,
            "relevantEventCount":0,"quarantineReason":None,"documentAnalyzed":False,
            "publicUseVerified":False,"senderAuthenticated":False,
            "publicationAllowed":False}
    try:
        require(app in content.KEYWORDS and isinstance(key,bytes) and len(key)>=32,
                "calendar_binding")
        lines=unfold(raw)
        require(len(lines)>=3 and lines[0].upper()=="BEGIN:VCALENDAR"
                and lines[-1].upper()=="END:VCALENDAR")
        header={}
        fields=None
        rows=[]
        seen=set()
        for line in lines[1:-1]:
            name,params,value=property_line(line)
            if name=="BEGIN":
                require(not params and value.upper()=="VEVENT" and fields is None,
                        "calendar_component")
                fields={}
                continue
            if name=="END":
                require(not params and value.upper()=="VEVENT" and fields is not None,
                        "calendar_component")
                row=event(fields,app,key)
                require(row["uidFingerprint"] not in seen,"calendar_duplicate_uid")
                seen.add(row["uidFingerprint"])
                rows.append(row)
                require(len(rows)<=MAX_EVENTS,"calendar_limit")
                fields=None
                continue
            if fields is None:
                require(not rows and not params and name in HEADER_FIELDS and name not in header,
                        "calendar_header")
                header[name]=value
                continue
            require(name not in RECURRING,"calendar_recurrence")
            require(name not in PRIVATE,"calendar_private_fields")
            require(name not in ACTIVE,"calendar_active_fields")
            require(name in EVENT_FIELDS and name not in fields,"calendar_field")
            require(not params or name in {"DTSTART","DTEND"},"calendar_parameters")
            # No URL access. Even a URL value can carry restricted wording.
            guard_text(value)
            fields[name]=(params,value)
        require(fields is None and bool(rows) and header.get("VERSION")=="2.0")
        require(header.get("CALSCALE","GREGORIAN").upper()=="GREGORIAN","calendar_header")
        require(header.get("METHOD","PUBLISH").upper() in RECOGNIZED_METHODS,
                "event_change_unverified")
        for value in header.values():
            guard_text(value)
        # Non-relevant entries are counted but their dates/identity are not retained.
        relevant=[row for row in rows if row["editorialHint"]]
        return {**result,"documentAnalyzed":True,"eventCount":len(rows),
                "relevantEventCount":len(relevant),"events":relevant}
    except Held as exc:
        return {**result,"classification":"quarantined","quarantineReason":str(exc)}
    except (ValueError,TypeError,OverflowError,UnicodeError):
        return {**result,"classification":"quarantined","quarantineReason":"calendar_malformed"}
