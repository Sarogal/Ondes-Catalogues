"""Offline HTML reader for the reviewed NecroFury roster, not a network client.

The visible main band grid is the source. Footer links, promotional text and
other pages are not observations. Metadata remains candidate evidence only.
"""
import hashlib
from html.parser import HTMLParser
import re
from urllib.parse import urljoin

from scripts import concert_artist_scope_contract as scope
from scripts import music_booking_roster_discovery as discovery

MAX_BYTES = 2_000_000
MAX_DEPTH = 32
VOID = frozenset(("area","base","br","col","embed","hr","img","input","link",
                  "meta","param","source","track","wbr"))
LOGO = re.compile(r"https://www\.necrofuryagency\.com/assets/img/bands/[a-zA-Z0-9_-]+\.(?:png|webp|svg|jpe?g)")
FIELDS = {"band-card__name":"name","band-card__style":"genreHint"}


def classes(attrs):
    return set((attrs.get("class") or "").split())


def local_url(value, pattern):
    scope.require(isinstance(value,str) and 1 <= len(value) <= 240
                  and not any(c.isspace() or c in "\\%?#" for c in value)
                  and all(p not in (".","..") for p in value.split("/")))
    url = urljoin(discovery.ROSTER_URL,value)
    scope.require(pattern.fullmatch(url) is not None)
    return url


class RosterParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.main = False
        self.main_seen = False
        self.grid = None
        self.grid_seen = False
        self.card = None
        self.stack = []
        self.rows = []

    def handle_starttag(self,tag,attributes):
        attrs = dict(attributes)
        if self.grid or self.card is not None:
            scope.require(len(attrs) == len(attributes))
        cls = classes(attrs)
        if tag == "main":
            scope.require(not self.main and not self.main_seen and attrs.get("id") == "main")
            self.main = self.main_seen = True
            return
        if not self.main:
            return
        if tag in ("ul","ol") and "band-grid" in cls:
            scope.require(not self.grid_seen and self.card is None)
            self.grid = tag
            self.grid_seen = True
            return
        if not self.grid:
            return
        if tag == "li" and "band-card" in cls:
            scope.require(self.card is None and len(self.rows) < discovery.MAX_ROWS)
            self.card = {"name":[],"genreHint":[],"countries":[],"profileUrl":None,"logoUrl":None,
                         "fields":set()}
            self.stack = [("li",None)]
            return
        scope.require(self.card is not None)
        scope.require(len(self.stack) < MAX_DEPTH and tag not in ("li","main","ul","ol","script","style"))
        field = next((f for c,f in FIELDS.items() if c in cls),None)
        if field:
            scope.require(tag == "span" and field not in self.card["fields"]
                          and any(t == "a" for t,_ in self.stack))
            self.card["fields"].add(field)
        if tag == "a":
            scope.require(self.card["profileUrl"] is None and len(self.stack) == 1)
            self.card["profileUrl"] = local_url(attrs.get("href"),discovery.PROFILE)
        if tag == "img" and "flag" in cls and any(f == "name" for _,f in self.stack):
            alt = attrs.get("alt","")
            scope.require(bool(scope.exact(alt)) and len(alt) <= 80
                          and len(self.card["countries"]) < 8)
            self.card["countries"].append(alt)
        if tag == "img" and "band-card__logo" in cls:
            scope.require(self.card["logoUrl"] is None and any(t == "a" for t,_ in self.stack))
            self.card["logoUrl"] = local_url(attrs.get("src"),LOGO)
        if tag not in VOID:
            self.stack.append((tag,field))

    def handle_startendtag(self,tag,attributes):
        self.handle_starttag(tag,attributes)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_data(self,data):
        if self.card is not None:
            for _,field in reversed(self.stack):
                if field:
                    self.card[field].append(data)
                    break
        elif self.grid:
            scope.require(not data.strip())

    def handle_endtag(self,tag):
        if not self.main:
            return
        if self.card is not None and tag not in VOID:
            scope.require(bool(self.stack) and self.stack[-1][0] == tag)
            self.stack.pop()
            if tag == "li":
                self.finish_card()
            return
        if self.grid:
            scope.require(tag == self.grid)
            self.grid = None
        elif tag == "main":
            self.main = False

    def finish_card(self):
        card = self.card
        name = " ".join("".join(card["name"]).split())
        genre = " ".join("".join(card["genreHint"]).split())
        scope.require(bool(scope.exact(name)) and bool(scope.folded(name))
                      and card["profileUrl"] is not None and len(genre) <= 400)
        self.rows.append({"name":name,"profileUrl":card["profileUrl"],
                          "genreHintText":genre or None,
                          "countryHints":list(dict.fromkeys(card["countries"])),
                          "logoCandidateUrl":card["logoUrl"]})
        self.card = None


def preview_html(html, *, source_url, observed_on, today, name_index):
    """Parse only bounded supplied HTML; callers still must authenticate fetch.

    No download, archive access, verified facts or event approvals. The hash
    records the exact supplied document, not a signature of its origin.
    """
    scope.require(source_url == discovery.ROSTER_URL and isinstance(html,str)
                  and 0 < len(html) <= MAX_BYTES)
    raw = html.encode("utf-8")
    scope.require(len(raw) <= MAX_BYTES)
    parser = RosterParser()
    parser.feed(html)
    parser.close()
    scope.require(parser.main_seen and parser.grid_seen and not parser.main
                  and parser.grid is None and parser.card is None and bool(parser.rows))
    # Duplicate URLs with conflicting hints are not overwritten.
    hints = {}
    for row in parser.rows:
        url = row["profileUrl"]
        if url in hints:
            scope.require(hints[url] == row)
        hints[url] = row
    plan = discovery.build_plan(
        [{"name":r["name"],"profileUrl":r["profileUrl"]} for r in parser.rows],
        source_url=source_url,observed_on=observed_on,today=today,name_index=name_index)
    return {"schema":"grossesondes.music.booking-roster-html-preview.v1",
            "sourceSha256":hashlib.sha256(raw).hexdigest(),
            "plan":plan,"profileHints":[hints[k] for k in sorted(hints)],
            "artistIdentityVerified":False,"rightsCleared":False,
            "publicationAllowed":False,"eventPublicationAllowed":False}
