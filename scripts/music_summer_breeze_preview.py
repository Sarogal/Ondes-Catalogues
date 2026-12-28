"""Bounded offline reader of the official 2027 daily Summer Breeze line-up.

Dates and profile URLs are announced navigation hints, not proof of identity,
performance, genre, rights or event eligibility. No network or image access.
"""
from datetime import date
import hashlib
from html.parser import HTMLParser
import re

from scripts import concert_artist_scope_contract as scope

SOURCE = "https://www.summer-breeze.de/en/"
EDITION = 2027
SCHEMA = "grossesondes.music.summer-breeze-preview.v1"
DAYS = {f"2027-08-{n}": weekday for n,weekday in
        zip(range(18,22), ("Wednesday","Thursday","Friday","Saturday"))}
PROFILE = re.compile(r"https://www\.summer-breeze\.de/en/bands/[a-z0-9][a-z0-9-]{0,160}-[0-9]{1,12}/")
MAX_ROWS = 500
MAX_BYTES = 2_000_000
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
CARD_CLASSES = {"lineup-day__headliner", "lineup-day__band"}


def require(condition):
    if not condition:
        raise ValueError("Invalid Summer Breeze 2027 announcement")


def row(label, profile, day):
    require(isinstance(label,str) and isinstance(profile,str)
            and PROFILE.fullmatch(profile) and day in DAYS)
    label = " ".join(label.split())
    require(scope.exact(label) and scope.folded(label))
    return {"label":label,"nameKey":scope.exact(label),"profileUrl":profile,
            "announcedDay":day,"requiresIdentityReview":True}


class _Lineup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.roots = 0
        self.days = {}
        self.day = None
        self.day_depth = None
        self.date_label = None
        self.date_depth = None
        self.card = None
        self.card_depth = None
        self.anchor_depth = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        cls = set((values.get("class") or "").split())
        if not self.stack:
            if "lineup-by-day" not in cls:
                return
            require(tag in ("div","section","main") and len(values)==len(attrs))
            self.roots += 1
            require(self.roots == 1)
        require(len(values)==len(attrs))
        if tag in VOID:
            if self.anchor_depth is not None and tag == "br":
                self.card["text"].append(" ")
            return
        self.stack.append(tag)
        depth = len(self.stack)
        if "lineup-day" in cls:
            require(tag == "section" and self.day_depth is None)
            self.day_depth = depth
            self.day = None
        elif tag == "time" and self.day_depth is not None:
            require(self.day is None and self.card_depth is None and self.date_depth is None)
            day = values.get("datetime")
            require(day in DAYS and day not in self.days)
            self.day = day
            self.date_depth = depth
            self.date_label = []
        elif cls & CARD_CLASSES:
            require(tag == "li" and len(cls & CARD_CLASSES)==1
                    and self.day in self.days and self.card_depth is None and self.date_depth is None)
            self.card_depth = depth
            self.card = {"url":None,"text":[]}
        elif tag == "a" and self.card_depth is not None:
            require(self.card["url"] is None and self.anchor_depth is None
                    and isinstance(values.get("href"),str) and PROFILE.fullmatch(values["href"]))
            self.card["url"] = values["href"]
            self.anchor_depth = depth
        elif tag == "a" and self.day_depth is not None:
            # A band profile outside a reviewed card indicates markup drift.
            require("/bands/" not in (values.get("href") or ""))
        elif self.card_depth is not None:
            require(self.anchor_depth is not None and tag in ("span","strong","em","b","small"))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.date_depth is not None:
            self.date_label.append(data)
        if self.anchor_depth is not None:
            self.card["text"].append(data)
        elif self.card_depth is not None:
            require(not data.strip())

    def handle_endtag(self, tag):
        if not self.stack:
            return
        require(tag == self.stack[-1])
        depth = len(self.stack)
        if depth == self.anchor_depth:
            self.anchor_depth = None
        if depth == self.card_depth:
            require(self.anchor_depth is None and self.card["url"] is not None)
            self.rows.append(row("".join(self.card["text"]),self.card["url"],self.day))
            require(len(self.rows)<=MAX_ROWS)
            self.days[self.day] += 1
            self.card = self.card_depth = None
        if depth == self.date_depth:
            require(" ".join("".join(self.date_label).split()) == DAYS[self.day])
            self.days[self.day] = 0
            self.date_depth = self.date_label = None
        if depth == self.day_depth:
            require(self.day in self.days and self.days[self.day]>0
                    and self.card_depth is None and self.date_depth is None)
            self.day = self.day_depth = None
        self.stack.pop()


def validate_rows(rows):
    require(isinstance(rows,list) and 0 < len(rows)<=MAX_ROWS)
    seen = set()
    profiles = {}
    days = set()
    for r in rows:
        require(isinstance(r,dict) and set(r)=={
            "label","nameKey","profileUrl","announcedDay","requiresIdentityReview"})
        require(r == row(r["label"],r["profileUrl"],r["announcedDay"])
                and r["requiresIdentityReview"] is True)
        profile = r["profileUrl"]
        require(profiles.get(profile,r["label"])==r["label"])
        profiles[profile] = r["label"]
        key = (r["announcedDay"],profile)
        require(key not in seen)
        seen.add(key)
        days.add(r["announcedDay"])
    require(days==set(DAYS))


def preview(source, edition, observed_on, today, document):
    require(source==SOURCE and type(edition) is int and edition==EDITION
            and type(observed_on) is date and type(today) is date
            and observed_on<=today and 1990<=edition<=today.year+2
            and type(document) is bytes and 0<len(document)<=MAX_BYTES)
    parser = _Lineup()
    parser.feed(document.decode("utf-8",errors="strict"))
    parser.close()
    require(parser.roots==1 and not parser.stack and parser.day_depth is None
            and parser.card_depth is None and parser.date_depth is None)
    validate_rows(parser.rows)
    return {"schema":SCHEMA,"source":SOURCE,"slug":"summer-breeze",
            "declaredEdition":edition,"editionVerified":False,
            "observedOn":observed_on.isoformat(),
            "documentSha256":hashlib.sha256(document).hexdigest(),
            "labelsVerifiedAgainstDocument":True,"sourceAuthenticated":False,
            "coverage":"unknown","performanceVerified":False,
            "publicationAllowed":False,"approvalsProposed":0,"rows":parser.rows}
