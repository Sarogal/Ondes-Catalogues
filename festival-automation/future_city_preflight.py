"""Observe CURRENT-edition commune announcements without inventing a venue.

Official organizer homepage and at most two SAME-HOST current-edition/visit
pages. A city is only a first-party, edition-dated claim; no coordinates
or map pin exist here. Re-observe on separate days; public publisher must
independently re-fetch official proof and the national commune registry.
"""
from __future__ import annotations
import argparse
from datetime import date, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from dns_pinned_https import fetch_public_html, safe_public_url
from future_geo_preflight import (
    _VisibleOrganizerLinks, _matching_event, _name, _country,
    safe_fetch_failure_code,
    _atomic, eligible, official_access_links,
)
SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
from grossesondes_structured_roster import (
    JsonLD, SENSITIVE_STATUSES, edition_name, iso_day, walk,
)
from grossesondes_official_html_edition import (
    CANCEL, VisibleText, VisibleParagraphs, MONTHS as OFFICIAL_MONTHS,
    dominant_visible_range, explicit_ranges, fold,
)

from grossesondes_reviewed_ticket_edition import (
    REVIEWED as REVIEWED_TICKET_PAIRS, independently_verify_city as reviewed_pair_city,
)
from curated_future_lead_watch import checked_curated_fetch

SCHEMA = "grossesondes.future-festival-city-private.v1"
STATE_KEY = "future_edition_city_observations_private"
CURSOR_KEY = "future_edition_city_rotation_cursor"
MAX_INTERNAL_PAGES = 2
# 13 currently eligible editions; 8 per run covers them across both daily cycles.
# Keep a bounded, auditable budget; geo research retains its own cap of four.
MAX_CHECKS = 8
MAX_NESTED_NEWS_PAGES = 2
CITY_PATTERN = re.compile(
    r"\b(?:à|au|in|at)\s+([A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+"
    r"(?:[-'][A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+)*"
    r"(?:\s+[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+(?:[-'][A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ]+)*){0,3})"
)
EXCLUDE = re.compile(r"(?:202[0-6]|201\d|archive|photo|contact|cookie|mentions|"
                     r"billet|ticket|shop|boutique|privacy|partenaire)", re.I)
CURRENT = re.compile(r"(?:2027|2028|2029|20[3-4]\d|edition|nouvelle|new|"
                     r"actu|news|actualite|nouveaute|dates)", re.I)


def _normal(value):
    return "".join(re.findall(r"[a-z0-9]+", fold(value)))


def _city_jsonld(html, row):
    parser = JsonLD()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if not start or not end:
        return None
    facts = set()
    for document in parser.documents[:30]:
        for event in walk(document):
            if not _matching_event(event, row):
                continue
            if (iso_day(event.get("startDate")) != start
                    or iso_day(event.get("endDate")) != end
                    or str(event.get("eventStatus", "")).rsplit("/", 1)[-1].casefold()
                       in SENSITIVE_STATUSES):
                return False
            location = event.get("location")
            if not isinstance(location, dict):
                return None
            raw_types = location.get("@type", [])
            types = raw_types if isinstance(raw_types, list) else [raw_types]
            if "place" not in {str(t).rsplit("/", 1)[-1].casefold() for t in types}:
                return False
            address = location.get("address")
            if not isinstance(address, dict):
                return None
            city = _name(address.get("addressLocality"))
            # Require either explicit FR or pre-registered same-city context.
            if (city is None or
                    (address.get("addressCountry") not in (None, "")
                     and _country(address) != "FR") or
                    (_country(address) != "FR"
                     and _normal(city) != _normal(row.get("city")))):
                return False
            facts.add(city)
    return next(iter(facts)) if len(facts) == 1 else (False if facts else None)



def _title_identifies_official_festival(html, name):
    """Title confirms ONLY the host's festival identity, never dates or town.

    Some official festival websites display their name solely as an image logo
    rather than visible text. A stale SEO year in <title> must NOT be borrowed
    as evidence for this year's dates or municipality.
    """
    title = _EditionTitle()
    try:
        title.feed(html)
        title.close()
    except (ValueError, TypeError, UnicodeError):
        return False
    raw = " ".join(" ".join(title.parts).split())
    return 8 <= len(raw) <= 250 and name.search(fold(raw)) is not None


def _city_visible(html, row):
    """A named dated edition, or a first-party edition/date/city hero.

    The title may be in the official site's heading/identity while the
    current-year date and city are in a separate hero caption. The latter
    MUST explicitly say "édition" and put the location AFTER the current
    dates in its own visible block. A bare historic venue, organizer address,
    or undated contact/footer does not establish a future location.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if start is None or end is None or start.year != end.year:
        return None
    words = re.findall(r"[a-z0-9]+",
                       re.sub(r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    name = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
                      + r"(?![a-z0-9])")
    parser = VisibleParagraphs()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    blocks = [raw for raw in
              " ".join(parser.parts).split(VisibleParagraphs.SEP)
              if 0 < len(raw) <= 1100]
    # Another event's generic date + city can never be attributed to the
    # published festival unless this SAME official page names its festival.
    branded = (_title_identifies_official_festival(html, name) or
               any(name.search(" ".join(fold(raw).split())) for raw in blocks))
    facts = set()
    for raw in blocks:
        paragraph = " ".join(fold(raw).split())
        if (CANCEL.search(paragraph)
                or {int(y) for y in re.findall(r"(?<!\d)20[2-4]\d(?!\d)", raw)}
                   != {start.year}):
            continue
        ranges = {(a, b) for _, _, a, b
                  in explicit_ranges(paragraph, start.year)}
        if dominant_visible_range(ranges) != (start, end):
            continue
        named = name.search(paragraph) is not None
        hero = (not named and branded
                and re.search(r"\bedition\b", paragraph) is not None)
        # Current official festival pages can print a unique EXACT date span
        # and "Légna (39)" in the same hero <p>, while the branded festival
        # identity is in a different heading. The already signed first-party
        # root supplies provenance, not the identity of an unrelated event.
        # Requiring a printed department after the year prevents accepting
        # bare generic town words or an archive/footer contact address.
        dated_locality = (not named and not hero and branded
                          and row.get("startDate") is not None
                          and row.get("endDate") is not None)
        if dated_locality:
            for match in re.finditer(
                    rf"(?<!\d){start.year}(?!\d)\s*"
                    r"(?:[·•:–—\-]\s*)?"
                    r"([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
                    r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+){0,2})"
                    r"\s*\((\d{2,3}|2[AB])\)",
                    raw):
                candidate, department = match.group(1), match.group(2)
                # Two different locality/dept annotations in the same
                # date hero are contradictory: never pick the first match.
                locality_count = len(re.findall(
                    r"[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
                    r"\s*\((?:\d{2,3}|2[AB])\)", raw))
                if (locality_count != 1
                        or row.get("department") not in (None, "", department)
                        or re.search(
                            r"\b(?:Festival|France|Vente|Billetterie|"
                            r"Programmation)\b", candidate)):
                    continue
                city = _name(candidate)
                if city:
                    facts.add(city)
        # A first-party current-edition practical-info block may state the
        # exact signed dates and a single "dans la salle ... à Commune" even
        # when the festival name appears only in the homepage heading.
        # Do not borrow a historic venue: the date interval must already
        # match this SAME visible paragraph; two place claims are ambiguous.
        dated_visit = (not named and not hero and branded
                       and re.search(r"\brendez[\W_]+vous\b", paragraph)
                       and re.search(r"\bdans\s+la\s+salle\b", paragraph))
        if dated_visit:
            towns = [city for match in CITY_PATTERN.finditer(raw)
                     if (city := _name(match.group(1))) is not None]
            if len(towns) == 1 and not re.search(
                    r"\b(?:Festival|France|Vente|Billetterie|"
                    r"Programmation)\b", towns[0]):
                facts.add(towns[0])
        if not (named or hero):
            continue
        # Existing strict path: exact named festival, current dates and city
        # in a single visible block.
        if named:
            for match in CITY_PATTERN.finditer(raw):
                city = _name(match.group(1))
                if city and not re.search(
                        r"\b(?:Festival|France|Parisien|Vente|Billetterie)\b",
                        city):
                    facts.add(city)
        # Official edition hero: "4e édition · 23 & 24 avril 2027 · Aix-en-
        # Provence". The page separately names the festival. Never use a
        # locality preceding the edition date or a second, undated paragraph.
        if hero:
            pieces = re.split(r"[·•]", raw)
            for i, piece in enumerate(pieces[:-1]):
                if not re.search(
                        rf"(?<!\d){start.year}(?!\d)", piece):
                    continue
                for location in pieces[i + 1:i + 3]:
                    candidate = location.strip()
                    if (not re.fullmatch(
                            r"[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-–]+"
                            r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-–]+){0,3}",
                            candidate)
                            or re.search(r"\d", candidate)):
                        continue
                    city = _name(candidate)
                    if city and city not in ("France", "Festival",
                                             "Programmation", "Billetterie"):
                        facts.add(city)
    return next(iter(facts)) if len(facts) == 1 else None

def undated_future_year(row, today=None):
    """Only signed, explicitly undated *future* festival edition identities.

    Never infer a new year or municipality from the archived site alone.
    Called on already-published rows, not on arbitrary private candidates.
    """
    if (not isinstance(row, dict)
            or row.get("startDate") is not None
            or row.get("endDate") is not None
            or row.get("status") != "Dates à venir"
            or row.get("showOnMap") is True
            or row.get("lat") is not None or row.get("lon") is not None):
        return None
    slug, title = row.get("slug"), row.get("name")
    if not isinstance(slug, str) or not isinstance(title, str):
        return None
    match = re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*-(20[2-4][0-9])", slug)
    suffix = re.search(r"(?<![0-9])20[2-4][0-9]$", title)
    if match is None or suffix is None or suffix.group() != match.group(1):
        return None
    year = int(match.group(1))
    if today is not None:
        current = date.fromisoformat(today).year
        if not current < year <= current + 2:
            return None
    return year



class _VisibleEditionSections(VisibleParagraphs):
    """Isolate visible blocks of an edition hero within its own section.

    Official sites frequently use <div> for town/department stats alongside
    <p> for the next-edition headline. Merely inserting a space between divs
    merged two distinct fields into one unparseable 'town department' string.
    The additional separators apply only to this strict 4-field proof parser,
    not to the rest of the site's date or identity extractors.
    """
    SECTION = "\x1e"

    def handle_starttag(self, tag, attrs):
        if not self.hidden():
            if tag == "section":
                self.parts.append(self.SECTION)
            elif tag == "div":
                self.parts.append(self.SEP)
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.hidden():
            if tag == "section":
                self.parts.append(self.SECTION)
            elif tag == "div":
                self.parts.append(self.SEP)
        super().handle_endtag(tag)


def _section_undated_city(html, row, year, name):
    """Current-edition banner + festival genre + town + department, in one section.

    Stronger than a loose homepage contact address: the municipality and its
    département label must follow this edition's own explicit future banner
    inside ONE visible section. Government resolves the label independently.
    """
    parser = _VisibleEditionSections()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    if (not name.search(" ".join(fold(" ".join(parser.parts)).split()))
            and not _title_identifies_official_festival(html, name)):
        return None
    found = set()
    heading = re.compile(
        rf"\bedition(?:\s+[0-9]{{1,2}})?\s*(?:[·—–-]\s*)?"
        rf"(?:(?:ete|hiver|printemps|automne)\s+)?{year}\b")
    locality = re.compile(
        r"[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
        r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+){0,3}")
    for chunk in " ".join(parser.parts).split(parser.SECTION):
        parts = [p.strip() for p in chunk.split(VisibleParagraphs.SEP) if p.strip()]
        if not 4 <= len(parts) <= 40:
            continue
        for i in range(len(parts) - 3):
            # Keep edition, genre, town and department adjacent. HTML sites
            # sometimes wrap their 2027 hero and a 2026 photo recap in the
            # same outer section; that unrelated old year is NOT proof about
            # the current edition. However an old year inside the exact
            # four-element claim still vetoes the whole candidate.
            local = parts[i:i + 4]
            folded = " ".join(fold(" ".join(local)).split())
            years = set(re.findall(r"(?<!\d)20[2-4]\d(?!\d)", folded))
            if (years != {str(year)} or CANCEL.search(folded)
                    or any(explicit_ranges(folded, year))
                    or not heading.search(" ".join(fold(parts[i]).split()))):
                continue
            genre, raw_city, raw_dept = local[1:]
            if not re.search(r"\bfestival\b", fold(genre)):
                continue
            if not locality.fullmatch(raw_city) or not locality.fullmatch(raw_dept):
                continue
            # Reject an extra adjacent place-like field. For instance, a
            # misleading "Town A / Town B / Département" sequence must not
            # turn Town B into the department of Town A. This also protects
            # generic nested div grids without hardcoding French communes.
            if (i + 4 < len(parts)
                    and locality.fullmatch(parts[i + 4])):
                continue
            city, department = _name(raw_city), _name(raw_dept)
            if (not city or not department or
                    _normal(city) in {"france", "festival", "billetterie",
                                      "programmation", "prochainement"}):
                continue
            found.add((city, department))
    return next(iter(found)) if len(found) == 1 else None


def _city_visible_undated(html, row, year):
    """Same-block organizer claim: edition identity + future year + city.

    Dates are still unknown. 'Festival X 2026 at City Y' somewhere else on the
    website does not support placing its 2027 edition in that municipality.
    """
    tokens = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4][0-9]\b", "", fold(row.get("name", ""))))
    if len("".join(tokens)) < 8:
        return None
    name = re.compile(
        r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, tokens))
        + r"(?![a-z0-9])"
    )
    parser = VisibleParagraphs()
    try:
        parser.feed(html)
        parser.close()
    except (TypeError, ValueError, UnicodeError):
        return None
    cities = set()
    for raw in " ".join(parser.parts).split(VisibleParagraphs.SEP):
        if not 0 < len(raw) <= 1100:
            continue
        paragraph = " ".join(fold(raw).split())
        years = set(re.findall(r"(?<!\d)20[2-4]\d(?!\d)", paragraph))
        if (not name.search(paragraph) or years != {str(year)}
                or CANCEL.search(paragraph)
                or not re.search(
                    r"\b(?:edition|rendez[\W_]+vous|revient|retour)\b",
                    paragraph)
                or re.search(
                    r"\b(?:preparer?|preparation|projet|eventuel|"
                    r"incertain|peut[\W_]+etre|sous[\W_]+reserve|"
                    r"cagnotte|financement|tournee|tour)\b",
                    paragraph)
                or any(explicit_ranges(paragraph, year))):
            continue
        for matched in CITY_PATTERN.finditer(raw):
            city = _name(matched.group(1))
            if city and not re.search(
                    r"\b(?:Festival|France|Parisien|Vente|Billetterie)\b",
                    city):
                cities.add(city)
    section = _section_undated_city(html, row, year, name)
    if len(cities) > 1 or (cities and section and
                           _normal(next(iter(cities))) != _normal(section[0])):
        return None
    return section if section is not None else (
        next(iter(cities)) if len(cities) == 1 else None)


def eligible_undated(calendar, today):
    if not isinstance(calendar, dict) or not isinstance(calendar.get("festivals"), list):
        raise ValueError("Invalid signed catalogue")
    rows = []
    for item in calendar["festivals"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid signed row")
        if undated_future_year(item, today) is not None:
            rows.append(item)
    return rows


class _EditionTitle(HTMLParser):
    """Read only the actual first-party HTML title, never scripts or metadata."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inside = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.inside = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)


def _city_from_dated_title(html, row, *, description=None):
    """Exact signed edition + dates + commune in one first-party page title.

    Example (not a named-site rule):
    Festival X - 23 24 25 juillet 2027 - Commune (57)
    A loose footer, historic edition or unrelated location is insufficient.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if start is None or end is None or start.year != end.year or start.month != end.month:
        return None
    parsed = _EditionTitle()
    try:
        parsed.feed(html)
        parsed.close()
    except (TypeError, ValueError, UnicodeError):
        return None
    title = " ".join(" ".join(parsed.parts).split())
    if description is not None:
        title += " – " + description
    if not 10 <= len(title) <= 250:
        return None
    normalized = fold(title)
    brand = fold(re.sub(r"\b20[2-4]\d\b", "", row.get("name", ""))).strip()
    if len(brand.replace(" ", "")) < 8 or not re.search(
            r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, brand.split()))
            + r"(?![a-z0-9])", normalized):
        return None
    years = set(re.findall(r"(?<!\d)20[2-4]\d(?!\d)", normalized))
    if years != {str(start.year)}:
        return None
    months = ("janvier", "fevrier", "mars", "avril", "mai", "juin",
              "juillet", "aout", "septembre", "octobre", "novembre", "decembre")
    month = months[start.month - 1]
    match = re.search(
        r"((?:\b\d{1,2}\b\s+(?:(?:au|et)\s+)?){1,8})"
        + month + r"\s+" + str(start.year) + r"\b",
        normalized)
    if match is None:
        # A current edition title may put its year BEFORE the dates,
        # e.g. Festival X – Été 2027 · 19, 20 et 21 août à Commune (39).
        # Bind the exact identity/year, the complete date expression and
        # a named locality with a department code in ONE first-party title.
        # Require a second explicit locality statement in the visible body
        # of the SAME page, not an archive or an unrelated footer address.
        sequence = re.search(
            rf"\b{start.year}\b\s*[-–—|·:]\s*"
            r"(\d{1,2}(?:\s*(?:,|·|&|et|au|[-–—])\s*\d{1,2}){0,7})"
            r"\s+([A-Za-zÀ-ÿ]+)\s+à\s+"
            r"([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\- ]{1,80}?)"
            r"\s*\((\d{2,3}|2[AB])\)\s*$", title, re.I)
        if sequence is None or fold(sequence.group(2)) != month:
            return None
        days = [int(n) for n in re.findall(r"\d{1,2}", sequence.group(1))]
        expected = list(range(start.day, end.day + 1))
        if (days != expected and not (
                len(days) == 2 and days == [start.day, end.day]
                and re.fullmatch(r"\d{1,2}\s*(?:au|[-–—])\s*\d{1,2}",
                                 sequence.group(1), re.I))):
            return None
        city = _name(sequence.group(3).strip())
        if not city:
            return None
        visible = VisibleText()
        visible.feed(html)
        visible.close()
        words = " ".join(fold(" ".join(visible.parts)).split())
        # Visible dated locality: accept year before the range, or a
        # complete range followed by the edition year then the city.
        # Never join a city from an unrelated paragraph or another edition.
        city_words = r"\s+".join(map(re.escape, fold(city).split()))
        start_day, end_day = str(start.day), str(end.day)
        explicit_days = (rf"(?:{start_day}\s+(?:au\s+)?{end_day}|"
                         + r"\s+(?:et\s+)?".join(map(str, expected)) + r")")
        # Normalized visible text may retain punctuation from fold().
        words = " ".join(re.findall(r"[a-z0-9]+", words))
        if not (re.search(
                rf"\b{start.year}\s+{explicit_days}\s+{month}\s+a\s+{city_words}\b",
                words) or re.search(
                rf"\b{explicit_days}\s+{month}\s+{start.year}\s+(?:a\s+)?{city_words}\b",
                words)):
            return None
        if row.get("department") and str(row["department"]).upper() != sequence.group(4).upper():
            return None
        return city
    days = [int(n) for n in re.findall(r"\b\d{1,2}\b", match.group(1))]
    if not days or days[0] != start.day or days[-1] != end.day:
        return None
    tail = re.search(
        rf"\b{start.year}\b\s*[-–|·:]\s*"
        r"([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\- ]{1,80}?)"
        r"(?:\s*\(\d{2,3}\))?\s*$", title)
    if tail is None:
        return None
    city = _name(tail.group(1).strip())
    if not city or city in ("France", "Festival", "Programmation", "Billetterie"):
        return None
    return city




class _OfficialEditionDescription(HTMLParser):
    """Only head metadata; never read arbitrary scripts or body meta tags."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.descriptions = set()

    def handle_starttag(self, tag, attrs):
        if tag == "head":
            self.in_head = True
        elif tag == "body":
            self.in_head = False
        elif tag == "meta" and self.in_head:
            values = dict(attrs)
            if (values.get("property", "").lower() == "og:description"
                    or values.get("name", "").lower() == "description"):
                content = values.get("content")
                if isinstance(content, str) and 10 <= len(content) <= 200:
                    self.descriptions.add(" ".join(content.split()))

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False


def current_edition_description(html, row):
    """Split branded title + dated SEO description + matching visible locality.

    Metadata is never sufficient on its own. Require the actual HTML title to
    identify the signed festival, a unique season/year description and exact
    dates/locality repeated in ONE visible paragraph, including department.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if not start or not end or start.year != end.year or start.month != end.month:
        return None
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    identity = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(
        map(re.escape, words)) + r"(?![a-z0-9])")
    if not _title_identifies_official_festival(html, identity):
        return None
    meta = _OfficialEditionDescription()
    body = VisibleParagraphs()
    try:
        meta.feed(html)
        meta.close()
        body.feed(html)
        body.close()
    except (ValueError, TypeError, UnicodeError, AttributeError):
        return None
    if len(meta.descriptions) != 1:
        return None
    desc = next(iter(meta.descriptions))
    season = re.match(rf"^(ete|hiver|printemps|automne)\s+{start.year}\b", fold(desc))
    department = re.search(r"\((\d{2,3}|2[AB])\)\s*$", desc)
    if season is None or department is None:
        return None
    city = _city_from_dated_title(html, row, description=desc)
    if city is None:
        return None
    # Independently repeat the COMPLETE date span and printed department in
    # a single visible paragraph. A footer with an unrelated town is no proof.
    locality = re.compile(
        rf"(?<!\d){start.year}(?!\d)\s*(?:[·•:–—-]\s*)?(?:a\s+)?"
        + r"\s+".join(map(re.escape, fold(city).split()))
        + rf"\s*\({department.group(1).lower()}\)(?!\w)")
    for raw in " ".join(body.parts).split(VisibleParagraphs.SEP):
        if not 0 < len(raw) <= 1100:
            continue
        block = " ".join(fold(raw).split())
        if CANCEL.search(block) or not locality.search(block):
            continue
        ranges = {(a, b) for _, _, a, b in explicit_ranges(block, start.year)}
        if dominant_visible_range(ranges) == (start, end):
            return {"city": city, "season": season.group(1), "year": start.year}
    return None


def _current_edition_evergreen_commune(html, row):
    """Official dated homepage + explicit present-tense branded festival town.

    A current edition can be announced in a hero while the organizer describes
    the festival's permanent commune in its official overview. No inherited
    archive address is allowed: exact signed date and event identity must occur
    together near the top of this SAME first-party homepage, and the location
    sentence must independently name this same festival in present tense.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if start is None or end is None or start.year != end.year:
        return None
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    identity = re.compile(
        r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
        + r"(?![a-z0-9])")
    parser = VisibleParagraphs()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    blocks = [raw for raw in
              " ".join(parser.parts).split(VisibleParagraphs.SEP)
              if 0 < len(raw) <= 1100]
    # The event's branded hero must announce its OWN exact current interval.
    # Reject inconsistent 2027 ranges; a ticket-sale date is not event proof.
    date_blocks = []
    for i, raw in enumerate(blocks):
        folded = " ".join(fold(raw).split())
        ranges = {(a, b) for _, _, a, b in explicit_ranges(folded, start.year)}
        if not ranges:
            continue
        if CANCEL.search(folded) or dominant_visible_range(ranges) != (start, end):
            return None
        if (i < 6 and any(identity.search(" ".join(fold(x).split()))
                          for x in blocks[max(0, i - 2):i + 1])):
            date_blocks.append(i)
    if not date_blocks:
        return None
    # An old recap, organizer address, unrelated event or generic site
    # geography never qualifies. Require a current indicative festival
    # statement naming the exact brand and the town explicitly.
    facts = set()
    for raw in blocks:
        paragraph = " ".join(fold(raw).split())
        if (not identity.search(paragraph) or CANCEL.search(paragraph)
                or re.search(r"(?<!\d)20[2-4]\d(?!\d)", paragraph)
                or not re.search(
                    r"\b(?:se\s+deroule|aura\s+lieu|a\s+lieu)\s+a\b",
                    paragraph)):
            continue
        candidates = [city for match in CITY_PATTERN.finditer(raw)
                      if (city := _name(match.group(1))) is not None]
        if len(candidates) != 1:
            continue
        city = candidates[0]
        if _normal(city) not in {"france", "festival", "programmation",
                                 "billetterie", "prochainement"}:
            facts.add(city)
    return next(iter(facts)) if len(facts) == 1 else None



def _city_from_official_title_plus_named_current_dates(html, row):
    """A title identifying a festival's town plus a named current-date claim.

    Some official festival homepages use a site-wide SEO title saying that
    the festival takes place in Town (département), while their visible
    announcement identifies the next edition and exact dates. Neither the
    title alone nor an archive's dates can authorize the location.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if start is None or end is None or start.year != end.year:
        return None
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    identity = re.compile(
        r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
        + r"(?![a-z0-9])")
    title = _EditionTitle()
    parser = VisibleParagraphs()
    try:
        title.feed(html)
        title.close()
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    raw_title = " ".join(" ".join(title.parts).split())
    if (not 20 <= len(raw_title) <= 250
            or re.search(r"\bfestivals?\b", fold(raw_title)) is None
            or re.search(r"(?<!\d)20[2-4]\d(?!\d)", raw_title)):
        return None
    cities = set()
    for m in re.finditer(
            r"\bà\s+([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
            r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+){0,3})"
            r"\s*\((\d{2,3}|2[AB])(?:-[^)]{1,48})?\)", raw_title):
        city = _name(m.group(1))
        code = m.group(2)
        if city and row.get("department") in (None, "", code):
            cities.add(city)
    if len(cities) != 1:
        return None
    found = False
    for raw in " ".join(parser.parts).split(VisibleParagraphs.SEP):
        if not 0 < len(raw) <= 1100:
            continue
        paragraph = " ".join(fold(raw).split())
        if not identity.search(paragraph):
            continue
        if (CANCEL.search(paragraph) or
                {int(x) for x in re.findall(r"(?<!\d)20[2-4]\d(?!\d)",
                                              paragraph)} != {start.year}):
            continue
        ranges = {(a, b) for _, _, a, b in
                  explicit_ranges(paragraph, start.year)}
        if ranges and dominant_visible_range(ranges) != (start, end):
            return None
        if dominant_visible_range(ranges) == (start, end):
            found = True
    return next(iter(cities)) if found else None


class _VisibleOfficialImageAlts(VisibleText):
    """Read only visible alt attributes; never load image URLs or other hosts."""
    def __init__(self):
        super().__init__()
        self.alts = []

    def handle_starttag(self, tag, attrs):
        if tag == "img" and not self.hidden() and len(self.alts) < 40:
            attributes = dict(attrs)
            style = fold(attributes.get("style") or "")
            if (not any(k in attributes for k in ("hidden",))
                    and attributes.get("aria-hidden") != "true"
                    and not re.search(
                        r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                        style)):
                alt = attributes.get("alt")
                if isinstance(alt, str) and 12 <= len(alt) <= 220:
                    self.alts.append(alt)
        super().handle_starttag(tag, attrs)


def _city_from_current_edition_image_alt(html, row):
    """An explicit exact-year, exact-date and single-town image description.

    First-party editors may use their current edition's main banner image
    with a complete textual alt while the homepage SEO title gives only an
    adjacent city. Never infer a town from an image file or a previous edition.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if (start is None or end is None or start.year != end.year
            or start.month != end.month):
        return None
    words = re.findall(
        r"[a-z0-9]+",
        re.sub(r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    name = re.compile(
        r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
        + r"(?![a-z0-9])")
    parser = _VisibleOfficialImageAlts()
    try:
        parser.feed(html)
        parser.close()
    except (TypeError, ValueError, UnicodeError):
        return None
    date_location = re.compile(
        r"\b(?:le|les)\s+"
        r"(?P<days>[0-3]?\d(?:\s*(?:[,/&–—-]|\bet\b|\bau\b|\band\b)"
        r"\s*[0-3]?\d){0,6})"
        r"\s+(?P<month>[A-Za-zÀ-ÿ]+)\s+à\s+"
        r"(?P<city>[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\- ]{1,75}?)"
        r"(?:\s*\((?P<dep>\d{2,3}|2[AB])\))?\s*$",
        re.IGNORECASE)
    towns = set()
    for alt in parser.alts:
        if not name.search(fold(alt)) or CANCEL.search(fold(alt)):
            continue
        years = re.findall(r"(?<!\d)20[2-4]\d(?!\d)", alt)
        if set(years) != {str(start.year)}:
            continue
        matched = date_location.search(alt)
        if matched is None:
            continue
        month = OFFICIAL_MONTHS.get(fold(matched.group("month")))
        days = [int(x) for x in re.findall(
            r"\b\d{1,2}\b", matched.group("days"))]
        if (month != start.month or not days
                or days[0] != start.day or days[-1] != end.day
                or (len(days) > 1 and
                    "au" not in fold(matched.group("days"))
                    and days != list(range(start.day, end.day + 1)))):
            continue
        city = _name(matched.group("city").strip())
        department = matched.group("dep")
        if (not city or
                row.get("department") not in (None, "", department)
                and department is not None):
            continue
        towns.add(city)
    return next(iter(towns)) if len(towns) == 1 else None


def _signed_tourism_current_postal_city(html, row):
    """Only an edition-dated postal commune beside a signed tourism event.

    Tourism providers often print the one-day teaser and a two-day schedule
    separately. Reprove the exact visible full current-edition dates first;
    never use the old archive's city, venue, department, or coordinates.
    A city here is only a proof candidate: the real publisher independently
    re-fetches the signed page and verifies the unique commune via the fixed
    government API before using a *commune-centre* map marker.
    """
    if (not isinstance(row, dict) or not isinstance(html, str)
            or row.get("sourceConfidence") !=
                "Office de tourisme historiquement signé + relecture Publisher"
            or row.get("source") != row.get("officialSite")
            or safe_public_url(row.get("officialSite")) is None):
        return None
    start = iso_day(row.get("startDate"))
    end = iso_day(row.get("endDate"))
    name = row.get("name")
    if (start is None or end is None or start.year != end.year
            or not isinstance(name, str)
            or not name.endswith(" " + str(start.year))
            or (end - start).days > 7):
        return None
    base = name[:-(len(str(start.year)) + 1)].strip()
    if len(_normal(base)) < 8:
        return None
    # The identical independent admission proof must be current on the
    # *live* tourist page. A JSON-LD or HTML contradiction remains a veto.
    from grossesondes_signed_institutional_renewal import current_edition_dates
    if current_edition_dates(html, {"name": base}, start.year) != (start, end):
        return None
    from grossesondes_institutional_edition import VisibleInstitutionHeadings
    parser = VisibleInstitutionHeadings()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    titles = [i for i, title in enumerate(parser.headings)
              if _normal(title) == _normal(base)]
    if len(titles) != 1:
        return None
    i = titles[0]
    begin = parser.heading_starts[i]
    end_offset = (parser.heading_starts[i + 1]
                  if i + 1 < len(parser.headings) else len(parser.parts))
    # Only the bounded event introduction, not the footer, other events, or
    # an unrelated geolocation widget on the same 100 kB tourist page.
    intro = " ".join(" ".join(parser.parts[begin:end_offset]).split())[:500]
    date_label = re.search(r"\b" + str(start.year) + r"\b", intro)
    if date_label is None:
        return None
    postcodes = []
    postal = re.compile(
        r"(?<!\d)(?:0[1-9]|[1-9][0-9])\d{3}\s+"
        # Each uppercase word must contain >=2 letters. A following
        # paragraph beginning 'Programmation' must not append a stray 'P'.
        r"([A-ZÀ-ÖØ-Þ]{2,}(?:[ '-][A-ZÀ-ÖØ-Þ]{2,}){0,5})")
    for match in postal.finditer(intro):
        # The postal town must describe THIS visible dated event, not a
        # neighbouring venue card or a historical office address.
        if not 0 <= match.start() - date_label.start() <= 200:
            continue
        town = re.sub(r"\s+", " ", match.group(1)).strip(" -'’")
        if not 3 <= len(town) <= 65 or not re.search(r"[A-ZÀ-ÖØ-Þ]{3}", town):
            continue
        postcodes.append(town.title())
    if len({_normal(city) for city in postcodes}) != 1:
        return None
    return postcodes[0]


def _city_from_adjacent_countdown_hero(html, row):
    """Exact dated hero + separate locality + named current-edition countdown.

    A CMS may split its announcement into two headings and a following
    paragraph. Bind all three adjacent visible blocks, not distant footer
    or historic venue text. The town may be printed in lowercase; the
    independent national commune resolver establishes its canonical name.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if start is None or end is None or start.year != end.year:
        return None
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    identity = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
                          + r"(?![a-z0-9])")

    class MainParagraphs(VisibleParagraphs):
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer", "aside"):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)

    parser = MainParagraphs()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    blocks = [" ".join(raw.split()) for raw in
              " ".join(parser.parts).split(VisibleParagraphs.SEP) if raw.strip()]
    facts = {}
    for i, raw in enumerate(blocks[:-1]):
        if not 8 <= len(raw) <= 140:
            continue
        printed = fold(raw)
        ranges = list(explicit_ranges(printed, start.year))
        if len(ranges) != 1:
            continue
        a, b, first, last = ranges[0]
        if (first, last) != (start, end) or (printed[:a] + printed[b:]).strip(" :;.,-"):
            continue
        # The next block must be only the place, not "à partir de",
        # a ticket seller, a full address or multiple destinations.
        place = re.fullmatch(r"à\s+([A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’\- ]{1,79})",
                             blocks[i + 1], re.I)
        if place is None:
            continue
        city = " ".join(place.group(1).split())
        if re.search(r"\b(?:et|ou|partir|confirmer|venir|proximite|france|festival|"
                     r"billetterie|programme|salle|site|definir)\b", fold(city)):
            continue
        # Nearby exact locality/date duplicates can veto a different
        # place. Only the leading hero may affirm the named countdown.
        facts.setdefault(_normal(city), city)
        if i >= 8 or i + 2 >= len(blocks):
            continue
        next_block = fold(blocks[i + 2])
        if (identity.search(next_block)
                and re.search(r"\b(?:revient|commence|debute|demarre)\s+dans\s*[:!]?\s*$",
                              next_block)
                and not CANCEL.search(next_block)):
            facts[_normal(city)] = city
            # Explicitly announced different edition intervals in the
            # same body remain conflicts; contained programme days don't.
            visible = " ".join(fold(x) for x in blocks)
            intervals = {(d1, d2) for _, _, d1, d2 in explicit_ranges(visible, start.year)}
            if dominant_visible_range(intervals) != (start, end) or CANCEL.search(visible):
                return None
            # Keep looking for another printed locality, including duplicate hero.
            break
    else:
        return None
    # Recheck all repeated exact date/place pairs, not just the first hero.
    for i, raw in enumerate(blocks[:-1]):
        ranges = list(explicit_ranges(fold(raw), start.year))
        if len(ranges) != 1 or ranges[0][2:] != (start, end):
            continue
        a, b, _, _ = ranges[0]
        if (fold(raw)[:a] + fold(raw)[b:]).strip(" :;.,-"):
            continue
        match = re.fullmatch(r"à\s+([A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’\- ]{1,79})",
                             blocks[i + 1], re.I)
        if match is not None and _normal(match.group(1)) not in facts:
            return None
    if len(facts) != 1:
        return None
    city = next(iter(facts.values()))
    return city[:1].upper() + city[1:]


def _city_from_multivenue_edition(html, row):
    """Exact official event heading + current dated multi-venue town statement.

    A festival may use its short brand in a programme paragraph but the full
    title (including subtitle) in the sole visible h1. Never select one of
    several venues as the festival's location, or infer a town from an address.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if not start or not end or start.year != end.year:
        return None
    brand = re.sub(r"\s+20[2-4]\d$", "", row.get("name", "")).strip()
    short = re.split(r"\s*:\s*|\s+[–—]\s+", brand, maxsplit=1)[0]
    if len(_normal(short)) < 8 or not re.search(r"\bfestival\b", fold(short)):
        return None

    class EditionBody(VisibleParagraphs):
        def __init__(self):
            super().__init__()
            self.headings = []
            self.heading = None

        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer", "aside"):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)
            if tag == "h1" and not self.hidden():
                self.heading = []

        def handle_data(self, data):
            super().handle_data(data)
            if self.heading is not None and not self.hidden():
                self.heading.append(data)

        def handle_endtag(self, tag):
            if tag == "h1" and self.heading is not None and not self.hidden():
                self.headings.append(" ".join(self.heading))
                self.heading = None
            super().handle_endtag(tag)

    parser = EditionBody()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    headings = [_normal(re.sub(r"\s+20[2-4]\d$", "", x.strip()))
                for x in parser.headings]
    if headings != [_normal(brand)]:
        return None
    # Match the exact short or complete festival brand, then an affirmative
    # multi-venue statement. The city is delimited by a purpose clause.
    identity = r"[\W_]+".join(map(re.escape, re.findall(r"[a-z0-9]+", fold(short))))
    pattern = re.compile(
        r"(?<![a-z0-9])" + identity +
        r"\s+(?:investit|investira|occupe|occupera)\s+"
        r"(?:[2-9]|[1-9]\d|plusieurs|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)"
        r"\s+salles\s+de\s+la\s+ville\s+de\s+"
        r"([a-z][a-z'’\-]*(?:\s+[a-z][a-z'’\-]*){0,3}?)"
        r"\s+(?:pour|afin de)\b")
    facts = {}
    blocks = [raw.strip() for raw in " ".join(parser.parts).split(parser.SEP) if raw.strip()]
    visible = " ".join(fold(raw) for raw in blocks)
    if CANCEL.search(visible):
        return None
    for raw in blocks:
        paragraph = " ".join(fold(raw).split())
        matches = list(pattern.finditer(paragraph))
        if not matches:
            continue
        ranges = {(a, b) for _, _, a, b in explicit_ranges(paragraph, start.year)}
        years = set(re.findall(r"(?<!\d)20[2-4]\d(?!\d)", paragraph))
        if years != {str(start.year)} or dominant_visible_range(ranges) != (start, end):
            return None
        for match in matches:
            city = match.group(1).strip()
            if re.search(r"\b(?:et|ou|vers|proche|plusieurs|france|festival|confirmer)\b", city):
                return None
            facts[_normal(city)] = city[:1].upper() + city[1:]
    return next(iter(facts.values())) if len(facts) == 1 else None


def _city_from_dated_named_venue_hero(html, row):
    """Current branded date hero immediately followed by a venue and town.

    A bounded visible introduction, not a footer/contact address or a
    historical programme. Only the commune is returned, never venue GPS.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if not start or not end or start.year != end.year:
        return None
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    identity = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
                          + r"(?![a-z0-9])")
    class HeroBody(VisibleParagraphs):
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer", "aside"):
                attrs = list(attrs) + [("hidden", None)]
            # A CMS heading can print the exact date and venue on two
            # lines of the same h3. Preserve this explicit line boundary
            # only within a visible heading, not arbitrary body prose.
            if (tag == "br" and not self.hidden()
                    and any(name in ("h1", "h2", "h3", "h4")
                            for name, _ in self.stack)):
                attributes = dict(attrs)
                if ("hidden" not in attributes
                        and attributes.get("aria-hidden") != "true"
                        and not re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                                          fold(attributes.get("style") or ""))):
                    self.parts.append(self.SEP)
            super().handle_starttag(tag, attrs)
    parser = HeroBody()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    blocks = [" ".join(x.split()) for x in " ".join(parser.parts).split(parser.SEP)
              if x.strip()]
    visible = " ".join(fold(x) for x in blocks)
    if CANCEL.search(visible):
        return None
    intervals = {(a, b) for _, _, a, b in explicit_ranges(visible, start.year)}
    if dominant_visible_range(intervals) != (start, end):
        return None
    venue_pattern = re.compile(
        r"(?i)^(?:palais|salle|halle|parc|theatre|zenith|arena|espace|stade)"
        r"\s+[\w'’ -]{2,75}?\s+(?:de|du|a|à)\s+"
        r"([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
        r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+){0,3})"
        r"\s*[-–—·,]\s*france\s*$")
    cities = {}
    for i, block in enumerate(blocks[:-1]):
        printed = fold(block)
        ranges = list(explicit_ranges(printed, start.year))
        if len(ranges) != 1 or ranges[0][2:] != (start, end):
            continue
        a, b, _, _ = ranges[0]
        if (printed[:a] + printed[b:]).strip(" :;.,-"):
            continue
        match = venue_pattern.fullmatch(blocks[i + 1])
        if not match:
            continue
        city = _name(match.group(1))
        if not city or re.search(r"\b(?:et|ou|france|festival|confirmer)\b", fold(city)):
            return None
        cities[_normal(city)] = city
    if len(cities) != 1:
        return None
    # The affirmative date/place pair must occur in the first visible
    # blocks immediately after an explicit festival brand.
    for i in range(1, min(8, len(blocks) - 1)):
        if not identity.search(fold(blocks[i - 1])):
            continue
        if set(re.findall(r"\b20[2-4]\d\b", blocks[i - 1])) - {str(start.year)}:
            continue
        printed = fold(blocks[i])
        ranges = list(explicit_ranges(printed, start.year))
        if len(ranges) != 1 or ranges[0][2:] != (start, end):
            continue
        a, b, _, _ = ranges[0]
        if (printed[:a] + printed[b:]).strip(" :;.,-"):
            continue
        match = venue_pattern.fullmatch(blocks[i + 1])
        if match and _normal(match.group(1)) in cities:
            return cities[_normal(match.group(1))]
    return None


def _city_from_branded_title_and_return_announcement(html, row):
    """Bounded first-party title naming the brand and town, plus exact return.

    The official site may advertise its permanent festival identity in the
    document title without a department code, and announce the new edition
    in a sentence following a historical recap. Only an explicit named
    return on the signed dates can nominate the title's commune. This is
    never evidence of a venue, postcode, or unchanged historical address.
    """
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if not start or not end or start.year != end.year:
        return None
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return None
    identity = r"[\W_]+".join(map(re.escape, words))
    # Restrict to one actual document head title. SVG and body titles
    # are not the site's brand. No generic or historical SEO metadata.
    class HeadTitle(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.in_head = False
            self.inside = False
            self.titles = []
        def handle_starttag(self, tag, attrs):
            if tag == "head":
                self.in_head = True
            if tag == "title" and self.in_head:
                self.titles.append([])
                self.inside = True
        def handle_endtag(self, tag):
            if tag == "title":
                self.inside = False
            if tag == "head":
                self.in_head = False
                self.inside = False
        def handle_data(self, data):
            if self.inside:
                self.titles[-1].append(data)

    class MainBody(VisibleParagraphs):
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer", "aside", "header"):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)

    title, body = HeadTitle(), MainBody()
    try:
        title.feed(html)
        title.close()
        body.feed(html)
        body.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    if len(title.titles) != 1:
        return None
    raw_title = " ".join(" ".join(title.titles[0]).split())
    if not 15 <= len(raw_title) <= 180:
        return None
    # Explicit brand | Festival [musical descriptor] à Commune.
    # Require exactly one town, no date, generic footer or promotion.
    head = re.fullmatch(
        identity + r"\s*[·|–—-]\s*festival(?:\s+(?:metal|rock|punk|hardcore|musical|de musique|hard rock)){0,3}\s+a\s+(.+)",
        fold(raw_title))
    if head is None:
        return None
    city_match = re.search(
        r"\bà\s+([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
        r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+){0,3})$",
        raw_title)
    if city_match is None:
        return None
    city = _name(city_match.group(1))
    if not city or re.search(r"\b(?:france|festival|et|ou|confirmer)\b", fold(city)):
        return None

    blocks = [raw.strip() for raw in " ".join(body.parts).split(body.SEP)
              if raw.strip()]
    # The return is an affirmative full sentence, not an afterparty,
    # promotional concert, teaser, or year inferred from another sentence.
    # An old recap in the same paragraph is deliberately not reused.
    found = False
    for raw in blocks:
        if len(raw) > 1600:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", raw):
            paragraph = " ".join(fold(sentence).split())
            if CANCEL.search(paragraph):
                return None
            if not re.match(r"^(?:(?:le|la|les)\s+)?" + identity +
                            r"\s+(?:revient|est de retour)\s+(?:le|les|du)\s+",
                            paragraph):
                continue
            if (re.search(r"\b(?:concert|annonce|devoilement|billetterie|"
                          r"soiree|tournee|prevente|incertain|peut[\W_]+etre)\b", paragraph)
                    or set(re.findall(r"(?<!\d)20[2-4]\d(?!\d)", paragraph))
                       != {str(start.year)}
                    or not re.search(r"\bedition\b", paragraph)):
                return None
            ranges = {(a, b) for _, _, a, b in explicit_ranges(paragraph, start.year)}
            if dominant_visible_range(ranges) != (start, end):
                return None
            # A different explicit place in this sentence must not be
            # overwritten by the site title. Let the existing extractor
            # verify the stronger current-year location instead.
            if re.search(r"\b(?:a|au|aux|dans)\s+", paragraph):
                return None
            found = True
    return city if found else None



def _city_from_dated_return_and_practical_venue(html, row):
    """Two explicit current-edition location claims on the signed detail page.

    Require the named return sentence and a separately labelled practical
    date + venue/town block to agree. No inherited venue or coordinates.
    The existing Publisher must still resolve the unique commune nationally.
    """
    from grossesondes_counted_biography_roster import BioBlocks, WEEKDAYS
    from grossesondes_linked_edition_detail import detail_periods
    from grossesondes_linked_edition_leads import base_name, normalized, same_brand
    from grossesondes_visible_artist_cards import Parser
    from grossesondes_structured_edition import no_same_edition_jsonld_contradiction
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    try:
        start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
        site = urlsplit(row["officialSite"])
        brand = base_name(row["name"])
        if (not start or not end or start.year != end.year
                or start.month != end.month or (end-start).days != 1
                or site.scheme != "https" or not site.path.strip("/")
                or len(brand.replace(" ", "")) < 8):
            return None
        parser = Parser()
        parser.feed(html)
        parser.close()
        if dominant_visible_range(detail_periods(
                list(parser.root.walk()), start.year) or set()) != (start,end):
            return None
        if not no_same_edition_jsonld_contradiction(html, row["name"], start, end):
            return None
        body = BioBlocks()
        body.feed(html)
        body.close()
        headings = [" ".join(lines) for tag, lines in body.blocks if tag == "h1"]
        if (len(headings) != 1 or not same_brand(headings[0], brand)
                or set(re.findall(r"\b20[2-4]\d\b", headings[0])) != {str(start.year)}
                or CANCEL.search(fold(headings[0]))):
            return None
        tail = normalized(headings[0])[len(brand):]
        if re.search(r"\b(?:warm up|warmup|after party|afterparty|off festival|"
                     r"billetterie|tournee)\b", tail):
            return None
        weekday = "|".join(WEEKDAYS)
        month = "|".join(OFFICIAL_MONTHS)
        date_text = (r"(?P<w1>"+weekday+r")\s+(?P<d1>\d{1,2})"
                     r"\s+(?:et|&|[+])\s+(?P<w2>"+weekday+r")\s+"
                     r"(?P<d2>\d{1,2})\s+(?P<m>"+month+r")\s+(?P<y>20[2-4]\d)")
        def correct(match):
            return (int(match["y"]) == start.year
                    and OFFICIAL_MONTHS[match["m"]] == start.month
                    and int(match["d1"]) == start.day and int(match["d2"]) == end.day
                    and match["w1"] == WEEKDAYS[start.weekday()]
                    and match["w2"] == WEEKDAYS[end.weekday()])
        city_word = r"[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
        city_text = city_word+r"(?:\s+"+city_word+r"){0,3}"
        # Preserve the displayed capitalization of the candidate town.
        intro = re.compile(
            r"^(?:Le |La |Les |L['’])?"+r"[\W_]+".join(map(re.escape,brand.split()))
            +r"\s+(?:revient|est de retour)\s+(?:(?:aux|au|à la)\s+|à l['’]\s*)"
            +r"(?P<venue>[\w'’ -]{2,80}?)\s+(?:de|d['’])\s*"
            +r"(?P<city>"+city_text+r")\s+les\s+",
            re.I)
        returns, practical = {}, {}
        active = False
        for tag, lines in body.blocks:
            text = " ".join(lines)
            if tag.startswith("h"):
                if CANCEL.search(fold(text)):
                    return None
                active = bool(re.fullmatch(
                    r"(?:infos?|informations?)\s+pratiques(?:\s+"+
                    re.escape(brand)+r"\s+"+str(start.year)+r")?",
                    normalized(text)))
                continue
            if tag != "p":
                continue
            hit = intro.match(text)
            if hit:
                period = re.match(date_text+r"(?!\d)", fold(text[hit.end():]))
                if (not period or not correct(period) or CANCEL.search(fold(text))
                        or not re.search(r"\bedition\b",fold(text))):
                    return None
                city = _name(hit["city"])
                venue = normalized(hit["venue"])
                if not city or not venue:
                    return None
                returns[(venue,_normal(city))] = city
            if not active or len(lines)<2:
                continue
            period = re.fullmatch(date_text,fold(lines[0]))
            if not period:
                continue
            if not correct(period) or CANCEL.search(fold(text)):
                return None
            place = re.fullmatch(
                r"(?P<venue>[\w'’ -]{2,85}?)\s+[–—-]\s+"
                r"(?P<city>"+city_text+r")(?:\s*\([^()]{2,50}\))?",lines[1])
            if not place:
                continue
            city = _name(place["city"])
            venue = re.sub(r"^(?:le|la|les|l)\s+", "", normalized(place["venue"]))
            if not city or not venue:
                return None
            practical[(venue,_normal(city))] = city
        if len(returns)!=1 or len(practical)!=1 or set(returns)!=set(practical):
            return None
        return next(iter(practical.values()))
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        return None


def _dated_department_claims(html, row):
    """Retain a printed department with an exact, branded edition location.

    The label is not a department code or coordinates. It only constrains
    the existing independent government lookup. Never take it from an
    undated contact address, previous edition, or arbitrary nearby text.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return []
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if not start or not end or start.year != end.year:
        return []
    words = re.findall(r"[a-z0-9]+", re.sub(
        r"\b20[2-4]\d\b", "", fold(row.get("name", ""))))
    if len("".join(words)) < 8:
        return []
    brand = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words))
                       + r"(?![a-z0-9])")

    class Blocks(VisibleParagraphs):
        PARAGRAPHS = VisibleParagraphs.PARAGRAPHS | {"div", "section", "article"}
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "aside"):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)

    parser = Blocks()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return []
    blocks = [" ".join(x.split()) for x in
              " ".join(parser.parts).split(parser.SEP) if x.strip()]
    locality = r"[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]*(?:\s+[A-Za-zÀ-ÖØ-öø-ÿ'’\-]+){0,5}"
    place = re.compile(r"(?P<city>" + locality + r")\s*,\s*"
                       r"(?:France\s*,\s*)?(?P<department>" + locality + r")")
    facts = {}
    for i, block in enumerate(blocks):
        if not 8 <= len(block) <= 250:
            continue
        printed = fold(block)
        if (CANCEL.search(printed) or
                set(re.findall(r"\b20[2-4]\d\b", printed)) != {str(start.year)}):
            continue
        ranges = list(explicit_ranges(printed, start.year))
        if len(ranges) != 1 or ranges[0][2:] != (start, end):
            continue
        # The exact date must either be in the branded block or immediately
        # follow the named current edition / present-tense festival statement.
        before, after = block[:ranges[0][0]].strip(), block[ranges[0][1]:].strip()
        named = brand.search(fold(before)) is not None
        previous = blocks[i-1] if i else ""
        preceding_brand = (brand.search(fold(previous)) is not None
                           and not CANCEL.search(fold(previous))
                           and (set(re.findall(r"\b20[2-4]\d\b", previous)) == {str(start.year)}
                                or re.search(r"\b(?:se\s+deroule|aura\s+lieu|a\s+lieu)\b",
                                             fold(previous))))
        if after.startswith(("·", "•", "–", "—", "|")) and (named or preceding_brand):
            match = place.fullmatch(after[1:].strip())
        elif not after and named and i + 1 < len(blocks):
            match = place.fullmatch(blocks[i+1])
        else:
            continue
        if not match:
            continue
        city, label = match.group("city"), match.group("department")
        if (_normal(label) in {"france", "festival", "programmation", "billetterie"}
                or re.search(r"\b(?:et|ou|festival|annule|reporte)\b", fold(city + " " + label))):
            continue
        facts[(_normal(city), _normal(label))] = (city, label)
    return list(facts.values())


def exact_edition_city(html, row):
    """One city of one 2027 edition, or nothing. Never infer from old years."""
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    start = iso_day(row.get("startDate"))
    undated_year = undated_future_year(row)
    if start is None and undated_year is None:
        return None
    if start is not None and start.year not in range(2026, 2050):
        return None
    if undated_year is not None:
        clue = _city_visible_undated(html, row, undated_year)
        city = clue[0] if isinstance(clue, tuple) else clue
        if not city or (row.get("city")
                        and _normal(city) != _normal(row["city"])):
            return None
        proof = {"slug": row["slug"], "city": city, "source": row["officialSite"]}
        if isinstance(clue, tuple):
            proof["departmentLabel"] = clue[1]
        return proof
    structured = _city_jsonld(html, row)
    if structured is False:
        return None
    visible = _city_visible(html, row)
    title = _city_from_dated_title(html, row) if start is not None else None
    evergreen = _current_edition_evergreen_commune(html, row)
    countdown_place = _city_from_adjacent_countdown_hero(html, row)
    multivenue_place = _city_from_multivenue_edition(html, row)
    named_venue_hero = _city_from_dated_named_venue_hero(html, row)
    title_place = _city_from_official_title_plus_named_current_dates(html, row)
    branded_return_place = _city_from_branded_title_and_return_announcement(html, row)
    repeated_venue_place = _city_from_dated_return_and_practical_venue(html, row)
    image_alt_place = _city_from_current_edition_image_alt(html, row)
    tourism_place = _signed_tourism_current_postal_city(html, row)
    description = current_edition_description(html, row)
    description_city = description['city'] if description else None
    evidence = [c for c in (structured, visible, title, evergreen, countdown_place, multivenue_place, named_venue_hero, title_place,
                            image_alt_place, tourism_place, description_city, branded_return_place, repeated_venue_place) if c is not None]
    if len({_normal(c) for c in evidence}) > 1:
        return None
    city = (structured or visible or title or evergreen or countdown_place or multivenue_place or title_place
            or named_venue_hero or image_alt_place or tourism_place or description_city or branded_return_place
            or repeated_venue_place)
    if not city or (row.get("city") and _normal(city) != _normal(row["city"])):
        return None
    proof = {"slug": row["slug"], "city": city, "source": row["officialSite"]}
    departments = _dated_department_claims(html, row)
    if any(_normal(name) != _normal(city) for name, _ in departments) or len(departments) > 1:
        return None
    if departments:
        proof["departmentLabel"] = departments[0][1]
    return proof


def official_city_links(home_html, homepage, edition_year=None):
    """Select only same-host current-edition news + access pages.

    Link text is NOT trusted as evidence, merely a bounded discovery hint.
    """
    if (safe_public_url(homepage) is None or not isinstance(home_html, str)
            or not 0 < len(home_html) <= 650_000
            or (edition_year is not None
                and (type(edition_year) is not int
                     or not 2026 <= edition_year <= 2049))):
        return []
    parser = _VisibleOrganizerLinks()
    try:
        parser.feed(home_html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return []
    host = urlsplit(homepage).hostname
    selected = {}
    for href, label in parser.links[:250]:
        if not isinstance(href, str) or not 1 <= len(href) <= 900:
            continue
        try:
            candidate = urljoin(homepage, href)
            parts = urlsplit(candidate)
            decoded = unquote(parts.path)
            url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if (parts.hostname != host or parts.query
                    or not decoded.startswith("/")
                    or any(p in (".", "..") for p in decoded.split("/"))
                    or re.search(r"%(?:2f|5c|2e|00)", parts.path, re.I)
                    or safe_public_url(url) is None or url == homepage):
                continue
            target = decoded.replace("-", " ").replace("_", " ")
            text = f"{target} {label}"
            if (EXCLUDE.search(target) or not CURRENT.search(text)
                    or (edition_year is not None
                        and str(edition_year) not in text)):
                continue
            selected[url] = 0 if re.search(r"\b20[2-4]\d\b", text) else 1
        except (ValueError, TypeError, UnicodeError):
            continue
    if edition_year is None:
        for i, url in enumerate(official_access_links(home_html, homepage)):
            selected.setdefault(url, 3 + i)
    ranked = sorted(selected, key=lambda url: (selected[url], len(url), url))
    chosen = ranked[:MAX_INTERNAL_PAGES]
    if edition_year is None and chosen:
        # Several 2027 marketing links can use BOTH bounded slots before
        # visiting the official NEWS INDEX with the exact dated article.
        # Reserve one of the SAME two slots for an already-validated,
        # SAME-HOST news index. No candidate/private URL may choose a host.
        news = next(
            (u for u in ranked if re.search(
                r"(?:/|^)(?:actu|news|actualite|nouveaute|articles)[a-z-]*(?:/|$)",
                unquote(urlsplit(u).path).casefold())),
            None)
        if news is not None and news not in chosen:
            chosen[-1] = news
    return chosen


def exact_city_from_official_site(row, fetcher=fetch_public_html):
    """Bounded current-edition proof across same-host home, index, and news.

    At most 1 homepage + 2 first-level pages + 2 edition-year news items.
    Every network URL is discovered again from fetched first-party HTML,
    checked with safe_public_url, DNS-pinned TLS and same-host restrictions.
    All *claims* must identify the current event and agree on one commune.
    """
    # Reviewed ticket routes are NOT first-party domains. Revalidate the
    # exact signed pair under its own transport; never crawl platform links
    # or fall back to a lone ticket claim if the reviewed route is invalid.
    if row.get("slug") in REVIEWED_TICKET_PAIRS:
        pair_fetch = checked_curated_fetch if fetcher is fetch_public_html else fetcher
        return reviewed_pair_city(row, fetch=pair_fetch)
    home = row.get("officialSite")
    if safe_public_url(home) is None:
        return None
    start = iso_day(row.get("startDate"))
    target_year = start.year if start is not None else undated_future_year(row)
    if target_year is None:
        return None
    body = fetcher(home)
    facts = []
    department_claims = _dated_department_claims(body, row)
    claim = exact_edition_city(body, row)
    if claim is not None:
        facts.append(claim)
    visited = {home}
    news_indexes = []
    for url in official_city_links(body, home):
        if url in visited:
            continue
        visited.add(url)
        try:
            page = fetcher(url)
        except (OSError, ValueError, TimeoutError, UnicodeError):
            continue
        department_claims.extend(_dated_department_claims(page, row))
        claim = exact_edition_city(page, row)
        if claim is not None:
            facts.append(claim)
        path = unquote(urlsplit(url).path).casefold()
        if re.search(r"(?:actu|news|nouveaute|articles)", path):
            news_indexes.append((url, page))
    further = []
    for index_url, index_page in news_indexes:
        for linked in official_city_links(index_page, index_url, edition_year=target_year):
            if linked not in visited and linked not in further:
                further.append(linked)
            if len(further) >= MAX_NESTED_NEWS_PAGES:
                break
        if len(further) >= MAX_NESTED_NEWS_PAGES:
            break
    for url in further:
        visited.add(url)
        try:
            page = fetcher(url)
            department_claims.extend(_dated_department_claims(page, row))
            claim = exact_edition_city(page, row)
        except (OSError, ValueError, TimeoutError, UnicodeError):
            continue
        if claim is not None:
            facts.append(claim)
    if not facts or any(
            _normal(x["city"]) != _normal(facts[0]["city"]) for x in facts):
        return None
    labels = {_normal(x["departmentLabel"]) for x in facts
              if x.get("departmentLabel")}
    # Preserve the department even when the exact city was independently
    # established on another already fetched first-party page. Contradictions
    # across pages veto publication; no additional network request is made.
    if any(_normal(city) != _normal(facts[0]["city"]) for city, _ in department_claims):
        return None
    labels.update(_normal(label) for _, label in department_claims)
    if len(labels) > 1:
        return None
    result = dict(facts[0])
    if labels:
        result["departmentLabel"] = next(
            (x["departmentLabel"] for x in facts if x.get("departmentLabel")),
            department_claims[0][1] if department_claims else None)
    return result


def review(state, calendar, today, fetcher=fetch_public_html, limit=MAX_CHECKS):
    day = date.fromisoformat(today)
    if (not isinstance(state, dict)
            or state.get("schema") != "grossesondes.source-watch.v1"
            or type(limit) is not int or not 0 <= limit <= MAX_CHECKS):
        raise ValueError("Invalid private city observer input")
    observations = state.setdefault(STATE_KEY, {})
    cursor = state.get(CURSOR_KEY, 0)
    if (not isinstance(observations, dict) or len(observations) > 150
            or type(cursor) is not int or not 0 <= cursor <= 1_000_000):
        raise ValueError("Invalid city observer state")
    dated = eligible(calendar, today)
    undated = eligible_undated(calendar, today)
    rows = [r for r in dated + undated
            if safe_public_url(r.get("officialSite")) and r.get("showOnMap") is not True
            and r.get("futureVenueConfirmed") is not True]
    active = {r["slug"] for r in rows}
    for slug in list(observations):
        if slug not in active:
            del observations[slug]
    yesterday = (day - timedelta(days=1)).isoformat()
    pending = [r for r in rows if (
        isinstance(observations.get(r["slug"]), dict)
        and observations[r["slug"]].get("lastSeen") == yesterday
        and observations[r["slug"]].get("firstSeen") == yesterday)]
    rest = [r for r in rows if r not in pending]
    rotated = rest[cursor % len(rest):] + rest[:cursor % len(rest)] if rest else []
    selected = (pending + rotated)[:limit]
    state[CURSOR_KEY] = cursor + max(1, len(selected))
    findings = []
    for row in selected:
        slug = row["slug"]
        result = {"slug": slug, "status": "CITY_NOT_PROVEN"}
        try:
            claim = exact_city_from_official_site(row, fetcher)
        except (OSError, ValueError, TimeoutError, UnicodeError) as exc:
            claim = None
            result["status"] = "OFFICIAL_FETCH_UNAVAILABLE"
            result["fetch_failure_code"] = safe_fetch_failure_code(exc)
        if claim is None:
            # A network/TLS/HTTP outage is not contradictory evidence.
            # Keep a real previous observation intact, without advancing
            # lastSeen or marking this failed civil day as a second proof.
            if result["status"] != "OFFICIAL_FETCH_UNAVAILABLE":
                observations.pop(slug, None)
            findings.append(result)
            continue
        digest = sha256(json.dumps(
            {"city": _normal(claim["city"]), "source": claim["source"],
             "department": _normal(claim.get("departmentLabel", ""))},
            sort_keys=True).encode("utf-8")).hexdigest()
        previous = observations.get(slug)
        stable = (isinstance(previous, dict) and previous.get("digest") == digest
                  and ((previous.get("lastSeen") == yesterday
                        and (previous.get("firstSeen") == yesterday
                             or previous.get("stable") is True))
                       or (previous.get("lastSeen") == today
                           and previous.get("stable") is True)))
        first = previous["firstSeen"] if stable else today
        observations[slug] = {"digest": digest, "firstSeen": first,
                              "lastSeen": today, "stable": stable}
        result.update(status=("TWO_DAY_STABLE_REVIEW_ONLY" if stable
                              else "FIRST_DAY_REVIEW_ONLY"),
                      candidate_city=claim, first_seen=first,
                      publication_authorized=False)
        findings.append(result)
    return {
        "schema": SCHEMA, "as_of": today, "review_only": True,
        "safe_to_publish": False, "publication_authorized": False,
        "publisher_city_sync_connected": False,
        "eligible": len(rows), "checked": len(selected),
        "first_day": sum(r["status"] == "FIRST_DAY_REVIEW_ONLY" for r in findings),
        "two_day_stable": sum(
            r["status"] == "TWO_DAY_STABLE_REVIEW_ONLY" for r in findings),
        "findings": findings,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intake", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=MAX_CHECKS)
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    state_file = args.intake / "source-watch-state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    catalogue = json.loads(args.catalog.read_text(encoding="utf-8"))
    report = review(state, catalogue, today, limit=args.limit)
    _atomic(state_file, state)
    _atomic(args.intake / "future-festival-city-review.json", report)
    print("Private exact-edition city research; no map pin or public write")


if __name__ == "__main__":
    main()

