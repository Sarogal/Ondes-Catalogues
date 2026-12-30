"""Private artist metadata from explicitly attributed festival listings.

The registry stores observations rather than identities: festival names
can denote homonyms and styles evolve. No festival poster, generic image
or logo hint is an authorised visual reference. No network or publication
is performed here; collection can reuse the festival reader's page.
"""
import re
from collections import defaultdict
from itertools import chain
from copy import deepcopy
from html.parser import HTMLParser
from urllib.parse import urlsplit

from automation.concerts.festival_music_encyclopedia import (
    date, name_key, stable_name_key, website, licensed_archive_observations,
)

SCHEMA = "grossesondes.music.festival-artist-evidence.v1"
FIELD = "festivalArtistEvidence"
HOSTS = {
    "hellfest": {"hellfest.fr", "www.hellfest.fr"},
    "motocultor-festival": {"motocultor-festival.com", "www.motocultor-festival.com"},
}
MAX_ROWS = 10000
MAX_PER_NAME = 100
REQUIRED = {"artistName", "festivalSlug", "editionYear", "sourceUrl", "observedOn"}
OPTIONAL = {"genreLabel", "countryLabel", "logoUrls"}
COUNTRIES = ("FRANCE", "ANGLETERRE", "SUÈDE", "SUEDE", "PAYS-BAS", "USA",
             "DANEMARK", "SUISSE", "BELGIQUE", "AUTRICHE", "ALLEMAGNE",
             "IRLANDE", "ISLANDE", "NORVÈGE", "FINLANDE", "CANADA",
             "ÉTATS-UNIS", "ROYAUME-UNI", "ITALIE", "ESPAGNE", "GRÈCE",
             "POLOGNE", "AUSTRALIE", "JAPON")
COUNTRY_PATTERN = "|".join(re.escape(c) for c in sorted(COUNTRIES, key=len, reverse=True))
MOTOCULTOR_ITEM = re.compile(
    r"\s*(?:[–—-]\s*)?([^()]+?)\s*\(\s*(" + COUNTRY_PATTERN +
    r")\s*(?:[–—/-])\s*([^()]+?)\s*\)", re.IGNORECASE)


def _source(url, slug):
    if not website(url) or slug not in HOSTS:
        return False
    p = urlsplit(url)
    try:
        return p.hostname in HOSTS[slug] and p.port in (None, 443) and not p.query
    except ValueError:
        return False


def validate_row(row, today):
    if (not isinstance(row, dict) or not REQUIRED <= set(row)
            or not set(row) <= REQUIRED | OPTIONAL or not set(row) & OPTIONAL
            or not name_key(row["artistName"])
            or type(row["editionYear"]) is not int
            or not 2000 <= row["editionYear"] <= today.year+1
            or not date(row["observedOn"]) or row["observedOn"] > today.isoformat()
            or not _source(row["sourceUrl"], row["festivalSlug"])):
        raise ValueError("Invalid festival artist evidence")
    for field in ("genreLabel", "countryLabel"):
        if field in row and not name_key(row[field]):
            raise ValueError("Invalid festival artist label")
    if "logoUrls" in row:
        urls = row["logoUrls"]
        if (not isinstance(urls, list) or not 1 <= len(urls) <= 5
                or not all(website(x) for x in urls) or len(set(urls)) != len(urls)):
            raise ValueError("Invalid artist-specific logo references")
    return deepcopy(row)


def validate(doc, today):
    if (not isinstance(doc, dict) or set(doc) != {"schema", "observations"}
            or doc["schema"] != SCHEMA or not isinstance(doc["observations"], list)
            or len(doc["observations"]) > MAX_ROWS):
        raise ValueError("Invalid festival evidence registry")
    seen, rows = set(), []
    for row in doc["observations"]:
        r = validate_row(row, today)
        key = (stable_name_key(r["artistName"]), r["festivalSlug"], r["editionYear"], r["sourceUrl"])
        if key in seen:
            raise ValueError("Duplicate festival artist observation")
        seen.add(key)
        rows.append(r)
    return rows


def parse_motocultor_announcement(text, *, source_url, edition_year, today):
    """Parse only the isolated artist/country/genre paragraph, not a whole page.

    Country separators and adjacent entries can vary; fail closed if any
    residual prose remains. Do not split composite source genre labels.
    """
    if not isinstance(text, str) or not 1 <= len(text) <= 20000:
        raise ValueError("Invalid announcement paragraph")
    text = " ".join(text.split())
    pos, rows = 0, []
    while pos < len(text):
        match = MOTOCULTOR_ITEM.match(text, pos)
        if not match:
            raise ValueError("Unrecognised announcement structure")
        name, country, genre = (x.strip() for x in match.groups())
        rows.append(validate_row({
            "artistName": name, "festivalSlug": "motocultor-festival",
            "editionYear": edition_year, "sourceUrl": source_url,
            "observedOn": today.isoformat(), "countryLabel": country,
            "genreLabel": genre,
        }, today))
        pos = match.end()
    return validate({"schema": SCHEMA, "observations": rows}, today)


class _Paragraphs(HTMLParser):
    """Read visible paragraphs, including inline links and formatting."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs, self.current = [], None
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1
        if not self.hidden and tag == "p":
            self.current = []
        if not self.hidden and tag == "br" and self.current is not None:
            self.current.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self.hidden:
            self.hidden -= 1
        if not self.hidden and tag == "p" and self.current is not None:
            self.paragraphs.append("".join(self.current))
            self.current = None

    def handle_data(self, data):
        if not self.hidden and self.current is not None:
            self.current.append(data)


def parse_motocultor_html(html, *, source_url, edition_year, today):
    """Reuse a fetched official page; select only an explicit counted announcement.

    Require a matching edition and count in the introductory paragraph, then
    find a complete immediately following data paragraph. No genre inference
    from stages, images, general festival genres or the untyped daily lineup.
    """
    if not isinstance(html, str) or not 1 <= len(html) <= 2_000_000:
        raise ValueError("Invalid festival HTML")
    parser = _Paragraphs()
    parser.feed(html)
    paragraphs = [" ".join(x.split()) for x in parser.paragraphs if x.strip()]
    header = re.compile(r"\b(\d{1,3}) nouveaux groupes\b.*\b" + str(edition_year) + r"\b", re.I)
    results = []
    for i, intro in enumerate(paragraphs[:-1]):
        match = header.search(intro)
        if not match:
            continue
        count = int(match.group(1))
        if not 1 <= count <= 200:
            raise ValueError("Invalid announcement count")
        rows = parse_motocultor_announcement(paragraphs[i+1], source_url=source_url,
                                             edition_year=edition_year, today=today)
        if len(rows) != count:
            raise ValueError("Incomplete counted festival announcement")
        results.append(rows)
    if len(results) != 1:
        raise ValueError("Missing or ambiguous counted festival announcement")
    return results[0]


def matched(archive, today):
    """Only attach evidence to an exact name nominated for the same edition.

    Unmatched observations remain in their source registry for later review;
    they cannot nominate new names, merge identities or lend genre authority.
    """
    if archive is None or FIELD not in archive:
        return {}
    rows = validate(archive[FIELD], today)
    from automation.concerts.music_specialized_archive_admissions import reviewed_baseline_observations
    editions = {(stable_name_key(label), obs["slug"], int(obs["startDate"][:4]))
                for label, obs in chain(licensed_archive_observations(archive, today),
                                        reviewed_baseline_observations(archive, today))}
    result = defaultdict(list)
    for row in rows:
        ident = stable_name_key(row["artistName"])
        if (ident, row["festivalSlug"], row["editionYear"]) in editions:
            result[ident].append(row)
    for values in result.values():
        if len(values) > MAX_PER_NAME:
            raise ValueError("Oversized festival evidence history")
        values.sort(key=lambda r: (r["festivalSlug"], r["editionYear"], r["sourceUrl"]))
    return dict(result)


def preserve(rows, fid, observations, today):
    """A research-only refresh without the registry must not erase source facts."""
    if not isinstance(rows, list) or len(rows) > MAX_PER_NAME:
        raise ValueError("Invalid prior festival evidence")
    editions = {(obs["slug"], int(obs["startDate"][:4])) for obs in observations}
    result = validate({"schema": SCHEMA, "observations": rows}, today)
    if any(stable_name_key(row["artistName"]) != fid
           or (row["festivalSlug"], row["editionYear"]) not in editions for row in result):
        raise ValueError("Invalid prior festival evidence binding")
    return result
