"""Conservative mail content analysis, independent of transport and Publisher.

All text is untrusted. No network, external parser, active content or raw
payload output. A hint is not a verified event or public-use permission.
This first extraction stage deliberately leaves document decoding for later.
"""
import datetime as dt
from html.parser import HTMLParser
import re
import unicodedata

MAX_PARTS = 64
MAX_TEXT = 100_000
MAX_DATES = 20
MAX_TIMES = 20
MAX_HTML_DEPTH = 64
KEYWORDS = {
    "grossesondes": r"\b(concerts?|festivals?|metal|punk|hardcore|rock)\b",
    "ptitesondes": r"\b(enfants?|jeunesse|familles?|contes?|eveil|spectacles?|ateliers?|bebes?|mediatheques?|bibliotheques?)\b",
}
MONTHS = {name:i for i,name in enumerate(
    ("janvier","fevrier","mars","avril","mai","juin","juillet","aout",
     "septembre","octobre","novembre","decembre"),1)}
DATE_RE = re.compile(r"(?<!\d)(?:(\d{4})-(\d{2})-(\d{2})|(\d{1,2})/(\d{1,2})/(\d{4}))(?!\d)")
FRENCH_DATE = re.compile(r"\b(\d{1,2})(?:er)?\s+("+"|".join(MONTHS)+r")\s+(\d{4})\b")
TIME_RE = re.compile(r"(?<![\d:])([01]?\d|2[0-3])(?:h(?:([0-5]\d)(?!\d))?|:([0-5]\d))(?![\w:])")
RESTRICTED = re.compile(r"\b(embargo|confidentiel(?:le|les|s)?|ne pas (?:diffuser|publier|partager)|not for (?:publication|distribution)|sous reserve de publication|off the record|non publiable|usage interne|private preview)\b")
CHILD_PRIVATE = re.compile(r"\b(?:nom (?:et prenom )?(?:de l.enfant|des enfants)|prenom (?:de l.enfant|des enfants)|liste (?:des enfants|des inscrits)|date de naissance|fiche sanitaire|autorisation parentale|dossier medical|coordonnees (?:des parents|de l.enfant)|photo nominative)\b")
AUTOMATIC = re.compile(r"^\s*(?:reponse automatique|absence du bureau|out of office|automatic reply|accuse de reception|delivery status notification|undeliverable)\b")
CANCEL = re.compile(r"\b(annule(?:e|es|s)?|annulation|cancelled|canceled)\b")
POSTPONE = re.compile(r"\b(reporte(?:e|es|s)?|report du|postponed|rescheduled)\b")
TICKET = re.compile(r"\b(ouverture (?:de la )?billetterie|mise en vente|on sale)\b")
DANGEROUS_SUFFIX = re.compile(r"\.(?:exe|com|bat|cmd|ps1|sh|js|vbs|scr|msi|dll|jar|apk|html?|hta|lnk|docm|xlsm|pptm|zip|rar|7z|gz|tar|iso|svg)\s*$",re.I)
DOCUMENT_TYPES = {
    "application/pdf":"pdf", "image/jpeg":"image", "image/png":"image",
    "image/webp":"image", "text/calendar":"ics",
}
SUPPRESSED = {"script","style","head","template","noscript","iframe","object","embed","svg","math"}
BLOCKS = {"p","div","li","tr","td","br","h1","h2","h3","section","article","ul","ol"}
VOID = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}


def folded(value):
    return "".join(c for c in unicodedata.normalize("NFKD",value.casefold())
                   if not unicodedata.combining(c))


class VisibleText(HTMLParser):
    """No resource loading and no attribute extraction; suppress hidden subtrees."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.chunks=[]
        self.size=0

    def append(self,value):
        self.size+=len(value)
        if self.size>MAX_TEXT:
            raise ValueError("text_limit")
        self.chunks.append(value)

    def handle_starttag(self,tag,attrs):
        hidden = (tag in SUPPRESSED or any(k=="hidden" or
                  (k=="aria-hidden" and (v or "").casefold()=="true") or
                  (k=="style" and re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                            v or "",re.I)) for k,v in attrs))
        if tag in BLOCKS and not any(h for _,h in self.stack):
            self.append("\n")
        if tag not in VOID:
            self.stack.append((tag,hidden))
            if len(self.stack)>MAX_HTML_DEPTH:
                raise ValueError("html_depth")

    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                del self.stack[i:]
                break
        if tag in BLOCKS and not any(h for _,h in self.stack):
            self.append("\n")

    def handle_data(self,data):
        if not any(h for _,h in self.stack):
            self.append(data)


def html_text(value):
    if not isinstance(value,str) or len(value)>MAX_TEXT:
        raise ValueError("text_limit")
    parser=VisibleText()
    parser.feed(value)
    parser.close()
    return "".join(parser.chunks)


def date_hints(text):
    dates=set()
    for match in DATE_RE.finditer(text):
        y,m,d,dd,mm,yy=match.groups()
        try:
            dates.add(dt.date(int(y or yy),int(m or mm),int(d or dd)).isoformat())
        except ValueError:
            continue
        if len(dates)>MAX_DATES:
            raise ValueError("date_limit")
    for match in FRENCH_DATE.finditer(text):
        d,m,y=match.groups()
        try:
            dates.add(dt.date(int(y),MONTHS[m],int(d)).isoformat())
        except ValueError:
            continue
        if len(dates)>MAX_DATES:
            raise ValueError("date_limit")
    return sorted(dates)


def time_hints(text):
    times=set()
    for h,m1,m2 in TIME_RE.findall(text):
        times.add(f"{int(h):02d}:{m1 or m2 or '00'}")
        if len(times)>MAX_TIMES:
            raise ValueError("time_limit")
    return sorted(times)


def analyze(message, app):
    """Inspect all non-attached text alternatives for restrictions.

    Output fixed labels, ISO date/time hints only. Attachments are inventoried
    by type without decoding. No inferred pairing of dates/times/artists.
    No approval or claim of publicity, even if a message says it is public.
    """
    if app not in KEYWORDS:
        raise ValueError("invalid_app")
    result={"classification":"unclassified","dates":[],"times":[],
            "hasAttachments":False,"documentKinds":[],"notice":"none",
            "quarantineReason":None,"publicUseVerified":False}
    def held(reason):
        return {**result,"classification":"quarantined","dates":[],"times":[],
                "notice":"none","quarantineReason":reason}
    subject=str(message["Subject"] or "")
    if len(subject)>2000:
        return held("content_limit")
    # Inspect restricted language before automatic-reply suppression.
    security=[folded(subject)]
    visible=[folded(subject)]
    count=0
    size=0
    kinds=set()
    for part in message.walk():
        count+=1
        if count>MAX_PARTS:
            return held("mime_limit")
        ctype=part.get_content_type()
        name=part.get_filename()
        attached=(part.get_content_disposition()=="attachment" or name is not None
                  or ctype in DOCUMENT_TYPES)
        if ctype.startswith("message/"):
            return held("nested_message")
        if attached:
            result["hasAttachments"]=True
            if (name and DANGEROUS_SUFFIX.search(name)) or ctype not in DOCUMENT_TYPES:
                return held("unsupported_attachment")
            kinds.add(DOCUMENT_TYPES[ctype])
            continue
        if part.is_multipart():
            continue
        if ctype not in ("text/plain","text/html"):
            return held("unsupported_mime")
        try:
            text=part.get_content()
            if not isinstance(text,str):
                return held("malformed_text")
            size+=len(text)
            if size>MAX_TEXT or part.defects:
                return held("content_limit_or_malformed")
            # Restricted words even in hidden HTML are a reason to hold;
            # only visible text can provide discovery hints.
            security.append(folded(text))
            visible.append(folded(html_text(text) if ctype=="text/html" else text))
        except (ValueError,TypeError,LookupError,UnicodeError):
            return held("malformed_text")
    result["documentKinds"]=sorted(kinds)
    if message.defects:
        return held("malformed_mime")
    combined="\n".join(security+visible)
    if RESTRICTED.search(combined):
        return held("restricted_notice")
    if CHILD_PRIVATE.search(combined):
        return held("child_privacy_risk")
    if (str(message["Auto-Submitted"] or "").strip().casefold() not in ("","no")
            or AUTOMATIC.search(folded(subject))
            or str(message["X-Spam-Flag"] or "").strip().casefold()=="yes"):
        return {**result,"classification":"ignored"}
    # Replies and forwards can be genuine organizer messages, but the quoted
    # chain is not independent event evidence. Do not retain extracted hints.
    if re.match(r"^\s*(?:re|tr|fw|fwd)\s*:",folded(subject)):
        return held("conversation_thread")
    # Never join across different MIME alternatives to infer a specific event.
    # A date and editorial keyword must coexist in one textual part (or subject).
    try:
        dates=set()
        times=set()
        for text in visible:
            if re.search(KEYWORDS[app],text):
                dates.update(date_hints(text))
                times.update(time_hints(text))
        if len(dates)>MAX_DATES or len(times)>MAX_TIMES:
            return held("content_limit")
    except ValueError:
        return held("content_limit")
    # Notices can be false or refer to unrelated dates. Quarantine rather than
    # converting them into event modifications, even from a recognized sender.
    text="\n".join(visible)
    if CANCEL.search(text) or POSTPONE.search(text):
        return held("event_change_unverified")
    if result["hasAttachments"]:
        # Documents have not yet been inspected for restrictions. Do not
        # promote even a plausible accompanying text to a discovery hint.
        return {**result,"classification":"attachment_review"}
    if dates:
        return {**result,"classification":"discovery_hint","dates":sorted(dates),
                "times":sorted(times),"notice":"ticketing_hint" if TICKET.search(text) else "announcement_hint"}
    return result
