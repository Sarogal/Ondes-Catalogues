"""Private OCR concordance for a single festival confirmation poster.

Only exact high-confidence segments, never logo guesses or an event
reconstruction. The native reader is mandatory; no plain-text fallback.
Outputs counts/outcomes only, never raw OCR, dates, prices or identities.
"""
import re

from scripts import ondes_mail_festival_confirmation as confirmation
from scripts import ondes_mail_documents as documents
from scripts import ondes_mail_ocr_geometry as geometry
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_content as content

SCHEMA="ondes.mail.festival-poster-confirmation.research.v1"
DATE=re.compile(r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}|[0-9]{1,2}(?:er)? [a-z]+ [0-9]{4})")
CITY=re.compile(r"([a-z][a-z '’-]{1,99}) \(([0-9]{5})\)")
PRICE=re.compile(r"(paf|prev|prevente|sur place) *([0-9]{1,4}) *€")
LIVE=re.compile(r"live ([0-9]{1,2}h(?:[0-5][0-9])?)")
DOORS=re.compile(r"ouverture ([0-9]{1,2}h(?:[0-5][0-9])?)")


def facts(value):
    words=geometry.validated(value)
    segments=geometry.lines(words)
    lines=[" ".join(w["text"] for w in seg) for seg in segments]
    # Scan low-confidence text too. No field is emitted from this joined
    # representation; it is exclusively a conservative safety guard.
    confirmation.guarded(" ".join(w["text"] for w in words)+"\n"+" ".join(lines))
    dates=set()
    cities=set()
    prices={}
    hours={}
    for seg,line in zip(segments,lines):
        if any(w["confidence"]<geometry.PAIR_CONFIDENCE for w in seg):
            continue
        line=confirmation.normalized(line)
        if DATE.fullmatch(line):
            dates.add(blocks.day(line))
        city=CITY.fullmatch(line)
        if city:
            cities.add((confirmation.city_key(city[1]),city[2]))
        # Multiple explicitly labelled prices in the same segment are
        # allowed, but do not assign a generic PAF to an on-site price.
        matches=list(PRICE.finditer(line))
        if matches and not PRICE.sub("",line).strip():
            for match in matches:
                label={"prev":"advance","prevente":"advance",
                       "sur place":"onsite","paf":"admission"}[match[1]]
                prices.setdefault(label,set()).add(int(match[2])*100)
        for label,pat in (("live",LIVE),("doors",DOORS)):
            m=pat.fullmatch(line)
            if m:
                hours.setdefault(label,set()).add(blocks.hour(m[1]))
    return dates,cities,prices,hours


def outcome(values,expected):
    if not values:
        return "unread"
    if len(values)!=1:
        return "ambiguous"
    return "matching" if next(iter(values))==expected else "conflict"


def preview(raw,app,festivals,*,artist_snapshots=None,today=None):
    base={"schema":SCHEMA,"status":"held","reason":"confirmation_held",
          "identityOutcome":None,"imageAnalyzed":False,"dateOutcome":"unread",
          "cityOutcome":"unread","postalCodeOutcome":"unread",
          "priceLabelsRead":0,"timeLabelsRead":0,"priceAmbiguities":0,
          "timeAmbiguities":0,"lineupInferred":False,"venueInferred":False,
          "logoRecognitionVerified":False,"artistReview":None,"practicalReview":None,**confirmation.FLAGS}
    try:
        claim,image=confirmation._parse(raw,app)
        identity,entry=confirmation.match_entry(claim,festivals)
        base={**base,"identityOutcome":identity}
        if image is None:
            return {**base,"reason":"image_missing"}
        try:
            # No reader parameter and no alternate native process.
            value=documents.isolated_text(*image)
            dates,cities,prices,hours=facts(value)
        except Exception:
            return {**base,"reason":"poster_worker_held"}
        date_status=outcome(dates,claim["date"])
        city_status=outcome({c for c,_ in cities},confirmation.city_key(claim["city"]))
        # No catalogue postal code is presumed from a city name. Only an
        # exact explicit field on the uniquely matched entry can compare.
        postal="unread" if not cities else "review"
        if len(cities)>1:
            postal="ambiguous"
        price_ambiguities=sum(len(v)>1 for v in prices.values())
        time_ambiguities=sum(len(v)>1 for v in hours.values())
        conflicts=(date_status in {"ambiguous","conflict"} or
                   city_status in {"ambiguous","conflict"} or len(cities)>1 or
                   price_ambiguities or time_ambiguities)
        practical_review=None
        if entry is not None and (date_status,city_status)==("matching","matching"):
            from scripts import ondes_mail_poster_practical_review as practical
            practical_review=practical.review(entry,cities,prices,hours)
            conflicts=conflicts or practical_review["conflictCount"]>0
        artist_review=None
        if artist_snapshots is not None and not conflicts and entry is not None and (
                date_status,city_status)==("matching","matching"):
            from scripts import ondes_mail_poster_artist_review as artist
            artist_review=artist.review(value,entry,festivals,artist_snapshots,today)
        return {**base,"status":"held" if conflicts else "simulated",
                "reason":"poster_conflict" if conflicts else None,
                "imageAnalyzed":True,"dateOutcome":date_status,
                "cityOutcome":city_status,"postalCodeOutcome":postal,
                "priceLabelsRead":sum(len(v)==1 for v in prices.values()),
                "timeLabelsRead":sum(len(v)==1 for v in hours.values()),
                "priceAmbiguities":price_ambiguities,"timeAmbiguities":time_ambiguities,"artistReview":artist_review,
                "practicalReview":practical_review}
    except Exception:
        return base
