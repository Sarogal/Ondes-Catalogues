"""Mapado individual ticket page discovery, never approval or venue proof.

Only registered first-party ticket origins participate. Explicit local
calendar date, named bill and venue/postcode must be in the event header.
Biographical genre words are research hints, not publisher evidence.
"""
from datetime import date
import re
from urllib.parse import urlsplit
from official_html_evidence import VisibleBlocks
from triage import words

PROFILE = "mapado_visible_ticket_review"
PATH = re.compile(r"/(?:fr/|en/)?event/([1-9]\d{0,11})-[a-z0-9][a-z0-9-]*")
MONTHS_FR = (
    "janv(?:ier)?", "fevr(?:ier)?", "mars", "avr(?:il)?", "mai", "juin",
    "juil(?:let)?", "aout", "sept(?:embre)?", "oct(?:obre)?", "nov(?:embre)?", "dec(?:embre)?")
MONTHS_EN = (
    "jan(?:uary)?", "feb(?:ruary)?", "mar(?:ch)?", "apr(?:il)?", "may", "jun(?:e)?",
    "jul(?:y)?", "aug(?:ust)?", "sep(?:t(?:ember)?)?", "oct(?:ober)?", "nov(?:ember)?", "dec(?:ember)?")
DAYS_FR = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
DAYS_EN = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NONCONCERT = re.compile(r"\b(?:festival|fest|atelier|masterclass|conference|formation|reunion|gouter concert|carte d adhesion)\b")
CANCEL = re.compile(r"\b(?:annule|annulee|reporte|reportee|cancelled|canceled|postponed)\b")
GENRE = re.compile(r"\b(?:rock|metal|punk|stoner|grindcore|deathcore|metalcore)\b")
START = re.compile(r"\bdebut du concert a (\d{1,2})\s*h(?:\s*(\d{2})(?!\d))?\b")


class Page(VisibleBlocks):
    def handle_starttag(self, tag, attrs):
        from official_html_evidence import VOID
        a = dict(attrs)
        if not self.ignored and tag not in VOID and (
                "hidden" in a or a.get("aria-hidden") == "true"
                or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                             a.get("style") or "", re.I)):
            self.ignored = 1
            return
        super().handle_starttag(tag, attrs)


def _event_id(url, source):
    try:
        p, root = urlsplit(url), urlsplit(source["url"])
        if (source.get("detailProfile") != PROFILE or
                p.scheme != "https" or root.scheme != "https" or
                p.hostname != root.hostname or not p.hostname or
                p.port or p.username or p.password or p.query or p.fragment):
            return None
        match = PATH.fullmatch(p.path)
        return match[1] if match else None
    except (ValueError, KeyError, TypeError):
        return None


def _header_date(value):
    # Accept both the split-span and contiguous rendering of a locale header.
    raw = words(value)
    for french, days, months in ((True,DAYS_FR,MONTHS_FR),(False,DAYS_EN,MONTHS_EN)):
        day_patterns = "|".join(days)
        month_patterns = "|".join(months)
        pattern = (r"(" + day_patterns + r")\s*(\d{1,2})\s*(" + month_patterns +
                   r")\s*(20\d{2})\s*(?:a\s*)?(\d{1,2})\s+(\d{2})" if french else
                   r"(" + day_patterns + r")\s*(" + month_patterns + r")\s*(\d{1,2})\s*(20\d{2})\s*(?:at\s*)?(\d{1,2})\s+(\d{2})\s*(am|pm)")
        m = re.fullmatch(pattern,raw)
        if not m:
            continue
        weekday = m[1]
        day,month = (m[2],m[3]) if french else (m[3],m[2])
        try:
            month_no = next(i+1 for i,pat in enumerate(months) if re.fullmatch(pat,month))
            when = date(int(m[4]),month_no,int(day))
            h,minute = int(m[5]),int(m[6])
            if not french:
                if not 1 <= h <= 12:
                    return None
                h = h%12 + (12 if m[7]=="pm" else 0)
            if when.weekday()!=days.index(weekday) or not 0<=h<24 or not 0<=minute<60:
                return None
            return when, f"{h:02d}:{minute:02d}"
        except (ValueError,StopIteration):
            return None
    return None


def candidate(html, url, source, today):
    ident = _event_id(url,source)
    if not ident or not isinstance(html,str) or not 0<len(html)<=1_000_000:
        return None
    parser = Page(leaf_divs=True,complete_blocks=True)
    try:
        parser.feed(html)
        parser.close()
    except (ValueError,TypeError,RecursionError):
        return None
    # Leaf blocks and outer headings avoid counting nested strong/span
    # copies of the same headline or splitting a date across markup.
    blocks = [(t,v) for t,v in parser.blocks if t not in ("span","strong","time")]
    heads = [(i,v) for i,(t,v) in enumerate(blocks) if t=="h1"]
    if len(heads)!=1:
        return None
    i,title = heads[0]
    if not 2<=len(title)<=250 or NONCONCERT.search(words(title)) or CANCEL.search(words(title)):
        return None
    pre = blocks[max(0,i-5):i]
    dates = {d for a in range(len(pre)) for b in range(a+1,len(pre)+1)
             if (d:=_header_date(" ".join(v for _,v in pre[a:b])))}
    if len(dates)!=1:
        return None
    when,clock = next(iter(dates))
    if when<today:
        return None
    # The source supplies a research identity, not proof of the city.
    # Require the printed same venue and a postcode matching the department.
    following = blocks[i+1:i+8]
    room_pattern = re.compile(re.escape(words(source["name"]))+
                              r"(?: [a-z0-9 ]{1,70})? (\d{5})")
    rooms = {m[1] for _,v in following if (m:=room_pattern.fullmatch(words(v)))}
    if len(rooms)!=1:
        return None
    postal = next(iter(rooms))
    if not postal.startswith(str(source.get("department",""))) or not source.get("department"):
        return None
    detail = []
    for _,v in blocks[i+1:i+180]:
        k = words(v)
        if re.match(r"^(?:numero de licence|licence number|nos offres|our offers|select your ticket prices|on vous conseille aussi|you may also like|carte d adhesion|tarif adherent$)",k):
            break
        detail.append(v)
    content = words(" ".join(detail))
    if CANCEL.search(content) or re.search(r"\b(?:atelier|masterclass|gouter concert)\b",words(title)):
        return None
    if not re.search(r"\bdebut du concert\b",content):
        return None
    # Only explicit named acts in the title or the support billing line.
    names = [x.strip() for x in re.split(r"\s+\+\s+",title)]
    if not all(2<=len(n)<=120 and re.search(r"[^\W\d_]",n) for n in names):
        return None
    support = []
    unnamed = False
    for v in detail[:12]:
        m = re.fullmatch(r"\s*\+\s*(?:1(?:ère|ere|re)|première)\s+partie(?:\s*:\s*(.+?))?\s*",v,re.I)
        if m:
            if m[1]:
                support.append(m[1].strip())
            else:
                unnamed = True
    if len({words(x) for x in support})>1:
        return None
    if support and words(support[0]) not in {words(n) for n in names}:
        names.append(support[0])
    if len({words(n) for n in names})!=len(names) or len(names)>10:
        return None
    # Restrict genre hints to event description, before the first tariff.
    # A generic membership option or suggested event cannot tag this show.
    prose = []
    for v in detail:
        if words(v).startswith(("tarif ","placement ","debut du concert")):
            break
        prose.append(v)
    genres = list(dict.fromkeys(m[0].title() for m in GENRE.finditer(words(" ".join(prose)))))
    if not genres:
        return None
    starts = set()
    for hit in (m for block in detail for m in START.finditer(words(block))):
        h,m = int(hit[1]),int(hit[2] or 0)
        if 0<=h<24 and 0<=m<60:
            starts.add(f"{h:02d}:{m:02d}")
    local = clock if starts=={clock} else None
    row = {
        "candidateId":"mapado:"+urlsplit(url).hostname+":"+ident+":"+when.isoformat(),
        "source":"mapado_official_detail_review","sourcePage":source["url"],
        "sourceUrl":url,"name":title,"leadArtist":" + ".join(names),
        "date":when.isoformat(),"venue":source["name"],"city":source["city"],
        "department":source["department"],"sitePostalCodeFromOfficialEvent":postal,
        "classification":genres,"genreToConfirm":True,
        "structuredGenreProvenance":"visible_event_description_review_only",
        "announcedClock":clock,"localTime":local,"officialDetailFound":True,
        "dateEvidence":"visible_single_event_full_date",
        "sourceConfidence":"Fiche de billetterie officielle ; artistes, date, genre et lieu à requalifier indépendamment",
        "publicationAllowed":False,"reviewRequired":True,
    }
    if unnamed and not support:
        row["unannouncedSupportLabel"]="1ère partie non annoncée"
    return row
