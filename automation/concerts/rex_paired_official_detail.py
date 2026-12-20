"""Read-only proof for Le Rex's heading-free event detail and dated agenda.

The two pages belong to the same registered official venue. Neither the
candidate's cached date nor its claimed performers are evidence. The caller
must authenticate the venue, fetch both pages afresh and preserve the ordinary
Publisher checks. This helper makes no requests and grants no publication.
"""
from __future__ import annotations

import datetime as dt
import re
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

    def handle_starttag(self, tag, attrs):
        flags = dict(attrs)
        hidden = (tag in visible.IGNORE | {"template", "iframe", "object"}
                  or "hidden" in flags or "inert" in flags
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
        if self.ignored:
            if tag not in visible.VOID:
                self.ignored -= 1
            return
        closing = tag == "li" and self.depth == 1
        super().handle_endtag(tag)
        if closing and self.tainted and self.rows:
            self.tainted_links.update(self.rows.pop()[1])

    def handle_data(self, data):
        if not self.ignored:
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
        for page in (agenda_html, detail_html):
            if not cards._footer_location(page, venue["city"], venue.get("address"),
                                          venue.get("postalCode")):
                return None
        detail = cards._CreditText()
        detail.feed(detail_html)
        detail.close()
        if detail.tainted or detail.ignored or detail.in_title:
            return None
        lines = [" ".join(s.split()) for s in "".join(detail.lines).splitlines() if s.strip()]
        whole = triage.words(" ".join(lines))
        if (cards.CANCELLED.search(whole) or re.search(
                r"\b(?:annulation|hors les murs|changement de salle|changement de lieu)\b", whole)
                or any(tag == "h1" for tag, _ in detail.blocks)):
            return None
        # Any explicit conflicting date in a machine-readable time element
        # contradicts the agenda even when the detail has no visible heading.
        dates = {cards._date(value) for tag, value in detail.blocks
                 if tag == "time" or (len(value) <= 64 and
                                      re.search(r"\b20\d{2}\b", value))}
        if dates - {None, when}:
            return None
        names, labels = row
        genre_keys = [triage.words(v) for v in labels]
        matches = [i for i, line in enumerate(lines)
                   if [triage.words(v) for v in line.split(",")] == genre_keys]
        if len(matches) != 1:
            return None
        pos = matches[0]
        if (not any(triage.words(line) == "live" for line in lines[:pos])
                or any("✘" in line for line in lines[:pos])):
            return None
        credits = []
        for line in lines[pos+1:]:
            if triage.words(line) in visible.END_SECTION:
                # The detail must not contain unrelated visible artist cards.
                return None
            if "✘" not in line:
                continue
            match = CREDIT.fullmatch(line)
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
