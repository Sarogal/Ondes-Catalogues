"""Discover a dated, named touring bill on a reviewed organizer's own page.

Dates and scoped ticket links are observations, not live ticket evidence.
Venue-directory matches are research hints only. No external fetch or publisher
authority is granted here; the existing P2 rotation owns the page request.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from urllib.parse import urlsplit

from event_site_microdata import _Tree, _visible_text
from triage import words

PROFILE = "organizer_visible_tour_ticket_links_review"
LABEL = "organizer_official_itinerary"
MONTHS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()
WEEKDAYS = "lundi mardi mercredi jeudi vendredi samedi dimanche".split()
HEADING = re.compile(r"(?:release party|concert|tourn[ée]e)\s*[:–-]?\s+(.+)", re.I)
ROW = re.compile(r"(?:^|[–—-]\s*)(\d{2})/(\d{2})/(20\d{2}|\d{2})\s*:\s*([^()]{2,100}?)\s*\((\d{2,3}|2[AB])\)(?=\s|$)")
REJECT = re.compile(r"\b(annulee?|annulation|reporte[e]?|report|cancelled|postponed|festival|fest|atelier|reunion|benevoles?|adhesion|don|loto)\b")
GENRE = re.compile(r"\b(?:metal|metalcore|deathcore|punk|hard rock|grindcore|stoner|thrash)\b")
TICKET_SCOPE = re.compile(r"/associations/[a-z0-9-]{2,45}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,158}[a-z0-9]")


def _https(url):
    try:
        p = urlsplit(url)
        return p if (p.scheme == "https" and p.netloc == p.hostname
                     and p.hostname and not p.query and not p.fragment) else None
    except (ValueError, TypeError):
        return None


def _ticket(source, url):
    base = _https(source.get("ticketAssociationUrl"))
    p = _https(url)
    if not base or base.netloc != "www.helloasso.com" or not TICKET_SCOPE.fullmatch(base.path):
        return None
    prefix = base.path + "/evenements/"
    # Only the explicitly reviewed association; never a widget, checkout,
    # arbitrary provider URL or a URL reconstructed from the event title.
    if p and p.netloc == base.netloc and p.path.startswith(prefix) and SLUG.fullmatch(p.path[len(prefix):]):
        return url
    return None


def _walk(node):
    if not node.visible or "visually-hidden" in node.attrs.get("class", "").split():
        return
    yield node
    for child in node.children:
        yield from _walk(child)


def _venue_key(name):
    value = words(name)
    return re.sub(r"^(?:le|la|les|l) ", "", value)


def _venue_hint(venue, dept, hints):
    matches = [v for v in hints if isinstance(v, dict)
               and str(v.get("department")) == dept
               and _venue_key(v.get("name")) == _venue_key(venue)
               and isinstance(v.get("city"), str) and v["city"].strip()]
    cities = {words(v["city"]) for v in matches}
    if len(cities) != 1:
        return None
    return matches[0]["city"]


def _artists(title):
    head = HEADING.fullmatch(title)
    if not head or REJECT.search(words(title)):
        return []
    parts = [s.strip() for s in re.split(r"\s+(?:[-–—+]|\bx\b)\s+", head[1], flags=re.I)]
    if not 1 <= len(parts) <= 12 or any(not 2 <= len(s) <= 100 for s in parts):
        return []
    if len({words(s) for s in parts}) != len(parts):
        return []
    return parts


def _ticket_day(text):
    m = re.fullmatch(r"(?:(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) )?(\d{1,2}) ([a-z]+) (20\d{2})", words(text))
    if not m or m[3] not in MONTHS:
        return None
    try:
        day = dt.date(int(m[4]), MONTHS.index(m[3]) + 1, int(m[2]))
    except ValueError:
        return None
    return day if not m[1] or WEEKDAYS[day.weekday()] == m[1] else None


def _section(nodes, source, today, hints):
    title = _visible_text(nodes[0])
    artists = _artists(title)
    if not artists:
        return []
    stops, conflicts, tickets = {}, set(), {}
    genres = []
    ticket_day = None
    for n in nodes[1:]:
        tag = n.tag
        value = _visible_text(n)
        if tag in {"p", "li"}:
            if re.search(r"\b(annulee?|annulation|reporte[e]?|cancelled|postponed)\b", words(value)):
                return []
            for match in ROW.finditer(value):
                d, m, y, venue, dept = match.groups()
                try:
                    day = dt.date(int(y) + (2000 if len(y) == 2 else 0), int(m), int(d))
                except ValueError:
                    continue
                venue = venue.strip()
                if day in stops and stops[day] != (venue, dept):
                    conflicts.add(day)
                stops[day] = (venue, dept)
            # Only explicit parenthesized genre labels beside named performers;
            # never the general description of the association or venue.
            for artist in artists:
                for match in re.finditer(r"(?<!\w)" + re.escape(artist) + r"\s*\(([^()]{3,100})\)", value, re.I):
                    label = re.split(r"\s+[–—-]\s+", match[1], maxsplit=1)[0].strip()
                    if GENRE.search(words(label)) and label not in genres:
                        genres.append(label)
        elif tag in {"h3", "h4", "h5", "h6"}:
            ticket_day = _ticket_day(value)
        elif tag == "a" and ticket_day:
            url = _ticket(source, n.attrs.get("href"))
            if url:
                tickets.setdefault(ticket_day, set()).add(url)
    rows = []
    for day, (venue, dept) in sorted(stops.items()):
        urls = tickets.get(day, set())
        if day < today or day in conflicts or len(urls) != 1:
            continue
        url = next(iter(urls))
        # One ticket must not ambiguously identify two different tour stops.
        if sum(url in links for links in tickets.values()) != 1:
            continue
        key = "|".join((source["id"], day.isoformat(), url))
        city = _venue_hint(venue, dept, hints)
        rows.append({
            "candidateId": "organizer-itinerary:" + hashlib.sha256(key.encode()).hexdigest()[:24],
            "source": LABEL, "sourceRole": "organizer_official",
            "sourceUrl": source["url"], "sourcePage": source["url"],
            "ticketUrl": url, "ticketLinkReviewOnly": True,
            "date": day.isoformat(), "name": title, "leadArtist": artists[0],
            "artistNamesToVerify": artists, "venue": venue, "city": city,
            "department": dept, "venueCityHintOnly": bool(city),
            "classification": genres, "genreToConfirm": True, "lineupToConfirm": True,
            "venueAddressToVerify": True, "coordinatesToVerify": True,
            "officialDetailFound": False, "individualOfficialDetailMissing": True,
            "sourceConfidence": "Organisateur : étape datée et lien de billetterie, preuves indépendantes requises",
            "publicationAllowed": False, "reviewRequired": True,
        })
    return rows


def scan(html, actual, source, today, hints=()):
    if (source.get("adapter") != PROFILE or source.get("publish_automatically") is not False
            or source.get("priority") != "P2" or actual != source.get("url")
            or not _https(actual) or type(today) is not dt.date
            or not isinstance(html, str) or not 0 < len(html) <= 1_000_000):
        raise ValueError("unreviewed or unbounded organizer itinerary")
    parser = _Tree()
    parser.feed(html)
    parser.close()
    sections = []
    for node in _walk(parser.root):
        if node.tag in {"h1", "h2"}:
            if node.tag == "h2" and _artists(_visible_text(node)):
                sections.append([node])
            elif sections and sections[-1]:
                sections.append([])
        elif sections and sections[-1] and node.tag in {"p", "li", "h3", "h4", "h5", "h6", "a"}:
            sections[-1].append(node)
    rows = [row for section in sections if section for row in _section(section, source, today, hints)]
    # Same link/date seen in several event sections is ambiguous: hold all.
    counts = {}
    for row in rows:
        k = row["ticketUrl"]
        counts[k] = counts.get(k, 0) + 1
    return [r for r in rows if counts[r["ticketUrl"]] == 1]
