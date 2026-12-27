"""One published OpenAgenda event page is enough to prove a concert.

The official OpenAgenda public page itself supplies the named event, concert
date, listed performers (including + delimited co-headliners), event-scoped
genre and location. No second website, artist allowlist, municipality or OSM
lookup is required for a site ALREADY on the Grosses Ondes public map.

Discovery/OpendataSoft metadata is never admission authority. An actual fresh
OpenAgenda page is fetched by independent publisher and is compared against
the exact signed event at each initial admission. No description or image is
republished; the public event URL attributes the originating record.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit

# The existing discovery modules have legacy top-level sibling imports.
# One explicit local path supports both standalone CLI and package tests.
_SOURCE_DIR = Path(__file__).resolve().parent
_ROOT = Path(__file__).resolve().parents[2]
for _path in (str(_ROOT), str(_SOURCE_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from automation.concerts import discover
from automation.concerts import official_rss_jsonld_bridge as bridge
from scripts import concert_event_site_contract as contract
from automation.concerts.source_admission_intake import normalized

AGENDA_PATH = re.compile(
    r"/(?:fr/|en/)?[a-z0-9][a-z0-9-]{1,119}/events/"
    r"[a-z0-9][a-z0-9_-]{2,180}/?\Z", re.I)
CANCELLED = ("cancel", "postpon", "resched", "report", "annul")
PLACEHOLDERS = frozenset(("concert", "soiree", "festival", "concert punk",
                          "concert metal", "live", "show", "spectacle",
                          "soiree metal", "soiree punk", "soiree rock",
                          "soiree hardcore", "concert rock", "concert hardcore"))


class _VisibleOfficialGenreText(HTMLParser):
    """Genre signals may come from visible original OpenAgenda descriptions.

    HTML attributes, scripts and hidden templates are not evidence. This
    extracts only a bounded human-readable description; it never adds artists,
    dates or locations and is not an additional event source.
    """
    _HIDDEN = frozenset({"script", "style", "noscript", "template"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self._HIDDEN:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in self._HIDDEN and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and len(self.parts) < 600:
            self.parts.append(data)


def _described_official_genres(record):
    """Classify ONLY explicit genre words on the UID-authenticated OA record.

    Never infer a support act's individual style or promote discovery hints.
    Hardtek/hardcore techno is not evidence of the metal/punk universe.
    """
    descriptions = record.get("description")
    if not isinstance(descriptions, dict):
        return []
    content = descriptions.get("fr") or descriptions.get("en")
    if not isinstance(content, str) or not 4 <= len(content) <= 12000:
        return []
    parsed = _LongDescriptionText()
    try:
        parsed.feed(content)
        parsed.close()
    except (ValueError, TypeError, RecursionError):
        return []
    visible = normalized(" ".join(parsed.parts))
    # The venue's verified physical identity is not musical evidence.
    # Mask the whole name as a boundary-delimited phrase before searching
    # for genres (e.g. a jazz concert at a room named "Punk Paradise").
    # A separate, explicit genre elsewhere remains eligible.
    place = record.get("location")
    if isinstance(place, dict):
        name = normalized(place.get("name"))
        if name:
            visible = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)",
                             " lieu ", visible)
    if not visible or len(visible) > 12000:
        return []
    labels = []
    for match in contract.MUSIC.finditer(visible):
        genre = match.group(0)
        if genre == "hardcore" and re.match(
                r"\s+(?:techno|electro|electronic)\b",
                visible[match.end():]):
            continue
        if (genre not in labels and contract.relevant_genres([genre])):
            labels.append(genre)
    return labels[:8]


class _LongDescriptionText(HTMLParser):
    """Keep sentence/block boundaries; ignore scripts and explicitly hidden HTML."""
    _VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img",
                       "input", "link", "meta", "param", "source", "track", "wbr"})
    _SKIP = frozenset({"script", "style", "noscript", "template", "nav", "aside",
                       "footer", "form", "svg"})
    _BREAK = frozenset({"p", "div", "section", "article", "li", "h1", "h2",
                        "h3", "h4", "h5", "br", "hr"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = ((self.stack and self.stack[-1][1]) or tag in self._SKIP
                  or "hidden" in attrs
                  or str(attrs.get("aria-hidden", "")).lower() == "true"
                  or re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                               str(attrs.get("style", "")), re.I))
        if not hidden and tag in self._BREAK:
            self.parts.append("\n")
        if tag not in self._VOID:
            self.stack.append((tag, bool(hidden)))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                hidden = self.stack[i][1]
                del self.stack[i:]
                if not hidden and tag in self._BREAK:
                    self.parts.append("\n")
                return

    def handle_data(self, data):
        if not self.stack or not self.stack[-1][1]:
            self.parts.append(data)


def _long_description_genres(record, names):
    """Recover an explicit named performer's genre, not influences or mentions.

    The original OpenAgenda export is already bound to the event UID, date
    and physical venue. A long biography can mention other musicians,
    comparisons, or recommendations, so only complete positive assertions
    about an artist on THIS verified bill are eligible. No new artist names
    are inferred and no individual genre is assigned to the other acts.
    """
    from automation.concerts.artist_official_bio import BIO_GENRES
    content = record.get("longDescription")
    if not isinstance(content, dict):
        return []
    content = content.get("fr") or content.get("en")
    if not isinstance(content, str) or not 4 <= len(content) <= 20000:
        return []
    reader = _LongDescriptionText()
    try:
        reader.feed(content)
        reader.close()
    except (ValueError, TypeError, RecursionError):
        return []
    labels = sorted(set(BIO_GENRES) | {"punk", "metal", "hardcore punk",
                                      "industrial metal", "metal indus"},
                    key=lambda label: (-len(label), label))
    identities = {normalized(name) for name in names if normalized(name)}
    genres = []
    # Exact visible artist/style credits are frequent in event programmes.
    # An entire line must be the name of a verified performer and nothing
    # but supported genre labels. Do not interpret descriptive prose, links,
    # code blocks, recommendations or an unlabelled nearby keyword.
    visible = "".join(reader.parts)
    fenced = False
    lines = []
    for line in visible.splitlines():
        if re.match(r"^\s*(?:\x60{3,}|~{3,})",line):
            fenced = not fenced
            continue
        if not fenced:
            lines.append(line)
    supported = {normalized(g):g for g in labels if contract.relevant_genres([g])}
    for line in lines:
        match = re.fullmatch(r"\s*(?:#{1,6}\s+)?(.{2,120}?)\s*(?:\s+[-–—]\s+|:\s+)(.{2,100})\s*",line)
        if not match or normalized(match[1]) not in identities:
            continue
        style = normalized(match[2])
        parts = re.split(r"\s+(?:and|et)\s+",style)
        # Match a whole genre before splitting compound labels.
        if style in supported:
            parts = [style]
        if all(p in supported for p in parts):
            genres.extend(supported[p] for p in parts if supported[p] not in genres)
    for part in re.split(r"[\n.!?;]+", "\n".join(lines)):
        sentence = normalized(part)
        if not sentence or len(sentence) > 350:
            continue
        if re.search(r"\b(?:not|never|pas|sans|influence|influences|influenced|"
                     r"inspire|inspiree|tribute|hommage|techno|gabber|hardstyle)\b",
                     sentence):
            continue
        for name in identities:
            subject = re.escape(name)
            for genre in labels:
                label = re.escape(normalized(genre))
                patterns = (
                    subject + r" (?:est|sont) (?:un|une) (?:groupe|duo|trio|formation|artiste) (?:de|du|d) " + label,
                    subject + r" (?:joue|jouent|pratique|pratiquent) (?:du |de la |de l )?" + label,
                    subject + r" (?:is|are) (?:an? )?" + label + r" (?:band|group|duo|trio|artist)",
                    subject + r" (?:plays|play) " + label,
                    subject + r" (?:est|sont) (?:un|une) (?:groupe|duo|trio|formation|artiste) "
                              r"(?:qui (?:joue|jouent|pratique|pratiquent)|jouant|pratiquant) "
                              r"(?:du |de la |de l |de )?" + label,
                    subject + r" (?:is|are) (?:an? )?(?:band|group|duo|trio|artist) "
                              r"(?:playing|performing|that (?:plays|play|performs|perform)) " + label,
                    subject + r" (?:est|sont) (?:un|une) (?:groupe|duo|trio|formation) "
                              r"(?:de|du|d) " + label + r" (?:originaire de|forme en|base a|basee a) [a-z0-9 ]{1,100}",
                    subject + r" (?:is|are) (?:an? )?" + label +
                              r" (?:band|group|duo|trio) (?:from|based in|formed in) [a-z0-9 ]{1,100}",
                )
                if any(re.fullmatch(pattern, sentence) for pattern in patterns):
                    if genre not in genres and contract.relevant_genres([genre]):
                        genres.append(genre)
    return sorted(genres)[:8]


def _electronic_hardcore_only(record, raw_keywords, genres):
    """Disambiguate electronic hardcore from metal/punk hardcore.

    'Hardcore' is shared by punk and electronic music. One authenticated
    OpenAgenda source is enough, but its own explicit hardstyle/gabber/techno
    context cannot be ignored when it otherwise gives ONLY 'hardcore'.
    Explicit punk/metal/rock evidence still qualifies a mixed event.
    """
    if len(genres) != 1 or normalized(genres[0]) != "hardcore":
        return False
    labels = " ".join(x for x in raw_keywords if isinstance(x, str))
    description = record.get("description")
    original = (description.get("fr") or description.get("en")
                if isinstance(description, dict) else "")
    if isinstance(original, str) and 4 <= len(original) <= 12000:
        reader = _VisibleOfficialGenreText()
        try:
            reader.feed(original)
            reader.close()
            labels += " " + " ".join(reader.parts)
        except (ValueError, TypeError):
            return True  # fail closed when original evidence is malformed
    evidence = normalized(labels[:16000])
    electronic = re.search(
        r"\b(?:hardstyle|gabber|uptempo|frenchcore|hardtek|"
        r"techno|electronic|electronique|electro)\b", evidence)
    guitar = re.search(
        r"\b(?:punk|metal|rock|metalcore|deathcore|thrash|"
        r"grindcore|screamo|skramz)\b", evidence)
    return bool(electronic and not guitar)


def is_openagenda_event_url(url):
    if not isinstance(url, str) or not 20 <= len(url) <= 1000:
        return False
    try:
        u = urlsplit(url)
        return (u.scheme == "https" and u.hostname == "openagenda.com"
                and not u.username and not u.password and u.port is None
                and not u.query and not u.fragment
                and AGENDA_PATH.fullmatch(u.path) is not None)
    except ValueError:
        return False


def _performer_names(value):
    rows = value if isinstance(value, list) else [value]
    out = []
    for item in rows:
        if isinstance(item, str):
            n = item
        elif isinstance(item, dict) and bridge._event_types(
                item.get("@type")) & {"MusicGroup", "Person",
                                      "PerformingGroup", "Organization"}:
            n = item.get("name")
        else:
            continue
        if isinstance(n, str) and 2 <= len(n.strip()) <= 120:
            out.append(" ".join(n.split()))
    return out


# Recognize only explicit trailing promotional markers, not arbitrary
# parenthesized artist names or ordinary words that happen to contain "live".
_PROMOTIONAL_SUFFIX = re.compile(
    r"\s+(?:release\s+party|en\s+concert)\s*\Z", re.I)
_FORMER_MEMBER_SUFFIX = re.compile(r"\s+\(ex[\s-]+[^()]{1,80}\)\s*\Z", re.I)


def promotional_artist_candidate(title):
    """Extract a possible artist name, NEVER a source proof by itself."""
    if not isinstance(title, str):
        return None
    match = _PROMOTIONAL_SUFFIX.search(title)
    if not match:
        return None
    name = title[:match.start()].strip()
    if normalized(match.group(0)) == "en concert":
        name = _FORMER_MEMBER_SUFFIX.sub("", name).strip()
    if not 2 <= len(name) <= 120 or normalized(name) in PLACEHOLDERS:
        return None
    return name


def city_artist_candidate(title, city):
    """A separated exact municipality suffix is only a research hint."""
    if not isinstance(title, str) or not normalized(city):
        return None
    match = re.search(r"\s+[-–—]\s+([^–—]+?)\s*\Z", title)
    if not match or normalized(match.group(1)) != normalized(city):
        return None
    name = title[:match.start()].strip()
    return name if 2 <= len(name) <= 120 and normalized(name) not in PLACEHOLDERS else None


def _confirmed_promotional_artist(title, record, *, candidate=None):
    """Use the original UID-bound announcement's own independent name usage.

    Require a separate, visible occurrence of the proposed name after
    eliminating repetitions of the full promotional title. No external
    site, known-band list, or genre inference from a former membership.
    """
    candidate = candidate or promotional_artist_candidate(title)
    if candidate is None:
        return None
    full = normalized(title)
    name = normalized(candidate)
    if not name or name == full:
        return None
    for field in ("description", "longDescription"):
        value = record.get(field)
        content = (value.get("fr") or value.get("en")) if isinstance(value, dict) else None
        if not isinstance(content, str) or not 4 <= len(content) <= 20000:
            continue
        reader = _LongDescriptionText()
        try:
            reader.feed(content)
            reader.close()
        except (TypeError, ValueError):
            continue
        visible = normalized(" ".join(reader.parts))
        # The full headline echoed in the body does not corroborate a name.
        visible = re.sub(r"(?<!\w)" + re.escape(full) + r"(?!\w)", " ", visible)
        # A named subject or an explicit group/artist introduction, rather
        # than an incidental mention (e.g. a tour venue or a former band).
        subject = r"(?<!\w)" + re.escape(name) + r"(?!\w)"
        role = r"(?:le groupe|la formation|l artiste|the band|the artist)"
        verb = r"(?:est|sont|fait|font|joue|jouent|a|ont|propose|proposent|poursuit|poursuivent|façonne|faconne|is|are|has|have|plays|play)"
        if (re.search(role + r"\s+" + subject, visible)
                or re.search(subject + r"\s+" + verb + r"(?!\w)", visible)):
            return candidate
    return None


def unnamed_venue_suffix(name, venue):
    """An exact unnamed support label followed by this event's place and city.

    A venue/city suffix is metadata, not a band. Never remove a real name
    containing 'guest', a named guest introduced by a colon, a mismatched
    location, or a generic substring of a venue name.
    """
    if not isinstance(name, str) or not isinstance(venue, dict):
        return False
    match = re.fullmatch(r"(.{2,60}?)\s+[-–—]\s+(.{2,120}),\s*(.{2,100})", name.strip())
    if not match or not bridge.is_unnamed_performer(match[1]):
        return False
    place = normalized(venue.get("name"))
    city = normalized(venue.get("city"))
    if not place or not city or normalized(match[3]) != city:
        return False
    names = {place}
    if place.startswith(("la ", "le ", "les ", "l ")):
        names.add(place.split(" ", 1)[1])
    return normalized(match[2]) in names


def _named_guest(name):
    """A colon after an exact support label explicitly introduces a named act."""
    if not isinstance(name, str):
        return name
    name = " ".join(name.split())
    match = re.fullmatch(r"([^:]{2,40})\s*:\s*(.{2,120})", name)
    if match and bridge.is_unnamed_performer(match.group(1)):
        return match.group(2).strip()
    return name


def observed_bill_matches(observed, names, *, city=None):
    """Correlate discovery with an independently verified bill, never sign it."""
    if not isinstance(observed, str) or not names:
        return False
    lead = observed.split(" + ")[0]
    known = [normalized(n) for n in names]
    if normalized(lead) in known:
        return True
    cleaned = city_artist_candidate(lead, city)
    if cleaned and normalized(cleaned) in known:
        return True
    parts = re.split(r"\s+\|\s+", lead)
    # A composite discovery lead may stand for the exact ordered bill only.
    return len(parts) > 1 and [normalized(p) for p in parts] == known


def observed_export_bill_matches(observed, names, raw_json, *, city=None):
    """Correlate only AFTER verified_export authenticated the original UID."""
    if observed_bill_matches(observed, names, city=city):
        return True
    if normalized(observed) not in PLACEHOLDERS:
        return False
    try:
        record = json.loads(raw_json)["events"][0]
        value = record["title"]
        original = value.get("fr") or value.get("en")
        return (normalized(original) == normalized(observed)
                and normalized(original) in PLACEHOLDERS
                and bool(names)
                and _generic_export_bill(record) == names)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return False


def _annotated_concert_bill(record):
    """Read an explicit complete annotated roster on a typed concert export.

    A generic headline is not an artist. An empty long description is common
    on compact agendas; only a Concert tag and a fully delimited roster of
    named acts with individual parenthetical credits can replace the heading
    corroboration. A genre must be an exact artist credit, never the headline
    or a place name. An existing detailed description always uses the older
    independent-heading path instead.
    """
    title = record.get("title")
    title = (title.get("fr") or title.get("en")) if isinstance(title, dict) else None
    if not re.fullmatch(r"(?:concert|soiree) (?:punk|metal|hardcore)", normalized(title)):
        return None
    tags = record.get("tags")
    if not isinstance(tags, list) or not any(
            isinstance(tag, dict) and normalized(tag.get("label")) == "concert"
            and tag.get("slug") == "concert" for tag in tags):
        return None
    long = record.get("longDescription")
    if long is not None and (not isinstance(long, dict)
                             or any(v for v in long.values())):
        return None
    short = record.get("description")
    short = (short.get("fr") or short.get("en")) if isinstance(short, dict) else None
    if not isinstance(short, str) or not 4 <= len(short) <= 900 or re.search(r"[<>\r\n]", short):
        return None
    from automation.concerts.artist_official_bio import BIO_GENRES
    supported = {normalized(g): g for g in set(BIO_GENRES) | {"punk", "metal", "hardcore punk"}
                 if contract.relevant_genres([g]) and normalized(g) != "hardcore"}
    names, genres = [], []
    for part in re.split(r"\s+\+\s+", short):
        match = re.fullmatch(r"([^()+]{2,120}?)\s*\(([^()]{1,160})\)", part.strip())
        if not match:
            return None
        name, credit = match[1].strip(), match[2].strip()
        n = normalized(name)
        if not n or n in PLACEHOLDERS or bridge.is_unnamed_performer(name):
            return None
        names.append(name)
        # Exact leading musical style, optionally followed by origin.
        style = normalized(re.split(r"\s+[-–—]\s+", credit, maxsplit=1)[0])
        if style in supported and supported[style] not in genres:
            genres.append(supported[style])
    if not names or len({normalized(n) for n in names}) != len(names):
        return None
    # Do not let a generic event title or keyword qualify a non-musical
    # or explicitly unrelated roster through this new proof format.
    return (names, genres) if genres else None


def _generic_export_bill(record):
    """A generic headline is not an act. Recover only an explicit complete bill.

    The short description must be an exact delimiter-separated named bill (or
    a single name), and the original long description must independently
    introduce every act as a matching ordered Markdown heading. Do not
    infer names from narrative text, incidental mentions or hidden HTML.
    """
    annotated = _annotated_concert_bill(record)
    if annotated is not None:
        return annotated[0]
    short = record.get("description")
    long = record.get("longDescription")
    short = (short.get("fr") or short.get("en")) if isinstance(short, dict) else None
    long = (long.get("fr") or long.get("en")) if isinstance(long, dict) else None
    if (not isinstance(short, str) or not 2 <= len(short) <= 900
            or not isinstance(long, str) or not 2 <= len(long) <= 20000
            or re.search(r"[<>\r\n]", short)
            or re.search(r"<[^>]*>", long)):
        raise ValueError("OpenAgenda: generic title without explicit named bill")
    names = [n.strip() for n in re.split(r"\s+(?:[+|–—-])\s+", short)]
    if (not names or any(not 2 <= len(n) <= 120 or not normalized(n)
                         or normalized(n) in PLACEHOLDERS
                         or bridge.is_unnamed_performer(n) for n in names)
            or len({normalized(n) for n in names}) != len(names)):
        raise ValueError("OpenAgenda: generic title without explicit named bill")
    headings = []
    fenced = False
    for line in long.splitlines():
        if re.match(r"^\s*(?:`{3,}|~{3,})", line):
            fenced = not fenced
            continue
        if fenced:
            continue
        match = re.fullmatch(r" {0,3}#{1,6}\s+(.+?)\s*#*\s*", line)
        if match:
            headings.append(normalized(match.group(1)))
    if headings != [normalized(name) for name in names]:
        raise ValueError("OpenAgenda: generic title without matching performer headings")
    return names


def _export_bill(title, record, venue=None):
    """Disambiguate a spaced pipe only from independent visible bill text.

    A pipe may belong to a real artist's stylized name. Require every
    candidate to have a separate occurrence after masking the whole title.
    Without corroboration, preserve the original single-act interpretation.
    """
    if normalized(title) in PLACEHOLDERS:
        return _generic_export_bill(record)
    parts = re.split(r"\s+\|\s+", title)
    if len(parts) > 1 and all(2 <= len(p.strip()) <= 120 for p in parts):
        full = normalized(title)
        visible = []
        for field in ("description", "longDescription"):
            value = record.get(field)
            value = (value.get("fr") or value.get("en")) if isinstance(value, dict) else None
            if not isinstance(value, str) or not 4 <= len(value) <= 20000:
                continue
            reader = _LongDescriptionText()
            reader.feed(value)
            reader.close()
            body = normalized(" ".join(reader.parts))
            visible.append(re.sub(r"(?<!\w)" + re.escape(full) + r"(?!\w)", " ", body))
        text = " ".join(visible)
        if all(normalized(p) and re.search(r"(?<!\w)" + re.escape(normalized(p)) +
                                          r"(?!\w)", text) for p in parts):
            title = " + ".join(parts)
    return _bill({"@type": "MusicEvent", "name": title}, venue=venue)


def _bill(event, *, venue=None):
    title = event.get("name")
    if not isinstance(title, str) or not 3 <= len(title) <= 900:
        raise ValueError("OpenAgenda: missing named event title")
    named = [_named_guest(name) for name in _performer_names(event.get("performer"))
             if not bridge.is_unnamed_performer(name)
             and not unnamed_venue_suffix(name, venue)]
    # A first-party title explicitly listing GROUP + GROUP is itself a named
    # complete bill, even when schema.org performer lists only the headliner.
    # Never generalize one headliner's genre to the support act; event.genre
    # is stored as an EVENT-level label.
    parts = re.split(r"\s+\+\s+", title)
    if len(parts) > 1:
        if any(not 2 <= len(part.strip()) <= 120 for part in parts):
            raise ValueError("OpenAgenda: malformed named lineup")
        title_names = [_named_guest(part) for part in parts
                       if not bridge.is_unnamed_performer(part)
                       and not unnamed_venue_suffix(part, venue)]
        known = {normalized(n) for n in title_names}
        if any(normalized(n) not in known for n in named):
            raise ValueError("OpenAgenda: structured performer contradicts title")
        names = title_names
    elif named:
        names = named
    elif normalized(title) not in PLACEHOLDERS and "concert " not in normalized(title):
        # A single explicitly named act is sufficient only if the page is a
        # MusicEvent, not a generic exhibition or conference.
        if "MusicEvent" not in bridge._event_types(event.get("@type")):
            raise ValueError("OpenAgenda: untyped single-act concert")
        names = [title]
    else:
        raise ValueError("OpenAgenda: no explicitly named performers")
    names = [name for name in names if not bridge.is_unnamed_performer(name)
             and not unnamed_venue_suffix(name, venue)]
    if (not names or len({normalized(s) for s in names}) != len(names)
            or any(not normalized(s) for s in names)):
        raise ValueError("OpenAgenda: duplicate or malformed performers")
    return names



def _numeric_uid(value):
    """Only decimal OpenAgenda IDs can enter a pinned first-party export URL."""
    if type(value) not in (int, str):
        raise ValueError("OpenAgenda: malformed numeric identifier")
    raw = str(value)
    if (not raw.isascii() or not raw.isdecimal()
            or not 1 <= len(raw) <= 12 or int(raw) == 0):
        raise ValueError("OpenAgenda: malformed numeric identifier")
    return int(raw)


def official_export_url(agenda_uid, event_uid):
    """OpenAgenda's own public read-only export, never a candidate URL."""
    agenda_uid = _numeric_uid(agenda_uid)
    event_uid = _numeric_uid(event_uid)
    return (f"https://openagenda.com/agendas/{agenda_uid}/events.json"
            f"?oaq%5Buids%5D%5B%5D={event_uid}&limit=1")



def original_event_url_from_export(raw_json, discovered_url, *,
                                   agenda_uid, event_uid):
    """Bind a syndicated OpenAgenda hint to its ACTUAL originating event.

    A city's public agenda can legitimately republish a concert whose origin
    is the venue's own OpenAgenda agenda. The public index must not authorize
    that origin: only a freshly fetched OpenAgenda export may establish its
    original UID, event UID, full slug and canonical permalink. On a genuine
    syndication we publish the *origin* URL, never the unbound index alias.
    No other host, guessed organizer website or secondary source is trusted.
    The regular verifier and Publisher still independently replay the export.
    """
    if not is_openagenda_event_url(discovered_url):
        raise ValueError("OpenAgenda: invalid syndicated event URL")
    origin_id = _numeric_uid(agenda_uid)
    record_id = _numeric_uid(event_uid)
    if not isinstance(raw_json, str) or not 20 <= len(raw_json) <= 400_000:
        raise ValueError("OpenAgenda: invalid syndication export")
    try:
        doc = json.loads(raw_json)
    except (TypeError, ValueError) as exc:
        raise ValueError("OpenAgenda: invalid syndication JSON") from exc
    if (not isinstance(doc, dict) or doc.get("total") != 1
            or not isinstance(doc.get("events"), list)
            or len(doc["events"]) != 1
            or not isinstance(doc["events"][0], dict)):
        raise ValueError("OpenAgenda: ambiguous syndicated event")
    record = doc["events"][0]
    origin = record.get("origin")
    if ("originAgenda" in record and record["originAgenda"] != origin):
        raise ValueError("OpenAgenda: contradictory syndicated origins")
    parts = [part for part in urlsplit(discovered_url).path.split("/") if part]
    if parts and parts[0] in ("fr", "en"):
        parts = parts[1:]
    if len(parts) != 3 or parts[1] != "events":
        raise ValueError("OpenAgenda: invalid syndicated event path")
    event_slug = record.get("slug")
    originating_slug = origin.get("slug") if isinstance(origin, dict) else None
    discovered_slug = re.sub(r"^[0-9]{1,12}[_-]", "", parts[2])
    if (type(record.get("uid")) is not int or record["uid"] != record_id
            or not isinstance(origin, dict)
            or type(origin.get("uid")) is not int
            or origin["uid"] != origin_id
            or not isinstance(event_slug, str)
            or re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,160}", event_slug) is None
            or discovered_slug != event_slug
            or not isinstance(originating_slug, str)
            or re.fullmatch(r"[a-z0-9][a-z0-9-]{1,119}",
                            originating_slug) is None):
        raise ValueError("OpenAgenda: syndicated original identity not authenticated")
    if normalized(originating_slug) == normalized(parts[0]):
        return discovered_url
    # Mismatched agenda slugs are syndication ONLY when the same exact
    # original UID pair is confirmed by OpenAgenda's own canonical permalink.
    expected = (f"https://openagenda.com/agendas/{origin_id}/events/"
                f"{record_id}")
    if record.get("permalink") != expected:
        raise ValueError("OpenAgenda: syndicated origin permalink not authenticated")
    original_url = (f"https://openagenda.com/{originating_slug}/events/"
                    f"{record_id}_{event_slug}")
    if not is_openagenda_event_url(original_url):
        raise ValueError("OpenAgenda: invalid originating event URL")
    return original_url


def _known_catalogue_postcode(venue):
    """Only a concrete 5-digit postal code can contradict official OA data."""
    value = venue.get("postalCode") if isinstance(venue, dict) else None
    return value.strip() if isinstance(value, str) and re.fullmatch(
        r"[0-9]{5}", value.strip()) else None


def _known_catalogue_address(venue):
    """A provisional historical map placeholder is NOT a street address.

    Never turn 'Adresse exacte à vérifier' into a real location constraint.
    Concrete stored streets remain protected by the existing exact check.
    """
    value = venue.get("address") if isinstance(venue, dict) else None
    if not isinstance(value, str):
        return None
    text = normalized(value)
    if (not text or len(text) < 6 or any(phrase in text for phrase in (
            "a verifier", "a preciser", "adresse inconnue",
            "non renseigne", "geolocalisation indicative"))):
        return None
    return value


def _verified_street(street, venue, place):
    """Match an official numbered street to an unnumbered map entry safely.

    A historic map may say "Quai des Antilles" while the OpenAgenda
    event gives "21 quai des Antilles". Never ignore a conflicting
    stored house number. The extra case requires an independently
    positioned named venue, consistent postcode and nearby event GPS.
    """
    source, reference = normalized(street), normalized(venue.get("address"))
    if not source or not reference:
        return False
    if source == reference or source.startswith(reference + " "):
        return True
    # Only an official leading house number may be removed, never a
    # recorded house number or a mismatching street.
    if re.match(r"^[0-9]", reference):
        return False
    without_number = re.sub(r"^[0-9]+(?:[a-z]|\s+(?:bis|ter|quater))?\s+", "", source)
    if (without_number == source or
            not (without_number == reference or
                 without_number.startswith(reference + " "))):
        return False
    precision = normalized(venue.get("geoPrecision"))
    if not (precision.startswith("point du lieu") or
            precision.startswith("point nominatif") or
            precision.startswith("noeud openstreetmap")):
        return False
    try:
        lat1, lon1 = float(place["latitude"]), float(place["longitude"])
        lat2, lon2 = float(venue["latitude"]), float(venue["longitude"])
    except (KeyError, TypeError, ValueError):
        return False
    if not all(math.isfinite(n) for n in (lat1, lon1, lat2, lon2)):
        return False
    if not all(-90 <= x <= 90 for x in (lat1, lat2)):
        return False
    if not all(-180 <= x <= 180 for x in (lon1, lon2)):
        return False
    radius = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    arc = (math.sin(dp / 2) ** 2 +
           math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * radius * math.asin(min(1, math.sqrt(arc))) <= 125


def _verified_published_street_variant(street, venue, place, fetch):
    """Reuse a named, independently published venue without changing its GPS.

    Only the same narrow numbered-street recovery as new-site admission
    is eligible. A fresh exact BAN query must resolve to the already
    published address, and both source and BAN points must be near that
    named site. No global aliases, no new geography authority.
    """
    if (fetch is None or venue.get("geoPrecision") not in
            {"named-site-point", "named-site-area"}
            or not contract.geo_url(venue.get("geoSource"))
            or not _known_catalogue_postcode(venue)
            or place.get("postalCode") != venue.get("postalCode")
            or str(place.get("countryCode") or "").lower() != "fr"):
        return False
    from automation.concerts import independent_named_site_geo as geo
    lat, lon = place.get("latitude"), place.get("longitude")
    vlat, vlon = venue.get("latitude"), venue.get("longitude")
    if (not geo._geo((lon,lat)) or not geo._geo((vlon,vlat))
            or geo._distance_meters(lat,lon,vlat,vlon)>125):
        return False
    source = dict(venue,address=street.split(",",1)[0].strip())
    try:
        # This reader accepts only locally assembled government BAN URLs.
        def get(url,cap):
            if (not url.startswith(geo.BAN+"?") or type(cap) is not int
                    or not 0<cap<=130_000):
                raise ValueError("invalid bounded address lookup")
            body=fetch(url)
            if not isinstance(body,str) or not 0<len(body)<=cap:
                raise ValueError("independent address evidence unavailable")
            return body,url

        corrected=geo.numbered_street_variant(source,get,lat,lon)
        if (corrected is None
                or normalized(corrected["address"])!=normalized(venue["address"])
                or normalized(corrected["region"])!=normalized(venue.get("region"))):
            return False
        center=geo._ban_result(corrected,get)
        return geo._distance_meters(*center,vlat,vlon)<=geo.MAX_DISTANCE_METERS
    except (ValueError,TypeError,KeyError,OSError,TimeoutError,AttributeError):
        return False


def _verified_export_identity(raw_json, url, when, venue, *, agenda_uid, event_uid,
                              address_fetch=None):
    """Authenticate original UID, slug, scheduled date, physical site and title.

    Identity alone never establishes editorial eligibility or admission.
    Shared by the independent publication and editorial review contracts.
    """
    if not is_openagenda_event_url(url):
        raise ValueError("OpenAgenda: noncanonical event URL")
    origin_id = _numeric_uid(agenda_uid)
    record_id = _numeric_uid(event_uid)
    if not isinstance(raw_json, str) or not 20 <= len(raw_json) <= 400_000:
        raise ValueError("OpenAgenda: official JSON export missing")
    try:
        doc = json.loads(raw_json)
    except (TypeError, ValueError) as exc:
        raise ValueError("OpenAgenda: invalid official JSON export") from exc
    if (not isinstance(doc, dict) or doc.get("total") != 1
            or not isinstance(doc.get("events"), list)
            or len(doc["events"]) != 1
            or not isinstance(doc["events"][0], dict)):
        raise ValueError("OpenAgenda: no unique original event")
    record = doc["events"][0]
    # The still-live legacy OpenAgenda events.json export calls this "origin",
    # whereas the v2 API calls it "originAgenda". We deliberately read the
    # legacy contract used by official_export_url rather than silently accepting
    # an unbound discovery/index field as the source identity.
    agenda = record.get("origin")
    if ("originAgenda" in record and record["originAgenda"] != agenda):
        raise ValueError("OpenAgenda: contradictory origin identities")
    path_parts = [x for x in urlsplit(url).path.split("/") if x]
    if path_parts and path_parts[0] in ("fr", "en"):
        path_parts = path_parts[1:]
    if len(path_parts) != 3 or path_parts[1] != "events":
        raise ValueError("OpenAgenda: invalid original event slug")
    event_slug = str(record.get("slug") or "")
    source_slug = re.sub(r"^[0-9]{1,12}[_-]", "", path_parts[2])
    if (type(record.get("uid")) is not int or record["uid"] != record_id
            or not isinstance(agenda, dict)
            or type(agenda.get("uid")) is not int
            or agenda["uid"] != origin_id
            or normalized(agenda.get("slug")) != normalized(path_parts[0])
            or not event_slug or event_slug != source_slug):
        raise ValueError("OpenAgenda: original event identity not authenticated")
    # OpenAgenda status 1 means published/scheduled; cancelled, postponed
    # and deprogrammed records never enter the public confirmed catalogue.
    if record.get("status") != 1:
        raise ValueError("OpenAgenda: event is not currently scheduled")
    event_status = str(record.get("eventStatus") or "").casefold()
    if any(token in event_status for token in CANCELLED):
        raise ValueError("OpenAgenda: event is cancelled or postponed")
    try:
        exact = dt.date.fromisoformat(when)
        if (record.get("firstDate") != exact.isoformat()
                or dt.date.fromisoformat(record.get("lastDate")) < exact):
            raise ValueError("OpenAgenda: contradictory event date")
    except (ValueError, TypeError) as exc:
        raise ValueError("OpenAgenda: invalid event date") from exc
    place = record.get("location")
    if (not isinstance(place, dict)
            or normalized(place.get("name")) != normalized(venue.get("name"))
            or normalized(place.get("city")) != normalized(venue.get("city"))):
        raise ValueError("OpenAgenda: official physical venue mismatch")
    published_postcode = _known_catalogue_postcode(venue)
    if (place.get("postalCode") and published_postcode
            and str(place["postalCode"]).strip() != published_postcode):
        raise ValueError("OpenAgenda: postal code mismatch")
    street = place.get("address")
    if (street and _known_catalogue_address(venue)
            and not _verified_street(street, venue, place)
            and not _verified_published_street_variant(street, venue, place, address_fetch)):
        raise ValueError("OpenAgenda: official street location mismatch")
    if str(place.get("countryCode") or "").lower() not in ("fr", "gp",
            "mq", "gf", "re", "yt", "nc", "pf", "wf", "pm", "bl", "mf"):
        raise ValueError("OpenAgenda: non-French event location")
    title = record.get("title")
    title = (title.get("fr") or title.get("en")) if isinstance(
        title, dict) else None
    if (not isinstance(title, str) or not 3 <= len(title) <= 900
            or any(x in normalized(title)
                   for x in ("festival", "annule", "annulled"))):
        raise ValueError("OpenAgenda: missing concert bill or festival")
    # An OpenAgenda title may append the EXACT physical venue name as a
    # presentation suffix (e.g. "LocoMuerte + DoorShan - La Maroquinerie").
    # Do not manufacture an artist named "DoorShan - La Maroquinerie".
    # This is safe only after the independent location block above has
    # authenticated the very same venue.
    suffix_with_city = re.search(
        r"\s+[-–—]\s+([^–—]+?)\s+[-–—]\s+([^–—]+?)\s*\Z", title)
    if (suffix_with_city
            and normalized(suffix_with_city.group(1)) ==
                normalized(venue.get("name"))
            and normalized(suffix_with_city.group(2)) ==
                normalized(venue.get("city"))):
        title = title[:suffix_with_city.start()]
    else:
        suffix = re.search(r"\s+[-–—]\s+([^–—]+?)\s*\Z", title)
        if suffix and normalized(suffix.group(1)) == normalized(venue.get("name")):
            title = title[:suffix.start()]
    return record, title


class MissingGenreEvidence(ValueError):
    """An authenticated scheduled source lacks a supported musical genre."""


def verified_export(raw_json, url, when, venue, *, agenda_uid, event_uid,
                    address_fetch=None):
    """Authenticate and qualify one fresh first-party OpenAgenda export."""
    record, title = _verified_export_identity(
        raw_json, url, when, venue, agenda_uid=agenda_uid, event_uid=event_uid,
        address_fetch=address_fetch)
    keys = record.get("keywords")
    raw_genres = ((keys.get("fr") or keys.get("en"))
                  if isinstance(keys, dict) else None)
    # Keywords are useful but optional on a published OpenAgenda record.
    # Explicit music genres in the original, UID-authenticated DESCRIPTION
    # are equivalent first-party evidence. No second event domain is required.
    # A collector/index hint is never enough and the publisher re-fetches.
    genres = ([x for x in raw_genres
               if isinstance(x, str) and contract.relevant_genres([x])]
              if isinstance(raw_genres, list) else [])
    genres = list(dict.fromkeys(genres))
    annotated = _annotated_concert_bill(record)
    if annotated is not None:
        # The compact roster has its own exact artist-scoped evidence.
        genres = annotated[1]
    elif not genres:
        genres = _described_official_genres(record)
    if not genres:
        # Use exactly the same named bill as the final identity verification.
        candidates = _export_bill(title, record, venue)
        names_for_genre = [promotional_artist_candidate(n) or n for n in candidates]
        genres = _long_description_genres(record, names_for_genre)
    if _electronic_hardcore_only(
            record, raw_genres if isinstance(raw_genres, list) else [], genres):
        genres = []
    if not genres or len(genres) > 20:
        raise MissingGenreEvidence("OpenAgenda: original metal/punk genre evidence missing")
    return _clean_export_bill(record, title, venue), genres


def _clean_export_bill(record, title, venue):
    """Exact source bill, separate from musical qualification."""
    # The raw export has no typed performers in many official records.
    # An explicit promotional suffix is not part of the group's identity.
    # If the original announcement cannot corroborate the cleaned name,
    # do not create a false artist from the commercial headline.
    names = _export_bill(title, record, venue)
    cleaned = []
    for name in names:
        candidate = (promotional_artist_candidate(name)
                     or city_artist_candidate(name, venue.get("city")))
        if candidate is not None:
            confirmed = _confirmed_promotional_artist(name, record, candidate=candidate)
            if confirmed is None:
                raise ValueError("OpenAgenda: promotional artist name not confirmed")
            cleaned.append(confirmed)
        else:
            cleaned.append(name)
    if len({normalized(n) for n in cleaned}) != len(cleaned):
        raise ValueError("OpenAgenda: duplicate normalized performers")
    return cleaned


def verified_export_names(raw_json, url, when, venue, *, agenda_uid, event_uid):
    """Research only: authenticate original source and named bill, not genre."""
    record, title = _verified_export_identity(
        raw_json, url, when, venue, agenda_uid=agenda_uid, event_uid=event_uid)
    return _clean_export_bill(record, title, venue)



def verified_bill(html, url, when, venue):
    """Return (names, event_genres) from one fresh, source-bound OA page."""
    if not is_openagenda_event_url(url):
        raise ValueError("Not an individual public OpenAgenda event URL")
    if not isinstance(html, str) or not 100 <= len(html) <= 400_000:
        raise ValueError("OpenAgenda: event page unavailable or oversized")
    rows = [e for e in discover.read_ld(html) if isinstance(e, dict) and
            bridge._event_types(e.get("@type")) & {"Event", "MusicEvent"}]
    eligible = []
    for row in rows:
        if discover.reject_listing(row.get("name")):
            continue
        if discover.iso_day(row.get("startDate")) != when:
            continue
        try:
            dt.date.fromisoformat(when)
        except (ValueError, TypeError):
            continue
        state = str(row.get("eventStatus") or "").casefold()
        if any(s in state for s in CANCELLED):
            continue
        location = row.get("location")
        if not isinstance(location, dict):
            continue
        if normalized(location.get("name")) != normalized(venue.get("name")):
            continue
        addr = location.get("address")
        if isinstance(addr, dict):
            if (addr.get("addressLocality") and normalized(
                    addr["addressLocality"]) != normalized(venue.get("city"))):
                continue
            published_postcode = _known_catalogue_postcode(venue)
            if (addr.get("postalCode") and published_postcode and
                    str(addr["postalCode"]).strip() != published_postcode):
                continue
            street = addr.get("streetAddress")
        elif isinstance(addr, str):
            street = addr
        else:
            street = None
        # The Opendata event is venue-scoped: an explicitly contradictory
        # postal/street address fails. If absent, the already published venue
        # supplies the map point, never a fabricated city-centre coordinate.
        if (street and _known_catalogue_address(venue) and
                normalized(street) != normalized(venue["address"])):
            continue
        genre = row.get("genre")
        genre = ([genre] if isinstance(genre, str) else genre)
        if (not isinstance(genre, list)
                or any(not isinstance(g, str) for g in genre)
                or not contract.relevant_genres(genre)):
            # The same event's structured performers may contain individual
            # genre labels even when Event.genre is omitted.
            genre, _ = bridge.event_genres_from_own_bill(row)
            if not contract.relevant_genres(genre):
                continue
        try:
            names = _bill(row, venue=venue)
        except ValueError:
            continue
        eligible.append((names, list(dict.fromkeys(genre))))
    if len(eligible) != 1:
        raise ValueError("OpenAgenda: no unique exact dated musical event")
    return eligible[0]
