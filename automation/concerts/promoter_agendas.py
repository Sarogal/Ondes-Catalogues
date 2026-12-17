"""Read-only inventory of first-party multi-venue promoter agendas.

An index card is a research hint, never a proof of artist identity, genre,
venue, ticket, concert or publication. Profiles are reviewed in code; no
promoter address is inherited as a concert venue. No network in this module.
"""
from __future__ import annotations

import datetime as dt
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

MAX_HTML = 3_000_000
MAX_CARDS = 300
BASE = "https://www.base-productions.com/concerts/"
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
HIDDEN = {"script", "style", "template", "noscript", "svg", "iframe", "nav", "footer", "head"}
SENSITIVE = re.compile(r"\b(?:annul[eé]e?s?|report[eé]e?s?|changement de date|cancelled|postponed|rescheduled)\b", re.I)


def clean(value):
    return " ".join(str(value or "").split())


def key(value):
    value = unicodedata.normalize("NFKD", clean(value).casefold()).replace("ø", "o")
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in value if not unicodedata.combining(c))))


def venue_key(value):
    return re.sub(r"^(?:le|la|les|l)\s+", "", key(value))


def parse_day(value):
    match = re.fullmatch(r"(\d{2})([/.])(\d{2})\2(20\d{2})", clean(value))
    if not match:
        return None
    try:
        return dt.date(int(match[4]), int(match[3]), int(match[1])).isoformat()
    except ValueError:
        return None


def detail_url(raw, index=BASE):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 500 or any(ord(c) < 33 for c in raw):
        return None
    try:
        u = urlsplit(urljoin(index, raw))
        origin = urlsplit(index)
        if (index != BASE or u.scheme != "https" or u.netloc != origin.netloc
                or u.query or u.fragment or "%" in u.path
                or not re.fullmatch(r"/concerts/[a-zA-Z0-9-]+/", u.path)):
            return None
        return u.geturl()
    except ValueError:
        return None


class Node:
    def __init__(self, tag, attrs, hidden=False):
        self.tag, self.attrs, self.hidden = tag, attrs, hidden
        self.children = []

    def nodes(self):
        for child in self.children:
            if isinstance(child, Node) and not child.hidden:
                yield child
                yield from child.nodes()

    def text(self):
        return clean(" ".join(child.text() if isinstance(child, Node) else child
                              for child in self.children
                              if not isinstance(child, Node) or not child.hidden))

    def has(self, cls):
        return cls in (self.attrs.get("class") or "").split()


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document", {})
        self.stack = [self.root]
        self.count = 0

    def handle_starttag(self, tag, attrs):
        self.count += 1
        if self.count > 40_000 or len(self.stack) > 100:
            raise ValueError("Oversized markup")
        a = dict(attrs)
        hidden = (self.stack[-1].hidden or tag in HIDDEN or "hidden" in a
                  or a.get("aria-hidden") == "true"
                  or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                    a.get("style") or "", re.I)))
        node = Node(tag, a, hidden)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not self.stack[-1].hidden:
            self.stack[-1].children.append(data)


def tree(html):
    if not isinstance(html, str) or not 0 < len(html) <= MAX_HTML:
        raise ValueError("Invalid HTML size")
    p = Tree()
    p.feed(html)
    p.close()
    return p.root


def read_index(html, today, index=BASE):
    if index != BASE or type(today) is not dt.date:
        raise ValueError("Unreviewed source profile")
    root = tree(html)
    grids = [n for n in root.nodes() if n.has("wpgb-content-1") and n.has("row")]
    if len(grids) != 1:
        raise ValueError("Unique visible programme grid required")
    cards = [n for n in grids[0].nodes() if n.has("col-12") and n.has("col-md-3")]
    if not 1 <= len(cards) <= MAX_CARDS:
        raise ValueError("Unexpected card count")
    rows, held = [], 0
    for card in cards:
        anchors = [(detail_url(n.attrs.get("href"), index), n.text())
                   for n in card.nodes() if n.tag == "a" and n.text()]
        fields = [n.text() for n in card.nodes() if n.tag == "p"]
        if len(anchors) != 1 or len(fields) != 2 or not anchors[0][0]:
            held += 1
            continue
        url, title = anchors[0]
        day = parse_day(fields[0])
        place = fields[1].rsplit(" - ", 1)
        if not day or len(place) != 2 or not all(2 <= len(v) <= 160 for v in place) or not 2 <= len(title) <= 350:
            held += 1
            continue
        if day < today.isoformat():
            continue
        rows.append({"title": title, "date": day, "venueHint": place[0],
                     "cityHint": place[1], "sourceUrl": url,
                     "sensitiveNotice": bool(SENSITIVE.search(title)),
                     "genreToConfirm": True, "publicationAllowed": False})
    # Conflicting cards with the same URL are not silently reduced to one show.
    counts = {}
    for row in rows:
        counts[row["sourceUrl"]] = counts.get(row["sourceUrl"], 0) + 1
    held += sum(counts[r["sourceUrl"]] != 1 for r in rows)
    return {"totalCards": len(cards), "heldCards": held,
            "rows": [r for r in rows if counts[r["sourceUrl"]] == 1],
            "publicationAllowed": False}


def clean_title(title):
    return re.sub(r"^\[(?:CHANGEMENT DE DATE|ANNUL[EÉ]|REPORT[EÉ])\]\s*", "", title, flags=re.I)


# Explicit event-local prose, not names guessed from bios, a poster or an URL.
FRENCH_WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
FRENCH_MONTHS = ("janvier", "fevrier", "mars", "avril", "mai", "juin",
                 "juillet", "aout", "septembre", "octobre", "novembre", "decembre")
DATED_BILL = re.compile(
    r"^(.{2,350}?)\s+en concert le\s+([a-zéû]+)\s+(\d{1,2})\s+"
    r"([a-zéû]+)\s+(20\d{2})\s+à\s+(.{2,160})$", re.I)
UNKNOWN_BILL_LABELS = frozenset({
    "tba", "guest", "guests", "special guest", "special guests", "support",
    "support act", "opening act", "premiere partie", "a confirmer",
    "artiste inconnu", "concert", "festival",
})


def explicit_labels(text):
    if (not isinstance(text, str) or not 1 <= len(text) <= 350
            or SENSITIVE.search(text)
            or re.search(r"\b(?:feat\.?|ft\.|featuring|special guests?)\b", text, re.I)):
        return None
    labels = [x.strip() for x in text.split(" + ")]
    keys = [key(x) for x in labels]
    if (not 1 <= len(labels) <= 12 or len(set(keys)) != len(keys)
            or any(not 2 <= len(x) <= 160 for x in labels)
            or any(len(k) < 2 or k in UNKNOWN_BILL_LABELS for k in keys)
            or any("+" in x or "[" in x or "]" in x or re.search(r"\s[/&]\s", x)
                   for x in labels)):
        return None
    return labels


def description_bill(paragraphs, title, day, venue):
    """Review-only names in a bounded, explicit dated concert announcement.

    The exact detail date, weekday and named venue must match. A singleton
    heading may be the first member of a longer bill; this is never evidence
    that the announced list is exhaustive. A standalone artist biography
    or a ticket URL is not an announcement.
    """
    announcements = [m for p in paragraphs
                     if (m := DATED_BILL.fullmatch(p.rstrip(".!").strip()))]
    if not announcements:
        return None, None
    if len(announcements) != 1:
        return None, "DESCRIPTION_BILL_AMBIGUOUS"
    m = announcements[0]
    try:
        actual = dt.date.fromisoformat(day)
        date_ok = (key(m[2]) == FRENCH_WEEKDAYS[actual.weekday()]
                   and int(m[3]) == actual.day
                   and key(m[4]) == FRENCH_MONTHS[actual.month-1]
                   and int(m[5]) == actual.year)
    except (ValueError, TypeError):
        return None, "DESCRIPTION_BILL_DATE_DIFFERENT"
    if not date_ok:
        return None, "DESCRIPTION_BILL_DATE_DIFFERENT"
    if (not venue_key(venue)
            or venue_key(m[6]).replace(" ", "") != venue_key(venue).replace(" ", "")):
        return None, "DESCRIPTION_BILL_PLACE_DIFFERENT"
    labels, heading = explicit_labels(m[1]), explicit_labels(title)
    if not labels or not heading:
        return None, "DESCRIPTION_BILL_AMBIGUOUS"
    if (list(map(key, labels)) != list(map(key, heading))
            and not (len(heading) == 1 and len(labels) > 1 and key(heading[0]) == key(labels[0]))):
        return None, "DESCRIPTION_BILL_DIFFERENT"
    if len(labels) == 1:
        # A dated singleton phrase may still describe a theatrical show.
        # Require a separate direct self-description of a musical act.
        name = re.escape(key(labels[0]))
        if not any(re.match(name + r" est (?:un groupe|une formation|un artiste|une artiste|un duo|un trio)\b", key(p))
                   for p in paragraphs):
            return None, None
    return labels, None


def review_detail(html, index_row):
    """The detail must match date, venue, city and entire printed title.
    Preserve disagreements for review, never infer missing support acts.
    """
    if not detail_url(index_row.get("sourceUrl")):
        raise ValueError("Unreviewed detail origin")
    root = tree(html)
    events = [n for n in root.nodes() if n.has("base-event")]
    if len(events) != 1:
        raise ValueError("Unique event container required")
    def field(cls):
        matches = [n.text() for n in events[0].nodes() if n.has(cls)]
        if len(matches) != 1 or not matches[0]:
            raise ValueError("Missing or repeated detail field")
        return matches[0]
    title = field("base-event-title")
    day = parse_day(field("base-event-date"))
    city, venue = field("base-event-city"), field("base-event-hall")
    if not day:
        raise ValueError("Invalid detail date")
    desc = [n for n in events[0].nodes() if n.has("base-event-description")]
    if len(desc) > 1:
        raise ValueError("Repeated detail description")
    issues = []
    if key(clean_title(index_row["title"])) != key(title):
        issues.append("INDEX_DETAIL_BILL_DIFFERENT")
    if day != index_row["date"]:
        issues.append("INDEX_DETAIL_DATE_DIFFERENT")
    if venue_key(venue) != venue_key(index_row["venueHint"]) or key(city) != key(index_row["cityHint"]):
        issues.append("INDEX_DETAIL_PLACE_DIFFERENT")
    if index_row["sensitiveNotice"] or SENSITIVE.search(title):
        issues.append("SENSITIVE_DATE_OR_STATUS_REVIEW")
    paragraphs = [n.text() for n in desc[0].nodes() if n.tag == "p"] if desc else []
    name_hints, issue = description_bill(paragraphs, title, day, venue)
    if issue:
        issues.append(issue)
    result = {"sourceUrl": index_row["sourceUrl"], "title": title, "date": day,
            "venueHint": venue, "cityHint": city, "issues": issues,
            "descriptionPresent": bool(desc and desc[0].text()),
            "genreToConfirm": True, "publicationAllowed": False}
    if name_hints and not issues:
        result.update(explicitDescriptionBillHints=name_hints,
                      descriptionBillScope="dated_event_paragraph_research_only",
                      fullBillVerified=False)
    return result


def coverage(inventory, catalogue, registry=None):
    """Conservative date + announced venue + title/artist hints.
    City differences are surfaced, not silently equated; no duplicate verdict.
    """
    if not isinstance(catalogue, dict) or catalogue.get("schemaVersion") != 1:
        raise ValueError("Invalid catalogue")
    artists = {a["id"]: a["name"] for a in catalogue["artists"]}
    venues = {v["id"]: v for v in catalogue["venues"]}
    private = [] if registry is None else list(registry["items"].values())
    rows = []
    for row in inventory["rows"]:
        title = key(clean_title(row["title"]))
        lead = key(clean_title(row["title"]).split(" + ")[0].split(" ft. ")[0])
        exact, partial, conflicts, pending = [], [], [], []
        for e in catalogue["events"]:
            if e.get("date") != row["date"] or e.get("status") == "cancelled":
                continue
            v = venues.get(e.get("venueId"), {})
            if venue_key(v.get("name")) != venue_key(row["venueHint"]):
                continue
            labels = {key(artists.get(a)) for a in e.get("artistIds", [])}
            if title != key(e.get("title")) and lead not in labels:
                continue
            if key(v.get("city")) != key(row["cityHint"]):
                conflicts.append(e["id"])
            elif title == key(e.get("title")):
                exact.append(e["id"])
            else:
                partial.append(e["id"])
        for entry in private:
            c = entry.get("candidate") or {}
            if (c.get("date") == row["date"]
                    and venue_key(c.get("venue")) == venue_key(row["venueHint"])
                    and (key(c.get("name")) == title or key(c.get("leadArtist")) == lead
                         or key(c.get("name")).startswith(lead + " "))):
                pending.append({"status": entry.get("status"), "bucket": c.get("reviewBucket"),
                                "cityDiffers": key(c.get("city")) != key(row["cityHint"])})
        rows.append({**row, "exactCatalogueTitleHints": exact, "headlinerOnlyHints": partial,
                     "cityConflictHints": conflicts, "privateReviewHints": pending})
    return {"totalCards": inventory["totalCards"], "heldCards": inventory["heldCards"],
            "rows": rows, "privateRegistryCompared": registry is not None,
            "publicationAllowed": False}
