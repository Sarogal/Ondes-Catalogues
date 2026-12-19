"""Generic, quarantined first-party concert cards visible in ordinary HTML.

Some official sites present a semantic *sequence* of visible elements:
complete date -> named artist bill -> explicitly labelled concert genre ->
visible venue attribution, without Event/MusicEvent JSON-LD. This parser
recognizes the INFORMATION RELATIONSHIP, not a site-specific CSS selector,
domain, artist or address. A site URL from the private registry is NOT proof
that the room owns that domain. Results are discovery hints only; Publisher
must independently re-fetch, authenticate and geolocate the event.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import official_html_evidence as visible
from triage import words

MAX_HTML = 1_000_000
DATE_SEPARATOR = re.compile(r"\s+[–—―]\s+")
CONCERT_GENRE = re.compile(r"(?i)^\s*(?:concert|live concert|concert live)\s*[–—―-]\s*(.+?)\s*$")
VENUE_ARROW = re.compile(r"^\s*[→➡]\s*(.+?)\s*$")
TRAILING_KIND = re.compile(r"\s+[–—―-]\s+(?:salle\b|music venue\b|concert hall\b).*", re.I)
CANCELLED = re.compile(
    r"\b(?:annule|annulee|report|reporte|reportee|cancelled|canceled|postponed|rescheduled)\b")
ARTIST_SPLIT = re.compile(r"\s+\+\s+")
PLACEHOLDER = frozenset({"tba", "guest", "special guest",
                         "premiere partie", "artiste surprise", "a confirmer"})


def _room_key(raw):
    key = words(raw)
    return re.sub(r"^(?:le|la|les|l|the)\s+", "", key)


def _numbered_street_key(value):
    """Expand only a road-type abbreviation in a complete numbered address.

    This is textual equivalence, not geographic proof. Keep the house
    number, suffix, road type and every street-name token. Never substitute
    an adjacent building or a different road type.
    """
    match = re.fullmatch(
        r"([0-9]{1,4})(?:\s*(bis|ter|quater))?\s+([a-z]+)\s+(.+)",
        words(value))
    if not match:
        return None
    kind = {"bd": "boulevard", "bvd": "boulevard", "av": "avenue",
            "ave": "avenue", "all": "allee", "imp": "impasse",
            "rte": "route", "ch": "chemin"}.get(match[3], match[3])
    return match[1], match[2] or "", kind, match[4]


def _same_visible_street(left, right):
    if words(left) == words(right):
        return bool(words(left))
    first, second = _numbered_street_key(left), _numbered_street_key(right)
    return first is not None and second is not None and first == second


def _date(text):
    # The standalone em dash joining day and month is decorative; the date
    # still MUST supply an explicit full year and a valid calendar day.
    normalized = DATE_SEPARATOR.sub(" ", text)
    found = visible._date_in(normalized)
    if not isinstance(found, str) or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", found):
        return None
    return found


def _artists(label):
    label = " ".join(str(label or "").split())
    if not 2 <= len(label) <= MAX_HTML:
        return None
    names = [x.strip() for x in ARTIST_SPLIT.split(label)]
    if (not names
            or any(not 2 <= len(x) <= 120 for x in names)
            or any(words(x) in PLACEHOLDER for x in names)
            or len({words(x) for x in names}) != len(names)):
        return None
    if any(re.search(r"(?i)\b(?:billetterie|concert|ouverture|portes|salle)\b", x)
           for x in names):
        return None
    return names


def extract(html, room, city, today):
    """Return strictly associated event-card leads, never a publication claim.

    Use only <p>-level visible blocks. Recommendation panels often have
    <h2> date / <h5> genre / <h3> artist but are NOT official detail proof:
    do not join them with the primary venue page or nearby paragraphs.
    """
    if (not isinstance(html, str) or len(html) > MAX_HTML
            or not isinstance(room, str) or not 2 <= len(room) <= 140
            or not isinstance(city, str) or not 2 <= len(city) <= 120
            or not isinstance(today, dt.date) or isinstance(today, dt.datetime)):
        return []
    parser = visible.VisibleBlocks(complete_blocks=True)
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return []
    blocks = parser.blocks
    # An official venue page must at least display the asserted city.
    # This is a weak correlation, not origin or geographic attestation.
    if not visible._contains(" ".join(x for _, x in blocks), city):
        return []
    paras = [x for tag, x in blocks if tag == "p"]
    matches, identities = [], set()
    for i in range(len(paras) - 3):
        date = _date(paras[i])
        if not date or date < today.isoformat():
            continue
        artists = _artists(paras[i + 1])
        if not artists:
            continue
        genre_match = CONCERT_GENRE.fullmatch(paras[i + 2])
        place_match = VENUE_ARROW.fullmatch(paras[i + 3])
        if not genre_match or not place_match:
            continue
        genre = visible._explicit_label(genre_match[1])
        name = TRAILING_KIND.sub("", place_match[1]).strip()
        if (not genre or _room_key(name) != _room_key(room)
                or not _room_key(name)):
            continue
        around = " ".join(paras[max(0, i - 2): i + 4])
        if CANCELLED.search(words(around)):
            continue
        key = (date, tuple(words(a) for a in artists), _room_key(name))
        if key in identities:
            continue
        identities.add(key)
        matches.append({
            "date": date, "artists": artists, "genre": genre,
            "venue": room, "city": city,
            "evidenceScope": "visible-event-card-review-only",
        })
    return matches


class _FooterAddress(HTMLParser):
    """Only a real footer's address text; never event, artist or genre evidence."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_footer = False
        self.ignored = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "footer":
            self.in_footer = True
        if self.in_footer and tag in {"script", "style", "noscript", "svg", "form"}:
            self.ignored += 1

    def handle_endtag(self, tag):
        if tag == "footer":
            self.in_footer = False
            self.ignored = 0
        elif self.in_footer and self.ignored and tag in {
                "script", "style", "noscript", "svg", "form"}:
            self.ignored -= 1

    def handle_data(self, text):
        if self.in_footer and not self.ignored:
            self.parts.append(text)


def _footer_location(html, city, address, postal):
    if not isinstance(address, str) or len(words(address)) < 5:
        return False
    if not isinstance(postal, str) or not re.fullmatch(r"\d{5}", postal):
        return False
    parser = _FooterAddress()
    parser.feed(html)
    parser.close()
    content = " ".join(parser.parts)
    return (visible._contains(content, address)
            and visible._contains(content, postal + " " + city))


class _PresentedBlocks(visible.VisibleBlocks):
    """Opt-in strict visible fields; hidden text cannot complete a credit."""
    def __init__(self, *, allow_decorative_svg=False):
        super().__init__(leaf_divs=True, complete_blocks=True)
        self.tainted = False
        self.allow_decorative_svg = allow_decorative_svg
        self.icon = False
        self.icon_metadata = 0

    def handle_starttag(self, tag, attrs):
        if self.icon:
            # Only geometry and non-rendered accessibility metadata are
            # permitted. SVG text or foreign HTML may carry a hidden roster.
            if tag not in {"g", "path", "rect", "circle", "ellipse", "line",
                           "polyline", "polygon", "defs", "clippath",
                           "title", "desc"}:
                self.tainted = True
            if tag in {"title", "desc"}:
                self.icon_metadata += 1
            super().handle_starttag(tag, attrs)
            return
        if (self.allow_decorative_svg and not self.ignored and tag == "svg"
                and not any(f[0] in {"h1", "h2", "h3", "h4", "h5", "p",
                                      "strong", "time"} for f in self.frames)):
            self.icon = True
            self.ignored = 1
            return
        flags = dict(attrs)
        hidden = (tag in {"template", "math", "iframe", "object"}
                  or "hidden" in flags or "inert" in flags
                  or str(flags.get("aria-hidden", "")).lower() == "true"
                  or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                               flags.get("style") or "", re.I))
        if not self.ignored and (hidden or tag in visible.IGNORE):
            if any(f[0] in {"h1", "p", "span", "strong", "time"}
                   or (f[0] == "div" and not f[2]) for f in self.frames):
                self.tainted = True
            if tag not in visible.VOID:
                self.ignored = 1
            return
        super().handle_starttag(tag, attrs)


    def handle_data(self, data):
        if self.icon and not self.icon_metadata and data.strip():
            self.tainted = True
        super().handle_data(data)

    def handle_endtag(self, tag):
        if self.icon and tag in {"title", "desc"}:
            self.icon_metadata -= 1
        super().handle_endtag(tag)
        if self.icon and not self.ignored:
            if tag != "svg" or self.icon_metadata:
                self.tainted = True
            self.icon = False
            self.icon_metadata = 0

    def close(self):
        super().close()
        if self.icon:
            self.tainted = True


def _presented_detail(html, room, city, when, address, postal):
    """H1 headliner, compact genre, full date, exact room/address, presenter.

    An organizer's explicit credit may name additional artists. It cannot
    substitute another room at the same address or infer unnamed supports.
    """
    if (not isinstance(address, str) or len(words(address)) < 5
            or not isinstance(postal, str) or not re.fullmatch(r"\d{5}", postal)):
        return None
    parser = _PresentedBlocks()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return None
    if parser.tainted:
        return None
    headings = [(i, t) for i, (tag, t) in enumerate(parser.blocks) if tag == "h1"]
    if len(headings) != 1:
        return None
    start, title = headings[0]
    headliners = _artists(title)
    if not headliners or _room_key(title) == _room_key(room):
        return None
    section = []
    for tag, t in parser.blocks[start + 1:]:
        if words(t).rstrip() in visible.END_SECTION | {
                "vous devriez aimer", "recommandations", "related concerts"}:
            break
        section.append((tag, t))
    if (len(section) > 160 or CANCELLED.search(words(" ".join(t for _, t in section)))
            or {d for _, t in section for d in [visible._date_in(t)] if d} != {when}):
        return None
    fields = [t for tag, t in section if tag in {"p", "div"}]
    # Some HTML wraps H1 in a paragraph. A literal duplicate is not a field.
    if fields and words(fields[0]) == words(title):
        fields.pop(0)
    if len(fields) < 4:
        return None
    label, date, location = fields[:3]
    styles = {words(g) for g in visible.KNOWN_GENRES} - {"hardcore", "rock"}
    styles |= {"thrash metal", "punk rock", "sludge metal", "stoner metal"}
    if (not visible._explicit_label(label)
            or any(words(g) not in styles for g in re.split(r"\s*/\s*", label))
            or not re.fullmatch(r"\d{1,2}/\d{1,2}/20\d{2}|20\d{2}-\d{2}-\d{2}|"
                                r"\d{1,2}\s+\w+\s+20\d{2}", date)
            or _date(date) != when):
        return None
    place = re.fullmatch(r"(.+?),\s*(.+?)\s+[–—-]\s+(.+)", location)
    if (not place or _room_key(place[1]) != _room_key(room)
            or not _same_visible_street(place[2], address)
            or words(place[3]) not in {words(city), words(postal + " " + city)}):
        return None
    credit = re.compile(r"^(.{2,100}?)\s+(?:présente(?:nt)?|presente(?:nt)?|presents?)"
                        r"\s*:?\s+(.+)$", re.I)
    # The first substantive paragraph following the fields is the credit.
    tail = fields[3:]
    if tail and words(tail[0]) in {"billetterie", "tickets"}:
        tail = tail[1:]
    if not tail:
        return None
    credits = [m for t in tail for m in [credit.fullmatch(t)] if m]
    first = credit.fullmatch(tail[0])
    if not first or len(credits) != 1:
        return None
    bill = _artists(first[2])
    if (not bill or [words(n) for n in bill[:len(headliners)]] !=
            [words(n) for n in headliners]):
        return None
    return bill, [label]


def _split_dated_room_card(html, room, when, address, postal):
    """Heading-based event card with split date, explicit room/street and bill.

    Called only after the normal independent venue/source ownership check.
    The existing exact numbered street and room jointly identify the place;
    no generic footer, guessed city, venue-wide genre or artist social count.
    """
    if (not _numbered_street_key(address)
            or not isinstance(postal, str) or not re.fullmatch(r"\d{5}", postal)):
        return None
    parser = _PresentedBlocks(allow_decorative_svg=True)
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return None
    if parser.tainted:
        return None
    blocks = parser.blocks
    # Ignore duplicate inline renderings, never flatten separate headings.
    headings = [(i, k, v) for i, (k, v) in enumerate(blocks)
                if k in {"h1", "h2", "h3", "h4", "h5"}]
    primary = [i for i, (_, k, _) in enumerate(headings) if k == "h1"]
    if not 1 <= len(primary) <= 2:
        return None
    pos = primary[-1]
    end, _, title = headings[pos]
    if (len(primary) == 2 and words(headings[primary[0]][2]) != words(title)
            or re.search(r"\b(?:festival|fest)\b", words(title))):
        return None
    names = _artists(title)
    if not names or _room_key(title) == _room_key(room):
        return None
    months = {key: value for key, value in visible.MONTHS.items()}
    months.update(dict(zip(("jan", "fev", "mar", "avr", "mai", "jun",
                            "jul", "aou", "sep", "oct", "nov", "dec"),
                           range(1, 13))))
    dates = []
    for i in range(len(headings)-2):
        (_, a, day), (_, b, month), (_, c, year) = headings[i:i+3]
        if (a, b, c) != ("h2", "h3", "h3"):
            continue
        if not (re.fullmatch(r"\d{1,2}", day) and words(month) in months
                and re.fullmatch(r"20\d{2}", year)):
            continue
        try:
            dates.append((i, dt.date(int(year), months[words(month)], int(day)).isoformat()))
        except ValueError:
            return None
    if len(dates) != 1 or dates[0][1] != when:
        return None
    i = dates[0][0]
    if i+5 > pos or (len(primary) == 2 and primary[0] >= i):
        return None
    (_, k, place), (_, street_kind, street) = headings[i+3:i+5]
    if (k, street_kind) != ("h4", "h4") or _room_key(place) != _room_key(room):
        return None
    if not _same_visible_street(street, address):
        return None
    # Only compact time/ticket fields may intervene between address and bill.
    for _, kind, value in headings[i+5:pos]:
        if kind != "h4" or not re.fullmatch(
                r"(?i)(?:[0-2]?\d:[0-5]\d|(?:entrée|entree|prévente|prevente|tarif)\s*:\s*[0-9 ,.–€-]+)", value):
            return None
    if pos+1 >= len(headings) or headings[pos+1][1] != "h2":
        return None
    genre_at, _, raw_genres = headings[pos+1]
    labels = [v.strip() for v in raw_genres.split(",")]
    if (not labels or len(labels) > 8 or any(not 2 <= len(v) <= 48
            or len(words(v).split()) > 4 for v in labels)):
        return None
    genres = list(dict.fromkeys(v for v in labels if visible._explicit_label(v)))
    if not genres:
        return None
    section = []
    for kind, value in blocks[headings[i][0]:]:
        if words(value) in visible.END_SECTION | {"a voir aussi",
                "vous devriez aimer", "recommandations", "related concerts"}:
            break
        section.append((kind, value))
    if (len(section) > 180 or CANCELLED.search(words(" ".join(v for _, v in section)))
            or re.search(r"\b(?:hors les murs|autre salle|changement de lieu|"
                         r"changement de salle|offsite|change of venue)\b",
                         words(" ".join(v for _, v in section)))):
        return None
    # An explicit named artist/style/origin credit independently confirms
    # EACH title member. Reject missing or additional credits; no artist is
    # created from an event title alone, and no biographies supply genres.
    credits = []
    for kind, value in blocks[genre_at+1:]:
        if words(value) in visible.END_SECTION | {"a voir aussi",
                "vous devriez aimer", "recommandations", "related concerts"}:
            break
        if kind != "strong":
            continue
        match = re.fullmatch(r"(.{2,120}?)\s*\[([^\[\]|]{2,100})\|([^\[\]|]{2,100})\]", value)
        if match:
            credits.append(words(match[1]))
    if credits != [words(n) for n in names]:
        return None
    return names, genres


class _CreditText(_PresentedBlocks):
    """Preserve BR-separated credits without mixing hidden or nested copies."""
    def __init__(self):
        super().__init__()
        self.lines = []
        self.titles = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.ignored:
            return
        if tag == "title":
            self.in_title = True
            self.titles.append([])
        elif tag in {"p", "br", "li", "div", "section", "article", "hr"}:
            self.lines.append("\n")

    def handle_endtag(self, tag):
        if not self.ignored:
            if tag == "title":
                self.in_title = False
            elif tag in {"p", "li", "div", "section", "article"}:
                self.lines.append("\n")
        super().handle_endtag(tag)

    def handle_data(self, data):
        if not self.ignored:
            if self.in_title:
                self.titles[-1].append(data)
            else:
                self.lines.append(data.replace("\n", " "))
        super().handle_data(data)


def _dated_credit_detail(html, room, city, day):
    """Heading-free detail. Require agreement of title, presenter and visible bill."""
    if "□" not in html and "&#" not in html:
        return None
    parser = _CreditText()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, RecursionError, TypeError):
        return None
    if parser.tainted or len(parser.titles) != 1 or parser.in_title or parser.ignored:
        return None
    title = " ".join("".join(parser.titles[0]).split())
    header = re.fullmatch(r"(\d\d\.\d\d\.\d\d)\s+[–—-]\s+Concert\s*:\s*"
                          r"([^+→|:;]{2,100}?)\s*→\s*(.{2,100})", title, re.I)
    if (not header or header[1] != day.strftime("%d.%m.%y")
            or words(header[3]) != words(room) or not _artists(header[2])
            or re.search(r"\b(?:fest|festival|avec|feat|versus|vs|guest|annule|reporte)\b", words(title))):
        return None
    lines = [" ".join(s.split()) for s in "".join(parser.lines).splitlines() if s.strip()]
    plain = words(" ".join(lines))
    if (CANCELLED.search(plain) or re.search(
            r"\b(?:annulation|report|deplace|hors les murs|premiere partie|"
            r"support act|opening act|changement de salle|festival)\b", plain)
            or visible._date_in(" ".join(lines)) != day.isoformat()):
        return None
    credits = [i for i, line in enumerate(lines) if "□" in line]
    if (len(credits) != 2 or not credits[0]
            or sum(bool(re.search(r"présente(?:nt)?\s*:$", line, re.I)) for line in lines) != 1):
        return None
    i, j = credits
    if (j not in (i+1, i+2) or j+2 >= len(lines)
            or not re.fullmatch(r".{2,160}\s+présente(?:nt)?\s*:", lines[i-1], re.I)
            or not re.fullmatch(r"□\s*\+\s*guest", lines[j], re.I)
            or (j == i+2 and not re.fullmatch(
                r"(?:https?://)?(?:www\.)?[a-z0-9.-]+\.[a-z]{2,12}/?", lines[i+1], re.I))):
        return None
    act = re.fullmatch(r"□\s*([^()+]{2,100}?)\s*\(([^()]{2,48})\)", lines[i])
    if not act or act[1].casefold() != header[2].casefold():
        return None
    genre = act[2].strip()
    if words(genre) not in set(visible.KNOWN_GENRES) | {"death doom"}:
        return None
    if [words(v) for v in lines[j+1].lstrip("📍 ").split(",")] != [words(city), words(room)]:
        return None
    weekday = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")[day.weekday()]
    date = words(lines[j+2])
    if (not re.fullmatch(weekday + r" \d{1,2} [a-z]+ 20\d\d", date)
            or visible._date_in(date) != day.isoformat()
            or any(re.match(r"^\s*\+", line) for line in lines)):
        return None
    return [act[1]], [genre]


def verified_detail(html, room, city, when, *, address=None, postal=None,
                    diagnostics=None):
    """Verify a single first-party HTML event after INDEPENDENT source ownership.

    Both artist-H1 pages and venue-branded H1 pages with an explicit
    presenter heading are common. Venue-branded PROGRAMME LISTINGS alone do
    not prove a concert: require one full date + named bill + compact event
    genre + matching venue card before any recommendation section. Never
    infer genres from descriptive paragraphs or from nearby events.
    """
    def held(reason):
        if diagnostics is not None:
            diagnostics["visibleDetail"] = reason
        return None

    try:
        day = dt.date.fromisoformat(when)
    except (TypeError, ValueError):
        return held("invalid_date")
    if not isinstance(html, str) or len(html) > MAX_HTML:
        return held("invalid_html")
    parsed = visible.VisibleBlocks(leaf_divs=True, complete_blocks=True)
    try:
        parsed.feed(html)
        parsed.close()
    except (ValueError, TypeError, RecursionError):
        return held("html_parse_error")
    blocks = parsed.blocks
    split = _split_dated_room_card(html, room, when, address, postal)
    if split is not None:
        return split
    # Footer text is intentionally excluded from the musical parser. A
    # matching exact published address + postcode/city can nevertheless
    # corroborate the already independently authenticated physical venue.
    if not visible._contains(" ".join(t for _, t in blocks), city):
        if not _footer_location(html, city, address, postal):
            return held("city_or_exact_footer_address_missing")
    headings = [(i, t) for i, (tag, t) in enumerate(blocks) if tag == "h1"]
    if not headings:
        credit = _dated_credit_detail(html, room, city, day)
        if credit is not None:
            return credit
    if len(headings) != 1:
        return held("single_h1_missing")
    start, title = headings[0]
    if re.search(r"\b(?:festival|fest)\b", words(title)):
        return held("festival_heading")
    brand_heading = _room_key(title) == _room_key(room)
    names = None if brand_heading else _artists(title)
    if not brand_heading and not names:
        return held("invalid_artist_heading")
    section = blocks[start + 1:]
    # Recommendations may be introduced by ordinary paragraphs, not just
    # semantic H2/H3 headings. Their cards cannot attest this primary event.
    end_labels = visible.END_SECTION | {
        "vous devriez aimer", "recommandations", "related concerts"
    }
    cutoff = next((i for i, (tag, t) in enumerate(section)
                   if tag in {"p", "h2", "h3", "h4", "h5", "div", "span", "strong", "text"}
                   and words(t) in end_labels), len(section))
    section = section[:min(cutoff, 160)]
    if CANCELLED.search(words(" ".join(t for _, t in section))):
        return held("cancellation_word_in_section")
    if brand_heading:
        # A venue's calendar list is NOT an individual event detail. Only a
        # presenter's dedicated show page can supply this second HTML shape.
        first_date_idx = next((i for i, (tag, t) in enumerate(section)
                               if tag in {"p", "time", "strong", "text", "div", "span", "h2", "h3", "h4", "h5"}
                               and _date(t)), len(section))
        preceding = section[:first_date_idx]
        if not any(tag in {"h2", "h3"}
                   and re.search(r"\b(?:presente|presentent|presents|presented by)\b",
                                 words(t))
                   for tag, t in preceding):
            return held("presenter_heading_missing")
        # The page must not contain several distinct announced show dates
        # inside its primary event section. Repeated SAME date is fine.
        observed = {_date(t) for tag, t in section if tag in {
            "p", "time", "strong", "text", "div", "span", "h2", "h3", "h4", "h5"} and _date(t)}
        if observed != {when}:
            return held("primary_date_missing_or_ambiguous")
    else:
        dates = [_date(t) for tag, t in section[:16]
                 if tag in {"p", "time", "strong", "text", "div", "span"} and _date(t)]
        if not dates or dates[0] != when:
            return held("artist_heading_date_mismatch")
    # A complete field can be a paragraph or a generic leaf div. Inline
    # fragments and wrapper divs must not form synthetic event cards.
    paras = [t for tag, t in section if tag in {"p", "div"}]
    matches = {}
    for i in range(max(0, len(paras) - 3)):
        if _date(paras[i]) != when:
            continue
        bill = _artists(paras[i + 1])
        genre = CONCERT_GENRE.fullmatch(paras[i + 2])
        place = VENUE_ARROW.fullmatch(paras[i + 3])
        if (not bill or (names and [words(n) for n in bill] !=
                         [words(n) for n in names])
                or not genre or not place):
            continue
        label = visible._explicit_label(genre[1])
        if not label or _room_key(TRAILING_KIND.sub("", place[1]).strip()) != _room_key(room):
            continue
        key = (tuple(words(n) for n in bill), words(label))
        matches[key] = (bill, [label])
    if not matches and not brand_heading:
        detail = _presented_detail(html, room, city, when, address, postal)
        if detail is not None:
            return detail
    if len(matches) != 1:
        return held("unique_date_bill_genre_room_card_missing")
    return next(iter(matches.values()))
