"""Read-only artist-name observations from explicit festival programme cards.

No network, no OCR, no event or roster publication authority. A caller must
independently establish the edition and official source before using these
observations. Names are not inferred from arbitrary paragraphs or logos
outside a programme. A later publisher must independently validate evidence.
"""
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import urlsplit

MAX_HTML = 1_400_000
MAX_NODES = 30_000
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"}
HIDDEN = {"head", "script", "style", "noscript", "template", "svg", "iframe",
          "nav", "footer", "aside", "form"}
PROGRAMME = {"programmation", "program", "programme", "lineup", "line-up"}
CARDS = {"artist-card", "band-card", "performer-card", "artiste-card",
         "groupe-card", "artist-item", "band-item", "performer-item"}
NAMES = {"artist-name", "band-name", "performer-name", "artiste-name",
         "groupe-name", "artiste-nom", "nom-artiste"}
MUSIC_HOSTS = {"open.spotify.com", "music.apple.com", "bandcamp.com",
               "soundcloud.com", "www.deezer.com", "deezer.com"}
PLACEHOLDER = re.compile(
    r"^(?:logo|image|photo|illustration|artiste|groupe|artist|band|"
    r"a venir|coming soon|tba|tbc|more artists|prochaine annonce|"
    r"d autres noms|partenaires?|sponsors?)\b", re.I)


def key(value):
    text = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in text if c.isalnum() and not unicodedata.combining(c))


def tokens(attrs):
    return set(re.findall(r"[a-z0-9_-]+",
                          (attrs.get("id", "") + " " + attrs.get("class", "")).lower()))


def clean_name(value):
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    plain = "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                    if not unicodedata.combining(c))
    plain = re.sub(r"[^\w]+", " ", plain).strip()
    if (not 2 <= len(key(value)) <= 90 or len(value) > 120
            or len(value.split()) > 10 or PLACEHOLDER.search(plain)
            or re.search(r"https?://|@\w|[\r\n]", value)
            or re.search(r"\.(?:png|jpe?g|svg|webp)$", value, re.I)):
        return None
    return value


class Node:
    def __init__(self, tag, attrs, hidden=False):
        self.tag, self.attrs, self.hidden = tag, attrs, hidden
        self.children = []
        self.parts = []

    def walk(self):
        stack = [self]
        while stack:
            node = stack.pop()
            if node.hidden:
                continue
            yield node
            stack.extend(reversed(node.children))

    def text(self):
        return " ".join(" ".join(part for node in self.walk()
                                for part in node.parts).split())


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {})
        self.stack = [self.root]
        self.count = 0

    def handle_starttag(self, tag, attrs):
        self.count += 1
        if self.count > MAX_NODES or len(self.stack) > 150:
            raise ValueError("HTML programme too complex")
        attrs = {k: v or "" for k, v in attrs}
        hidden = (self.stack[-1].hidden or tag in HIDDEN or "hidden" in attrs
                  or attrs.get("aria-hidden", "").lower() == "true"
                  or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                               attrs.get("style", ""), re.I) is not None)
        node = Node(tag, attrs, hidden)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not self.stack[-1].hidden:
            self.stack[-1].parts.append(data)


def music_link(node):
    if node.tag != "a":
        return False
    try:
        url = urlsplit(node.attrs.get("href", ""))
        host = url.hostname or ""
        return (url.scheme == "https" and not url.username and not url.password
                and (host in MUSIC_HOSTS or host.endswith(".bandcamp.com"))
                and bool(url.path.strip("/")))
    except ValueError:
        return False


def listening_name(node):
    """Explicit named artist link, not an album, playlist or free-text link."""
    if not music_link(node):
        return None
    url = urlsplit(node.attrs.get("href", ""))
    if (url.hostname != "open.spotify.com"
            or not re.fullmatch(r"/(?:intl-[a-zA-Z-]+/)?artist/[A-Za-z0-9]+/?",
                                url.path)):
        return None
    label = node.attrs.get("aria-label", "")
    match = re.fullmatch(r"\s*(?:écouter|ecouter|listen to)\s+(.+?)\s*",
                         label, re.I)
    return clean_name(match[1]) if match else None


def card_name(card):
    nodes = list(card.walk())
    explicit = bool(tokens(card.attrs) & CARDS)
    # Generic semantic article/list item cards need an actual listening link.
    if not explicit and not any(music_link(n) for n in nodes):
        return None
    # Prefer dedicated name fields; a logo is a second independent display
    # representation, not an instruction to fetch or recognize its image.
    labels = [clean_name(n.text()) for n in nodes
              if tokens(n.attrs) & NAMES]
    if not any(labels):
        labels = [clean_name(n.text()) for n in nodes
                  if n.tag in {"h2", "h3", "h4", "h5", "h6"}]
    alts = [clean_name(n.attrs.get("alt")) for n in nodes if n.tag == "img"]
    candidates = {}
    for value in labels + alts:
        if value:
            candidates.setdefault(key(value), value)
    # A named listening link can corroborate an otherwise unmarked text
    # label in a CMS card. It cannot supply a name by itself: require the
    # exact standalone visible name, or the already observed logo/title.
    listening = {key(value): value for node in nodes
                 if (value := listening_name(node))}
    if len(listening) > 1:
        return None
    if listening:
        named_key = next(iter(listening))
        if candidates and named_key not in candidates:
            return None
        if not candidates:
            for node in nodes:
                if node.tag not in {"div", "span", "strong", "b", "p"}:
                    continue
                value = clean_name(node.text())
                if value and key(value) == named_key:
                    candidates.setdefault(named_key, value)
    # A card with two different plausible names is ambiguous, not two artists.
    return next(iter(candidates.values())) if len(candidates) == 1 else None


def read_artist_cards(html, known_names=(), *, edition_year=None):
    """Return bounded observations; no edition date or publication certified.

    An explicit programme scope and at least two previously known artist
    anchors (or the only known name for a one-artist roster) are required.
    This intentionally does not try to discover a roster from arbitrary
    paragraphs or infer artist identities from image filenames.
    """
    if not isinstance(html, str) or not 0 < len(html) <= MAX_HTML:
        return []
    if not isinstance(known_names, (tuple, list)) or not known_names:
        return []
    if any(not isinstance(n, str) or not key(n) for n in known_names):
        return []
    parser = Parser()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, RecursionError):
        return []
    scopes = [n for n in parser.root.walk()
              if n.tag in {"main", "section", "div", "article"}
              and tokens(n.attrs) & PROGRAMME]
    if len(scopes) != 1:
        return []
    if edition_year is not None:
        # A publisher can require an explicitly dated programme label. The
        # exact event dates and identity are checked separately by the caller.
        if type(edition_year) is not int or not 2020 <= edition_year <= 2049:
            return []
        labelled_years = set()
        for node in scopes[0].walk():
            if node.tag not in {"h1", "h2", "h3", "h4", "h5", "h6",
                                "div", "span", "p", "strong"}:
                continue
            label = node.text()
            if len(label) > 60:
                continue
            match = re.fullmatch(
                r"\s*(?:programmation|programme|program|line[\s-]?up|affiche)"
                r"\s*[:–—-]?\s*(20[2-4]\d)\s*", label, re.I)
            if match:
                labelled_years.add(int(match[1]))
        if labelled_years != {edition_year}:
            return []
    found = {}
    for card in scopes[0].walk():
        if card is scopes[0]:
            continue
        if not (tokens(card.attrs) & CARDS or card.tag in {"article", "li"}):
            continue
        value = card_name(card)
        if value:
            found.setdefault(key(value), value)
    known = {key(n) for n in known_names}
    if len(known & set(found)) < min(2, len(known)) or len(found) > 150:
        return []
    return [{"name": value, "already_known": normalized in known,
             "evidence_kind": "visible-programme-card",
             "publication_authorized": False}
            for normalized, value in found.items()]
