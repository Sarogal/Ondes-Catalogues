"""First-party linked artist biographies: reusable, PRIVATE genre research evidence.

A committed official artist tour source may link to ONE same-host biography.
The link is independently fetched and robots checked. Only a specific artist
self-description in a first-party biography near an explicit music subgenre
can support the INDIVIDUAL ARTIST genre. Neither a biography nor a performer
genre can prove a concert/date/venue/lineup, or sign a publication approval.
"""
from __future__ import annotations

import datetime as dt
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import artist_genre_knowledge as knowledge
from triage import words

# Explicit genre names, shared across artists (not a list of known bands).
# Avoid unqualified "rock", "hardcore" (techno homonym) and generic "metal".
BIO_GENRES = (
    "heavy rock", "hard rock", "heavy metal", "black metal", "death metal",
    "thrash metal", "doom metal", "stoner rock", "punk rock", "post punk",
    "post rock", "post metal", "noise rock", "garage rock", "psychedelic rock",
    "grunge", "metalcore", "deathcore", "grindcore", "powerviolence",
    "blackgaze", "sludge metal", "progressive metal", "symphonic metal",
)
BIO_CONTEXT = re.compile(
    r"\b(?:leur|leurs|notre|nos|our|their|son|style|genre|musique|sound|"
    r"groupe|band|duo|trio|we are|nous sommes|nous jouons|they play|plays|"
    r"playing|pratiquent|joue|des)\b"
)
NEGATION = re.compile(r"\b(?:not|no|never|pas|sans|ne|ni|isnt|isn't)\b")
BIO_LABELS = frozenset({"bio", "biography", "biographie", "about", "about us"})


def _same_first_party(url, expected):
    if not isinstance(url, str) or not isinstance(expected, str):
        return False
    try:
        actual, source = urlsplit(url), urlsplit(expected)
        return bool(
            source.scheme == actual.scheme == "https"
            and source.hostname and source.netloc.casefold() == actual.netloc.casefold()
            and not actual.username and not actual.password and not source.username
            and not source.password and not actual.fragment and not actual.query
            and actual.path != source.path
        )
    except ValueError:
        return False


class _BioLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a":
            label = words(" ".join(self._text))
            if label in BIO_LABELS and isinstance(self._href, str):
                self.links.append(self._href)
            self._href = None
            self._text = []


def linked_official_biography(tour_html, source_url, actual_tour_url):
    """Return exactly one same-host HTTPS biography link, never a search guess."""
    if (not isinstance(tour_html, str) or len(tour_html) > 900_000
            or not isinstance(actual_tour_url, str)
            or actual_tour_url.rstrip("/") != str(source_url).rstrip("/")
            or urlsplit(source_url).scheme != "https"):
        return None
    parser = _BioLinks()
    parser.feed(tour_html)
    permitted = set()
    for link in parser.links:
        resolved = urljoin(source_url, link)
        if _same_first_party(resolved, source_url):
            permitted.add(resolved)
    if len(permitted) != 1:
        return None
    return next(iter(permitted))


class _OfficialBio(HTMLParser):
    """One real document title and visible, individual artist paragraphs."""
    _SKIP_TAGS = {"script", "style", "nav", "aside", "footer", "noscript",
                  "svg", "math", "template", "iframe", "object", "form"}
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}
    _HEAD = {"html", "head", "base", "link", "meta", "title", "script",
             "style", "template", "noscript"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.paragraphs = []
        self._titles = []
        self._title = False
        self._bad_title = False
        self._head_ended = False
        self._p = False
        self._parts = []
        self._bad_p = False
        self._skip = []

    def handle_starttag(self, tag, attrs):
        if self._skip:
            if tag == self._skip[-1][0]:
                name, depth = self._skip[-1]
                self._skip[-1] = (name, depth + 1)
            return
        if self._title:
            self._bad_title = True
            return
        if tag not in self._HEAD:
            self._head_ended = True
        attributes = dict(attrs)
        hidden = ("hidden" in attributes or "inert" in attributes
                  or (attributes.get("aria-hidden") or "").strip().lower() == "true"
                  or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                               attributes.get("style") or "", re.I))
        if tag in self._SKIP_TAGS or hidden:
            if self._p:
                self._bad_p = True
            if tag not in self._VOID:
                self._skip.append((tag, 1))
            return
        if tag == "title":
            if not self._head_ended:
                self._title = True
                self._titles.append("")
            else:
                self._skip.append((tag, 1))
        elif tag == "p":
            self._p = True
            self._parts = []
            self._bad_p = False

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self._skip:
            return
        if self._title:
            self._titles[-1] += data
        elif self._p:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if self._skip:
            name, depth = self._skip[-1]
            if tag == name:
                if depth == 1:
                    self._skip.pop()
                else:
                    self._skip[-1] = (name, depth - 1)
            return
        if self._title:
            if tag == "title":
                self._title = False
            else:
                self._bad_title = True
            return
        if tag in {"head", "body", "html"}:
            self._head_ended = True
        if tag == "p" and self._p:
            if not self._bad_p:
                self.paragraphs.append(" ".join(" ".join(self._parts).split())[:1400])
            self._parts = []
            self._p = False

    def close(self):
        super().close()
        if (not self._title and not self._bad_title and len(self._titles) == 1
                and len(self._titles[0]) <= 1000
                and "<" not in self._titles[0] and ">" not in self._titles[0]):
            self.title = self._titles[0]


def direct_artist_description(html, name):
    """Read a named, explicit self-description on an already fetched page.

    This is a research hint only. Do not infer genre from tour bills, venue
    names, influences, keywords, metadata or another artist's description.
    Unlike a linked biography, a homepage need not have a separate Bio URL.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 600_000:
        raise ValueError("Unsafe artist page")
    target = words(name)
    if not target:
        raise ValueError("Missing artist identity")
    parser = _OfficialBio()
    parser.feed(html)
    parser.close()
    if not re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)",
                     words(parser.title)):
        raise ValueError("Artist absent from page title")
    # A complete grammatical assertion about this exact artist is required.
    # Generic punk/metal is acceptable ONLY in this explicit artist context.
    labels = sorted(set(BIO_GENRES) | {"metal", "punk"},
                    key=lambda value: (-len(value), value))
    genre_pattern = "|".join(re.escape(label) for label in labels)
    # Recognize a complete conjunction of explicit styles, not a substring
    # of a genre or an influence list. Every item must match the vocabulary.
    genre_list = rf"(?:{genre_pattern})(?: (?:and|et)(?: de| du| d)? (?:{genre_pattern}))*"
    suffix = r"(?: (?:from|based in|formed in|originaire de|forme en|base a|basee a) [a-z0-9 ]{1,100})?"
    patterns = (
        rf"{re.escape(target)} (?:is|are) (?:an? |the )?"
        rf"({genre_list}) (?:band|group|duo|trio|artist|musician)" + suffix,
        rf"{re.escape(target)} (?:est|sont) (?:un |une |le |la )?"
        rf"(?:groupe|duo|trio|artiste|musicien) (?:de |du |d )?"
        rf"({genre_list})" + suffix,
        # Explicit relative clauses / participles describing the named
        # performer, rather than a guest, influence, review or tour bill.
        # No wildcard adjectives or free text between the subject and genre.
        rf"{re.escape(target)} (?:is|are) (?:an? |the )?"
        rf"(?:band|group|duo|trio|artist|musician) "
        rf"(?:playing|performing|that (?:plays|play|performs|perform)) "
        rf"({genre_list})" + suffix,
        rf"{re.escape(target)} (?:est|sont) (?:un |une |le |la )?"
        rf"(?:groupe|duo|trio|artiste|musicien) "
        rf"(?:qui (?:joue|jouent|pratique|pratiquent)|jouant|pratiquant) "
        rf"(?:du |de la |de l |de |le |la |l )?({genre_list})" + suffix,
        # Explicit named performance style, not an event-wide tag or an
        # association with another artist. The entire sentence must match.
        rf"{re.escape(target)} (?:plays|play|performs|perform) ({genre_list})",
        rf"{re.escape(target)} (?:joue|jouent|pratique|pratiquent) (?:du |de la |de l |de )?({genre_list})",
    )
    found = set()
    for paragraph in parser.paragraphs[:4]:
        for sentence in re.split(r"[.!?;\n]+", paragraph[:650]):
            normalized = words(sentence)
            if (NEGATION.search(normalized) or re.search(
                    r"\b(?:tribute|hommage|influence|influenced|influences|inspire|inspiree)\b",
                    normalized)):
                continue
            for pattern in patterns:
                match = re.fullmatch(pattern, normalized)
                if match:
                    found.update(re.split(r" (?:and|et)(?: de| du| d)? ", match.group(1)))
    if not found:
        raise ValueError("No explicit individual artist self-description")
    return [label.title() for label in sorted(found)]


def verify_official_biography(source, catalogue, bio_html, actual_bio_url,
                              biography_link, checked_at):
    """Conservative *artist-only* genre evidence from a linked first-party bio."""
    if (not isinstance(checked_at, dt.date)
            or not isinstance(source, dict)
            or source.get("sourceRole") != "artist_official"
            or source.get("enabled") is not True
            or not isinstance(bio_html, str) or not 0 < len(bio_html) <= 600_000
            or biography_link != actual_bio_url
            or not _same_first_party(actual_bio_url, source.get("url"))):
        raise ValueError("Biographie non officielle ou redirection ambiguë")
    artist_id = source.get("artistId")
    if not isinstance(catalogue, dict) or not isinstance(catalogue.get("artists"), list):
        raise ValueError("Catalogue artiste invalide")
    matches = [a for a in catalogue["artists"]
               if isinstance(a, dict) and a.get("id") == artist_id]
    if len(matches) != 1:
        raise ValueError("Artiste absent ou ambigu")
    aliases, collision = knowledge._aliases(catalogue)
    artist = matches[0]
    known_names = {words(x) for x in
                   [artist.get("name"), *(artist.get("aliases") or [])]
                   if isinstance(x, str) and words(x)}
    if (not known_names or any(x in collision or aliases.get(x) != artist_id
                               for x in known_names)):
        raise ValueError("Alias artiste ambigu")
    parser = _OfficialBio()
    parser.feed(bio_html)
    parser.close()
    title = words(parser.title)
    if not any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", title)
               for n in known_names):
        raise ValueError("La biographie ne nomme pas cet artiste")
    evidence = []
    # Only the opening artist self-description, NEVER pages of influences,
    # recommendations, labels or historical concerts.
    for paragraph in parser.paragraphs[:4]:
        normalized = words(paragraph[:650])
        if not any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", normalized)
                   for n in known_names):
            continue
        for genre in BIO_GENRES:
            for match in re.finditer(r"(?<!\w)" + re.escape(genre) + r"(?!\w)",
                                     normalized):
                before = normalized[max(0, match.start() - 65):match.start()]
                if not BIO_CONTEXT.search(before) or NEGATION.search(before[-28:]):
                    continue
                if genre not in evidence:
                    evidence.append(genre)
    if not evidence:
        raise ValueError("Genre individuel explicite non corroboré")
    return {
        "schema": knowledge.SCHEMA,
        "artistId": artist_id,
        "artistName": artist["name"],
        "genres": [g.title() for g in evidence],
        "sourceUrl": actual_bio_url,
        "sourceTourUrl": source["url"],
        "verifiedAt": checked_at.isoformat(),
        "evidenceKind": "first-party-artist-visible-linked-bio",
        "scope": "individual_artist_not_event",
        "publicationAllowed": False,
        "approvalsProposed": 0,
        "eventDateLocationAndLineupProved": False,
    }
