"""Bounded Sortilège first-party WordPress tour discovery, never approval.

The source is fixed to the management-confirmed artist identity. A visible
French date and a same-origin individual detail are independent of ticket
links; the latter are hints, never fetch destinations or publication proof.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import re
from urllib.parse import urljoin, urlsplit

import discover
import promoter_agendas as visible
import livenation_tour_adapter as live

URL = "https://sortilege.website/concerts/"
ARTIST_ID = "sortilege"
MAX_CARDS = 100
MAX_DETAILS = 6
SENSITIVE = re.compile(r"\b(?:annul\w*|report\w*|cancel\w*|postpon\w*|"
                       r"reschedul\w*|festival|fest)\b")


def detail_url(raw):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 500 or any(ord(c) < 33 for c in raw):
        return None
    try:
        p = urlsplit(urljoin(URL, raw))
        if (p.scheme == "https" and p.netloc == "sortilege.website"
                and not p.query and not p.fragment
                and re.fullmatch(r"/event/[a-z0-9]+(?:-[a-z0-9]+)*/", p.path)):
            return p.geturl()
    except ValueError:
        pass
    return None


def day_from_text(text):
    m = re.fullmatch(r"(\d{1,2}) ([a-z]+) (20\d{2})", visible.key(text))
    if not m or m[2] not in live.MONTHS:
        return None
    try:
        return dt.date(int(m[3]), live.MONTHS[m[2]], int(m[1]))
    except ValueError:
        return None


def read_index(body, today):
    root = visible.tree(body)
    listings = [n for n in root.nodes() if n.attrs.get("id") == "post-list"]
    if len(listings) != 1:
        raise ValueError("Unique official tour list required")
    links = [n for n in listings[0].nodes() if n.tag == "a" and n.has("event-link")]
    if len(links) > MAX_CARDS:
        raise ValueError("Oversized official tour list")
    result, conflicts = {}, set()
    for link in links:
        fields = [n.text() for n in link.nodes() if n.tag == "div" and n.has("event-line-node")]
        url = detail_url(link.attrs.get("href"))
        if len(fields) != 3 or not url:
            continue
        date = day_from_text(fields[0])
        place = [x.strip() for x in fields[1].split(",")]
        title = fields[2]
        if (date is None or date < today or len(place) != 3 or place[1] != "FR"
                or not all(2 <= len(x) <= 160 for x in (place[0], place[2], title))
                or SENSITIVE.search(visible.key(" ".join(fields)))):
            continue
        row = (date.isoformat(), place[0], place[2], title, url)
        if url in result and result[url] != row:
            conflicts.add(url)
        result[url] = row
    return sorted((r for u, r in result.items() if u not in conflicts),
                  key=lambda r: (r[0], r[4]))


def ticket_link(raw):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 1000 or any(ord(c) < 33 for c in raw):
        return None
    try:
        p = urlsplit(raw)
        if (p.scheme == "https" and p.hostname and "." in p.hostname
                and not p.username and not p.password and not p.fragment
                and p.port in (None, 443) and p.path not in ("", "/")):
            try:
                ipaddress.ip_address(p.hostname)
            except ValueError:
                if not p.hostname.endswith((".local", ".internal", ".localhost", ".test")):
                    return raw
    except ValueError:
        pass
    return None


def detail_ticket(body, row):
    """Require the same date, city, venue and event label on the detail page."""
    date, city, venue, title, _url = row
    root = visible.tree(body)
    wrappers = [n for n in root.nodes() if n.has("event-wrapper")]
    if len(wrappers) != 1:
        raise ValueError("Unique official event detail required")
    wrapper = wrappers[0]
    headings = [n.text() for n in wrapper.nodes() if n.has("event-boldtitle")]
    if headings != [title] or SENSITIVE.search(visible.key(wrapper.text())):
        raise ValueError("Conflicting event title or status")
    cells = {}
    for tr in (n for n in wrapper.nodes() if n.tag == "tr"):
        td = [n for n in tr.children if isinstance(n, visible.Node) and n.tag == "td" and not n.hidden]
        if len(td) != 2 or not td[0].has("event-icon"):
            continue
        icons = [cls for n in td[0].nodes() for cls in
                 ("fa-calendar", "fa-globe", "fa-arrow-down") if n.has(cls)]
        if len(icons) == 1:
            if icons[0] in cells:
                raise ValueError("Repeated detail field")
            cells[icons[0]] = td[1].text()
    d = day_from_text(cells.get("fa-calendar", ""))
    if (d is None or d.isoformat() != date
            or visible.key(cells.get("fa-globe")) != visible.key(city + ", FR")
            or visible.key(cells.get("fa-arrow-down")) != visible.key(venue)):
        raise ValueError("Conflicting official detail")
    links = {ticket_link(n.attrs.get("href")) for n in wrapper.nodes()
             if n.tag == "a" and n.has("button") and visible.key(n.text()) in ("tickets", "billetterie")}
    links.discard(None)
    return next(iter(links)) if len(links) == 1 else None


def candidates(body, source, artist, catalogue, day, *, fetch, robots, slot=0):
    if (source.get("url") != URL or source.get("artistId") != ARTIST_ID
            or source.get("sourceRole") != "artist_official"
            or visible.key(artist) != "sortilege"):
        raise ValueError("Unregistered artist identity")
    rows = read_index(body, day)
    count = min(MAX_DETAILS, len(rows))
    offset = ((day.toordinal() * 4 + slot) * MAX_DETAILS) % len(rows) if rows else 0
    chosen = {rows[(offset+i) % len(rows)][4] for i in range(count)}
    known = {(discover.norm(v.get("name")), live.normalized_city(v.get("city"))): v.get("id")
             for v in catalogue.get("venues", []) if isinstance(v, dict)}
    results = []
    for row in rows:
        date, city, venue, _title, url = row
        ticket, checked = None, False
        if url in chosen and robots(url):
            try:
                detail, final = fetch(url, timeout=12, cap=1_200_000)
            except (OSError, ValueError, TimeoutError):
                detail, final = None, None
            if detail is not None:
                if final != url:
                    continue
                try:
                    ticket = detail_ticket(detail, row)
                except ValueError:
                    # Contradictory individual evidence must not become a lead.
                    continue
                checked = True
        key = "|".join((ARTIST_ID, date, discover.norm(city), discover.norm(venue)))
        venue_id = known.get((discover.norm(venue), live.normalized_city(city)))
        candidate = {
            "candidateId": "artist-tour:" + hashlib.sha256(key.encode()).hexdigest()[:24],
            "artistId": ARTIST_ID, "source": "artist_official_tour",
            "sourceRole": "artist_official", "sourcePage": URL,
            "sourceUrl": url, "eventDetailUrl": url,
            "date": date, "name": artist, "leadArtist": artist, "venue": venue, "city": city,
            "venueIdIfKnown": venue_id, "newVenueToReview": venue_id is None,
            "venueAddressToVerify": True, "coordinatesToVerify": True,
            "genreToConfirm": True, "lineupToConfirm": True, "classification": [],
            "officialDetailFound": checked, "sourceConfidence": "official artist tour; independent review required",
            "publicationAllowed": False, "reviewRequired": True,
        }
        if ticket:
            candidate["ticketUrl"] = ticket
            candidate["additionalSourceUrls"] = [ticket]
        results.append(candidate)
    return results
