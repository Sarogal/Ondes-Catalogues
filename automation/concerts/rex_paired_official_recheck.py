"""Read-only proof for Le Rex's heading-free event detail and dated agenda.

The two pages belong to the same registered official venue. Neither the
candidate's cached date nor its claimed performers are evidence. The caller
must authenticate the venue, fetch both pages afresh and preserve the ordinary
Publisher checks. This helper makes no requests and grants no publication.
"""
from __future__ import annotations

import datetime as dt
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from automation.concerts import venue_adapters as adapter
from automation.concerts import open_world_visible_cards as cards
from automation.concerts import official_html_evidence as visible
from automation.concerts import official_venue_single_source as source
from automation.concerts import triage

AGENDA = "https://www.lerextoulouse.com/fr/programmation/rendez-vous/"
HOST = "www.lerextoulouse.com"
PLACEHOLDERS = {"guest", "special guest", "tba"}
CREDIT = re.compile(r"^✘\s*([^()✘]{2,120}?)\s*\(([^()]{2,120})\)$")


def supports(venue, url):
    if not isinstance(venue, dict) or not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    return (venue.get("id") == "le-rex-toulouse"
            and parsed.scheme == "https" and parsed.netloc == HOST
            and not parsed.query and not parsed.fragment
            and bool(adapter.EVENT_PATH.fullmatch(parsed.path))
            and url != AGENDA
            and source.official_origin(venue, url, exclusive=True) == AGENDA)


class VisibleRexList(adapter.RexList):
    """Existing row boundary, excluding hidden, navigation and script text."""
    def __init__(self):
        super().__init__()
        self.ignored = 0
        self.tainted = False
        self.tainted_links = set()
        self.in_list = False
        self.list_depth = 0

    def handle_starttag(self, tag, attrs):
        flags = dict(attrs)
        if tag == "ul" and flags.get("id") == "SpectaclesList":
            self.in_list = True
        if not self.in_list:
            return
        if tag == "ul":
            self.list_depth += 1
        hidden = (tag in visible.IGNORE | {"template", "iframe", "object"}
                  or "hidden" in flags or "inert" in flags
                  or "hidden" in (flags.get("class") or "").split()
                  or str(flags.get("aria-hidden", "")).lower() == "true"
                  or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                               flags.get("style") or "", re.I))
        if self.ignored or hidden:
            if self.depth:
                self.tainted = True
            if tag not in visible.VOID:
                self.ignored += 1
            return
        if tag == "li" and not self.depth:
            self.tainted = False
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.in_list:
            return
        if tag == "ul":
            self.list_depth -= 1
            if not self.list_depth:
                self.in_list = False
        if self.ignored:
            if tag not in visible.VOID:
                self.ignored -= 1
            return
        closing = tag == "li" and self.depth == 1
        super().handle_endtag(tag)
        if closing and self.tainted and self.rows:
            self.tainted_links.update(self.rows.pop()[1])

    def handle_data(self, data):
        if self.in_list and not self.ignored:
            super().handle_data(data)


def _agenda_row(html, url, when):
    parsed = VisibleRexList()
    parsed.feed(html)
    parsed.close()
    rows = []
    for content, links in parsed.rows:
        detail_urls = {urljoin(AGENDA, href) for href in links
                       if isinstance(href, str)}
        if url not in detail_urls:
            continue
        # A conflicting or malformed row for our URL cannot be ignored.
        same_origin_events = {u for u in detail_urls if
                              urlsplit(u).netloc == HOST
                              and adapter.EVENT_PATH.fullmatch(urlsplit(u).path)}
        rows.append((adapter.normalize_space(content), same_origin_events))
    if (parsed.ignored or parsed.depth or len(rows) != 1
            or url in {urljoin(AGENDA, href) for href in parsed.tainted_links}):
        return None
    line, linked = rows[0]
    matches = list(adapter.DATE_PATTERN.finditer(line))
    if linked != {url} or len(matches) != 1 or cards.CANCELLED.search(triage.words(line)):
        return None
    match = matches[0]
    day, month, year, hour, minute = match.groups()
    try:
        date = dt.date(int(year), adapter.MONTHS[month.lower()], int(day))
        dt.time(int(hour), int(minute))
    except ValueError:
        return None
    if date.isoformat() != when:
        return None
    # The last parenthesized field after the date is the agenda's explicit
    # genre list; never infer music from a biography or another event row.
    tail = line[match.end():]
    genres = list(adapter.GENRES_PATTERN.finditer(tail))
    if not genres:
        return None
    label = genres[-1]
    if not adapter.is_metal_genre(label[1]):
        return None
    title = tail[:label.start()].strip(" -–•")
    if (not title or len(title) > 180
            or re.search(r"\b(?:festival|fest|hors les murs)\b", triage.words(title))):
        return None
    names = [name.strip() for name in re.split(r"\s+[&+]\s+", title)]
    if names and triage.words(names[-1]) in PLACEHOLDERS:
        names.pop()
    keys = [triage.words(n) for n in names]
    if not 1 <= len(keys) <= 12 or not all(keys) or len(keys) != len(set(keys)) or any(
            key in PLACEHOLDERS for key in keys):
        return None
    labels = [v.strip() for v in label[1].split("|") if v.strip()]
    return keys, labels


class RexFields(HTMLParser):
    """Fixed Rex containers: hidden title/date may contradict, not prove a bill."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.fields = {}
        self.counts = {}
        self.bad = False

    def handle_starttag(self, tag, attrs):
        flags = dict(attrs)
        ident = flags.get("id")
        classes = (flags.get("class") or "").split()
        parent = self.stack[-1] if self.stack else ("", set(), False, ())
        scopes = set(parent[1])
        hidden = (parent[2] or tag in visible.IGNORE | {"template", "iframe", "object"}
                  or "hidden" in flags or "inert" in flags or "hidden" in classes
                  or str(flags.get("aria-hidden", "")).lower() == "true"
                  or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                    flags.get("style") or "", re.I)))
        active = parent[3]
        if ident in {"SpectacleDetail", "FooterInfo", "SpectaclesList"}:
            scopes.add(ident)
            self.counts[ident] = self.counts.get(ident, 0) + 1
            if hidden:
                self.bad = True
        key = None
        if "FooterInfo" in scopes and tag == "p" and "addr" in classes and not hidden:
            key = "address"
        elif "SpectacleDetail" in scopes:
            if tag == "p" and "date_concert" in classes:
                key = "date"
            elif tag == "h2" and "hidden" in classes:
                key = "title"
            elif tag == "p" and ident == "Styles" and not hidden:
                key = "genre"
            elif tag == "a" and "live" in classes and not hidden:
                key = "live"
            elif tag == "h1":
                self.bad = True
        if key:
            active = active + (key,)
            self.fields.setdefault(key, []).append([])
        if tag == "br":
            self.handle_data("\n")
        if tag not in visible.VOID:
            self.stack.append((tag, scopes, hidden, active))

    def handle_endtag(self, tag):
        if tag in visible.VOID:
            return
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not self.stack:
            return
        _, scopes, hidden, active = self.stack[-1]
        for key in active:
            if not hidden or key in {"date", "title"}:
                self.fields[key][-1].append(data)
        if "SpectacleDetail" in scopes and not hidden:
            self.fields.setdefault("visible", [[]])[0].append(data)

    def one(self, key):
        values = self.fields.get(key, [])
        return " ".join(" ".join(values[0]).split()) if len(values) == 1 else None


def _fields(html):
    parser = RexFields()
    parser.feed(html)
    parser.close()
    return parser


def _bill(title):
    names = [triage.words(n) for n in re.split(r"\s+[&+]\s+", title)]
    if names and names[-1] in PLACEHOLDERS:
        names.pop()
    return names


def observed_matches(lead, names):
    return _bill(lead) == [triage.words(n) for n in names]


def verify(agenda_html, detail_html, url, when, venue):
    """Return full named bill and explicit genres, or None. No network."""
    if not supports(venue, url) or any(
            not isinstance(page, str) or not 100 <= len(page) <= cards.MAX_HTML
            for page in (agenda_html, detail_html)):
        return None
    try:
        row = _agenda_row(agenda_html, url, when)
        if row is None:
            return None
        agenda, detail = _fields(agenda_html), _fields(detail_html)
        if (agenda.bad or detail.bad or agenda.counts.get("SpectaclesList") != 1
                or detail.counts.get("SpectacleDetail") != 1):
            return None
        for page in (agenda, detail):
            if (page.counts.get("FooterInfo") != 1 or not page.one("address")
                    or triage.words(page.one("address")) != triage.words(
                        venue["address"] + " " + venue["postalCode"] + " " + venue["city"])):
                return None
        names, labels = row
        date = detail.one("date") or ""
        date_match = adapter.DATE_PATTERN.fullmatch(date)
        if not date_match:
            return None
        day, month, year, hour, minute = date_match.groups()
        if dt.date(int(year), adapter.MONTHS[month.lower()], int(day)).isoformat() != when:
            return None
        dt.time(int(hour), int(minute))
        if (detail.bad or _bill(detail.one("title") or "") != names
                or triage.words(detail.one("live") or "") != "live"
                or [triage.words(v) for v in (detail.one("genre") or "").split(",")]
                    != [triage.words(v) for v in labels]):
            return None
        parts = detail.fields.get("visible", [[]])[0]
        whole = triage.words(" ".join(parts))
        for shown in adapter.DATE_PATTERN.finditer(" ".join(parts)):
            d, m, y, h, minute = shown.groups()
            if dt.date(int(y), adapter.MONTHS[m.lower()], int(d)).isoformat() != when:
                return None
            dt.time(int(h), int(minute))
        if (cards.CANCELLED.search(whole) or re.search(
                r"\b(?:annulation|hors les murs|changement de salle|changement de lieu)\b", whole)):
            return None
        credits = []
        for part in parts:
            for line in part.splitlines():
                if "✘" not in line:
                    continue
                match = CREDIT.fullmatch(" ".join(line.split()))
                if not match:
                    return None
                credits.append(match[1].strip())
        if [triage.words(n) for n in credits] != names:
            return None
        if not triage.genre_evidence({"classification": labels}):
            return None
        return credits, labels
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def replay(detail_html, url, when, venue, fetch, cache):
    if not supports(venue, url):
        return None
    try:
        return verify(fetch(AGENDA, cache), detail_html, url, when, venue)
    except (ValueError, OSError, TimeoutError):
        return None
