"""Narrow, read-only festival edition confirmation rehearsal.

Recognize explicit first-person confirmation in one plain-text paragraph
with an explicit reference to the existing site listing. An optional
single raster is inventoried, not parsed. Partial evidence never becomes
an event or an authenticated organizer claim. No network or persistence.
"""
import datetime as dt
import email.policy
from email.parser import BytesParser
import re

from scripts import ondes_mail_content as content
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_documents as documents

SCHEMA="ondes.mail.festival-confirmation.research.v1"
APP="grossesondes"
MAX_CATALOGUE=100_000
IMAGE_TYPES={"image/jpeg","image/png","image/webp"}
TITLE=re.compile(r"Confirmation[ \t]+(?P<title>[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9 '’\-–—]{1,149})",re.I)
CONFIRM=re.compile(
    r"(?:^|(?<=[.!?]) )Je vous confirme que notre "
    r"(?P<edition>[1-9][0-9]?)[ ]*(?:ème|eme|e|ère|ere|re) édition aura lieu le "
    r"(?:(?P<weekday>lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) )?"
    r"(?P<date>[0-9]{1,2}(?:er)? [A-Za-zÀ-ÿ]+ [0-9]{4}) "
    r"(?:à|a) (?P<city>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9 '’\-]{1,99})[.!]",
    re.I)
WEEKDAYS=("lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche")
EDITION_SUFFIX=re.compile(r"(.+?)\s+[—–-]\s+(?:acte|édition)\s+([IVXLCDM]+|[1-9][0-9]?)$",re.I)
FLAGS={"simulationOnly":True,"senderAuthenticated":False,"receiptVerified":False,
       "publicUseVerified":False,"publicationAllowed":False,"mutationAllowed":False,
       "duplicateDecisionAllowed":False,"independentEventVerificationRequired":True,
       "catalogueWrites":0,"productionWrites":0,"publisherCalls":0}


def require(ok):
    if not ok:
        raise ValueError("confirmation_held")


def guarded(value):
    require(type(value) is str and not any(
        p.search(content.folded(value)) for p in (content.RESTRICTED,
            content.CHILD_PRIVATE,content.CANCEL,content.POSTPONE))
        and not blocks.PERSONAL.search(value))


def _parse(raw,app):
    """Transient partial fields only, never a full structured event."""
    require(app==APP and type(raw) is bytes and 0<len(raw)<=pipeline.MAX_BYTES)
    message=BytesParser(policy=email.policy.default).parsebytes(raw)
    leaves=pipeline.parts(message)
    for field in ("Subject","From","Auto-Submitted","X-Spam-Flag"):
        values=message.get_all(field,[])
        require(len(values)<=1 and not any(getattr(h,"defects",()) for h in values))
    subject=str(message["Subject"] or "")
    match=TITLE.fullmatch(subject.strip())
    require(match is not None and
            str(message["Auto-Submitted"] or "").strip().casefold() in {"","no"}
            and str(message["X-Spam-Flag"] or "").strip().casefold()!="yes")
    title=blocks.field_text(match["title"].strip())
    require(len(leaves) in (1,2) and leaves[0].get_content_type()=="text/plain"
            and not pipeline.attached(leaves[0]))
    require(len(leaves)==1 and not message.is_multipart() or
            len(leaves)==2 and message.get_content_type() in
            {"multipart/mixed","multipart/related"} and len(message.get_payload())==2)
    body=leaves[0].get_content()
    require(type(body) is str and 0<len(body)<=content.MAX_TEXT
            and not leaves[0].defects and not re.search(
                r"(?im)^\s*(?:>|-{2,}.*(?:transféré|forwarded)|(?:de|from|objet|subject)\s*:)",body))
    # Keep the security decision over all visible text, even when the
    # confirmation paragraph itself is valid.
    guarded(subject+"\n"+body)
    require(content.analyze(message,app)["classification"] in
            {"discovery_hint","attachment_review","unclassified"})
    image_count=0
    image=None
    if len(leaves)==2:
        part=leaves[1]
        mime=part.get_content_type()
        name=part.get_filename()
        require(mime in IMAGE_TYPES and type(name) is str and
                bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,127}",name)))
        guarded(subject+"\n"+body+"\n"+name)
        data=pipeline.decode_attachment(part)
        require(documents.signature_matches(mime,data))
        image=(mime,data)
        image_count=1
    paragraphs=re.split(r"\n[ \t]*\n+",body.replace("\r\n","\n").strip())
    candidates=[]
    for paragraph in paragraphs:
        normalized=" ".join(paragraph.split())
        folded=content.folded(normalized)
        for claim in CONFIRM.finditer(normalized):
            require(len(normalized)<=1500 and "notre festival" in folded
                    and "sur votre site" in folded)
            date=blocks.day(claim["date"])
            require(not claim["weekday"] or
                    WEEKDAYS[dt.date.fromisoformat(date).weekday()]==claim["weekday"].casefold())
            city=blocks.field_text(claim["city"].strip())
            candidates.append({"title":title,"edition":int(claim["edition"]),
                               "date":date,"city":city,"imageCount":image_count})
    require(len(candidates)==1 and
            content.date_hints(content.folded(body))==[candidates[0]["date"]])
    return candidates[0],image


def parse(raw,app):
    claim,_=_parse(raw,app)
    return claim


def normalized(value):
    if type(value) is not str:
        return ""
    return " ".join(content.folded(value).split())


def city_key(value):
    # Narrow spelling normalization, not geographic proof.
    return re.sub(r"^st[ -]","saint ",normalized(value).replace("-"," "))


def roman(n):
    if not 1<=n<=99:
        return ""
    out=""
    for value,label in ((90,"XC"),(50,"L"),(40,"XL"),(10,"X"),(9,"IX"),
                        (5,"V"),(4,"IV"),(1,"I")):
        while n>=value:
            n-=value
            out+=label
    return out


def match_entry(claim,festivals):
    require(type(festivals) is dict and type(festivals.get("festivals")) is list
            and len(festivals["festivals"])<=MAX_CATALOGUE)
    matches=[]
    year=claim["date"][:4]
    for row in festivals["festivals"]:
        require(type(row) is dict)
        name=row.get("name")
        date=row.get("startDate")
        if type(name) is not str or type(date) is not str or date[:4]!=year:
            continue
        if not city_key(claim["city"]) or city_key(claim["city"])!=city_key(row.get("city")):
            continue
        suffix=EDITION_SUFFIX.fullmatch(name)
        if normalized(name)==normalized(claim["title"]):
            matches.append((row,None))
        elif suffix and normalized(suffix[1])==normalized(claim["title"]):
            matches.append((row,suffix[2].upper()))
    if len(matches)!=1:
        return ("identity_ambiguous" if matches else "identity_unresolved"),None
    row,suffix=matches[0]
    if suffix is not None and suffix not in {str(claim["edition"]),roman(claim["edition"])}:
        return "edition_conflict",None
    if row["startDate"]!=claim["date"]:
        return "date_conflict",None
    return ("matching_date_and_edition_hint" if suffix is not None else "matching_date_hint"),row


def compare(claim,festivals):
    return match_entry(claim,festivals)[0]


def preview(raw,app,festivals):
    base={"schema":SCHEMA,"status":"held","reason":"confirmation_held",
          "confirmationHints":0,"imageCount":0,"imageAnalyzed":False,
          "identityOutcome":None,"venueInferred":False,"lineupInferred":False,
          **FLAGS}
    try:
        claim=parse(raw,app)
        outcome=compare(claim,festivals)
        return {**base,"status":"simulated","reason":None,"confirmationHints":1,
                "imageCount":claim["imageCount"],"identityOutcome":outcome}
    except Exception:
        return base
