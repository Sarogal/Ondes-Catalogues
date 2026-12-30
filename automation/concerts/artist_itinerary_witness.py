"""Reviewed official artist itineraries: a second, independent event observation.

The manifest binds a reviewed artist website and exact tour path, not an
artist-name allowlist or encyclopedia admission. The visible upcoming row
must agree with the organizer's named bill, civil date, venue, municipality
and exact ticket campaign link; history/hidden content cannot prove a show.
No ticket fetch, redirect following, geo approval, or Publisher authority.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from event_site_microdata import _Tree, _visible_text
from triage import words

MANIFEST = Path(__file__).with_name("artist-itinerary-witness-sources.json")
PROFILE = "official_artist_upcoming_tour_row.v1"
DATE = re.compile(r"(?<!\d)(\d{1,2})\s+([A-Za-zÀ-ÿ.]+)\s+(20\d{2})(?!\d)")
MONTHS = {
    name: i for i, labels in enumerate((
        "jan january janv janvier", "feb february fev fevr fevrier",
        "mar march mars", "apr april avr avril", "may mai", "jun june juin",
        "jul july juil juillet", "aug august aout", "sep sept september septembre",
        "oct october octobre", "nov november novembre", "dec december decembre"), 1)
    for name in labels.split()
}
UPCOMING = {"upcoming shows", "upcoming concerts", "upcoming tour dates",
            "concerts a venir", "prochaines dates", "prochains concerts"}
REJECT = re.compile(r"\b(?:cancelled|canceled|postponed|rescheduled|annule|annulee|reporte|reportee|festival|fest)\b")
TICKET = re.compile(r"/(?:beta/)?associations/[a-z0-9-]{2,45}/evenements/[a-z0-9][a-z0-9-]{1,158}[a-z0-9]")


def _https(url):
    try:
        p = urlsplit(url)
        return p if (p.scheme == "https" and p.hostname and p.netloc == p.hostname
                     and not p.query and not p.fragment) else None
    except (ValueError, TypeError):
        return None


def _domain(url):
    p = _https(url)
    return ".".join(p.hostname.split(".")[-2:]) if p else None


def read_sources():
    try:
        document = json.loads(MANIFEST.read_text(encoding="utf-8"))
        if document.get("schema") != "grossesondes.concert.artist_itinerary_witness_sources.v1":
            return []
        rows = document["sources"]
        if not isinstance(rows, list) or len(rows) > 200:
            return []
        return [r for r in rows if isinstance(r, dict)
                and r.get("enabled") is True and r.get("profile") == PROFILE
                and isinstance(r.get("artist"), str) and words(r["artist"])
                and _https(r.get("url")) and _https(r.get("identityEvidenceUrl"))
                and _domain(r["url"]) == _domain(r["identityEvidenceUrl"])]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def witness_sources(example):
    names = example.get("artistNamesToVerify")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return []
    organizer_domain = _domain(example.get("sourcePage"))
    if not organizer_domain:
        return []
    members = {words(n) for n in names}
    rows = [r for r in read_sources() if words(r["artist"]) in members
            and _domain(r["url"]) != organizer_domain]
    # An ambiguous reviewed artist identity never selects a URL by name alone.
    return sorted([r for r in rows if sum(words(x["artist"]) == words(r["artist"])
                  for x in rows) == 1], key=lambda r: (r["artist"], r["url"]))


def _walk(node):
    if not node.visible or set(node.attrs.get("class", "").split()) & {
            "hidden", "d-none", "sr-only", "visually-hidden", "screen-reader-text"}:
        return
    yield node
    for child in node.children:
        yield from _walk(child)


def _ticket_key(url):
    p = _https(url)
    if not p or p.netloc != "www.helloasso.com" or not TICKET.fullmatch(p.path):
        return None
    # Link comparison only: /beta is a presentation alias of the exact
    # same association/campaign slug. Never synthesize or fetch either URL.
    return p.path.removeprefix("/beta") if p.path.startswith("/beta/") else p.path


def _venue(value):
    return re.sub(r"^(?:le|la|les|l|the) ", "", words(value))


def _contains(value, name):
    key = words(name)
    return bool(key and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", words(value)))


def _row(node):
    text = _visible_text(node)
    dates = list(DATE.finditer(text))
    if len(dates) != 1 or text[:dates[0].start()].strip():
        return None
    m = dates[0]
    month = MONTHS.get(words(m[2]))
    if not month:
        return None
    try:
        day = dt.date(int(m[3]), month, int(m[1]))
    except ValueError:
        return None
    # The country marker separates the city from the event title; never
    # inherit geography from another row, page footer or general tour map.
    tail = text[m.end():].strip()
    match = re.fullmatch(r"(.{2,100}?)\s+[–—-]\s+(.{2,180}?)\s*🇫🇷\s*(.{2,100}?),\s*France(?:\s+(?:Tickets?|Billetterie|Réserver)(?:\s*→)?)?", tail, re.I)
    if not match:
        return None
    venue, title, city = (v.strip() for v in match.groups())
    links = {n.attrs.get("href") for n in _walk(node) if n.tag == "a"
             and _ticket_key(n.attrs.get("href"))}
    return day, venue, title, city, links


def verify(html, source, organizer, city_hint, today):
    """Return a distinct artist observation only for one exact upcoming row."""
    if (source not in read_sources() or not isinstance(html, str)
            or not 0 < len(html) <= 400_000 or not isinstance(city_hint, str)
            or type(today) is not dt.date
            or not isinstance(organizer, dict)):
        return None
    names = organizer.get("artistNames")
    if not isinstance(names, list) or not names or words(source["artist"]) not in {words(n) for n in names}:
        return None
    if _domain(source["url"]) == _domain(organizer.get("organizerPage")):
        return None
    ticket = _ticket_key(organizer.get("ticketUrl"))
    if not ticket:
        return None
    try:
        target = dt.date.fromisoformat(organizer["date"])
        if target < today:
            return None
        tree = _Tree()
        tree.feed(html)
        tree.close()
        all_nodes = list(_walk(tree.root))
        titles = [_visible_text(n) for n in all_nodes if n.tag == "title"]
        if len(titles) != 1 or not _contains(titles[0], source["artist"]):
            return None
        starts = [i for i,n in enumerate(all_nodes) if n.tag == "h2"
                  and words(_visible_text(n)) in UPCOMING]
        if len(starts) != 1:
            return None
        start = starts[0] + 1
        end = next((i for i in range(start,len(all_nodes))
                    if all_nodes[i].tag in {"h1","h2"}), len(all_nodes))
        section = all_nodes[start:end]
        parsed = [(n, _row(n)) for n in section
                  if n.tag in {"div","article","li","p","tr","section"}
                  and not any(child.tag in {"h1","h2"} for child in list(_walk(n))[1:])]
        parsed = [(n,r) for n,r in parsed if r is not None]
        # Nested DOM containers may represent one row. Retain the smallest
        # complete row with its ticket link; NOT two separate matching rows.
        complete = [(n,r) for n,r in parsed if r[4]]
        minimal = [(n,r) for n,r in complete if not any(
            child is other for child in list(_walk(n))[1:]
            for other,_ in complete)]
        matches = [r for _,r in minimal if r[0] == target
                   and _venue(r[1]) == _venue(organizer.get("venue"))
                   and words(r[3]) == words(city_hint)]
        if len(matches) != 1:
            return None
        day, venue, title, city, links = matches[0]
        if (REJECT.search(words(title)) or REJECT.search(words(venue))
                or not (_contains(title, names[0]) or words(source["artist"]) == words(names[0]))
                or {_ticket_key(u) for u in links} != {ticket}):
            return None
        return {"artist": source["artist"], "artistPage": source["url"],
                "date": day.isoformat(), "venue": venue, "city": city,
                "country": "France", "sameTicketCampaignLinked": True,
                "ticketPageFetched": False, "venueAddressVerified": False,
                "coordinatesVerified": False, "publicationAllowed": False}
    except (KeyError, ValueError, TypeError, RecursionError):
        return None
