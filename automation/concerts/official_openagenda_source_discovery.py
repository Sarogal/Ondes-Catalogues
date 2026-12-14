"""Optional public OpenAgenda v2 source discovery for known agenda slugs.

Reuses the shared read-only OpenAgenda transport from P'tites Ondes. No
credential in URL, no private or unapproved publisher data, no authority to
publish. The existing UID-scoped Concerts verifier independently rechecks
every lead through the normal approval route. ODS national scans continue.
"""
from datetime import date, datetime, timedelta
from pathlib import Path
import json
import re
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[2]
SOURCES = Path(__file__).with_name("sources.json")
MAX_PAGES = 2
PAGE_SIZE = 20
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,100}")
EVENT_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{2,160}")


def configured_agendas(path=SOURCES):
    try:
        if path.stat().st_size > 500_000:
            return []
        rows = json.loads(path.read_text(encoding="utf-8"))["venues"]
        if not isinstance(rows,list):
            return []
        slugs = [r["openAgendaSlug"] for r in rows if isinstance(r,dict)
                 and isinstance(r.get("openAgendaSlug"),str)
                 and SLUG.fullmatch(r["openAgendaSlug"])
                 and r.get("kind") == "official_venue_agenda_candidate"
                 and r.get("publish_automatically") is False]
        return sorted(set(slugs))
    except (OSError,ValueError,TypeError,KeyError):
        return []


def _text(record,key):
    v=record.get(key)
    if isinstance(v,dict):
        v=v.get("fr")
    return v if isinstance(v,str) else ""


def index_row(record, agenda_uid, agenda_slug, today):
    """Project public V2 hints into the EXISTING ODS lead contract.

    The agenda UID is read by slug from the public API; not guessed from an
    event or a link. A second UID-scoped verification decides the origin.
    """
    if (not isinstance(record,dict) or type(agenda_uid) is not int
            or not 0<agenda_uid<10**12
            or not isinstance(agenda_slug,str) or not SLUG.fullmatch(agenda_slug)
            or type(record.get("uid")) is not int
            or not 0<record["uid"]<10**12
            or type(record.get("state")) is not int or record["state"]!=2
            or record.get("removed") is True):
        return None
    status=record.get("status")
    if isinstance(status,dict):
        status=status.get("id")
    if type(status) is not int or status not in (1,2):
        return None
    slug=record.get("slug")
    if not isinstance(slug,str) or not EVENT_SLUG.fullmatch(slug):
        return None
    origin=record.get("originAgenda") or record.get("origin")
    if isinstance(origin,dict):
        if (origin.get("uid") not in (None,agenda_uid)
                or origin.get("slug") not in (None,agenda_slug)):
            return None
    place=record.get("location")
    if not isinstance(place,dict):
        return None
    country=place.get("countryCode")
    city=place.get("adminLevel4") or place.get("city")
    venue=place.get("name")
    # A full timezone-qualified date is necessary, never the listing date.
    zone=record.get("timezone") or place.get("timezone")
    if zone is None and country=="FR":
        zone="Europe/Paris"
    try:
        tz=ZoneInfo(zone)
    except (TypeError,ValueError,ZoneInfoNotFoundError):
        return None
    timings=record.get("timings")
    if not isinstance(timings,list) or not 1<=len(timings)<=800:
        return None
    days=set()
    for t in timings:
        try:
            begin=datetime.fromisoformat(t["begin"])
            end=datetime.fromisoformat(t["end"])
            if begin.tzinfo is None or end.tzinfo is None or end<=begin:
                return None
            days.add(begin.astimezone(tz).date())
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            return None
    # A concert candidate must name one day. Repeated distinct dates
    # require the existing multiseance identity/review lane, not inference.
    if len(days)!=1:
        return None
    day=next(iter(days))
    if not today<=day<=today+timedelta(days=366):
        return None
    return {"uid":record["uid"],"originagenda_uid":agenda_uid,
            "canonicalurl":f"https://openagenda.com/{agenda_slug}/events/{slug}",
            "title_fr":_text(record,"title"),"description_fr":_text(record,"description"),
            "firstdate_begin":day.isoformat(),"lastdate_begin":day.isoformat(),
            "location_name":venue,"location_city":city,
            "location_countrycode":country,"location_postalcode":place.get("postalCode")}


def discover(today,slot,key,*,slugs=None,lookup=None,reader=None):
    """At most one configured agenda and two bounded pages per cycle."""
    report={"status":"not_configured","agendasRead":0,"pagesRead":0,
            "heldRows":0,"truncated":False,"rows":[]}
    if not key:
        return report
    # Import the shared read-only transport only for the optional direct
    # route. The existing anonymous national index remains independent.
    scripts=str(ROOT/"scripts")
    if scripts not in sys.path:
        sys.path.insert(0,scripts)
    from ptitesondes_openagenda_v2_direct_evidence import _valid_public_read_key
    from ptitesondes_openagenda_slug_discovery import lookup_agenda_by_slug
    from ptitesondes_openagenda_national_event_research import read_events_page
    if not _valid_public_read_key(key):
        return {**report,"status":"public_read_key_unavailable"}
    slugs=configured_agendas() if slugs is None else slugs
    if not slugs:
        return report
    if (type(today) is not date or type(slot) is not int or not 0<=slot<=2
            or not isinstance(slugs,list) or len(slugs)>200
            or any(not isinstance(s,str) or not SLUG.fullmatch(s) for s in slugs)):
        return {**report,"status":"invalid_agenda_configuration"}
    lookup=lookup or lookup_agenda_by_slug
    reader=reader or read_events_page
    slug=sorted(set(slugs))[(today.toordinal()*3+slot)%len(set(slugs))]
    try:
        identity=lookup(slug,key)
        uid=identity.get("uid")
        if (type(uid) is not int or not 0<uid<10**12 or identity.get("slug")!=slug):
            return {**report,"status":"agenda_identity_unavailable"}
        report["agendasRead"]=1
        after=None
        seen=set()
        for _ in range(MAX_PAGES):
            page=reader(uid,key,after,size=PAGE_SIZE)
            report["pagesRead"]+=1
            rows=page["events"]
            if not isinstance(rows,list) or len(rows)>PAGE_SIZE:
                raise ValueError("invalid bounded page")
            for event in rows:
                row=index_row(event,uid,slug,today)
                if row is None:
                    report["heldRows"]+=1
                elif row["uid"] not in seen:
                    seen.add(row["uid"])
                    report["rows"].append(row)
            nxt=page.get("after")
            if nxt is None:
                break
            if nxt==after:
                raise ValueError("repeated page cursor")
            after=nxt
        else:
            report["truncated"]=after is not None
        report["status"]="read"
    except (ValueError,OSError,TimeoutError,KeyError,TypeError,AttributeError):
        # Keep valid prior pages, never leak credential or network exception.
        report["status"]="partial" if report["pagesRead"] else "unavailable"
    return report
