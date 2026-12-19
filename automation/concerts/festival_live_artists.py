"""Reuse official festival HTML for private concert and poster research."""
import json
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from automation.concerts import festival_artist_evidence as evidence
from automation.concerts.festival_music_encyclopedia import date, name_key, website

FIELD = "liveFestivalArtistHints"
LIMIT = 5000


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.active = dict(attrs).get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active and len(self.blocks) < 80 and len(data) <= 500000:
            self.blocks.append(data)


def items(value):
    return value if isinstance(value, list) else [value]


def url_hint(value, source):
    if isinstance(value, dict):
        value = value.get("contentUrl") or value.get("url")
    if not isinstance(value, str) or not value.strip() or any(c.isspace() for c in value):
        return None
    target = urljoin(source, value)
    parsed = urlsplit(target)
    if website(target) and parsed.path not in ("", "/") and not parsed.query:
        return target


def collect(html, url, festival, today):
    slug = festival.get("slug")
    start = date(festival.get("startDate"))
    if (slug not in evidence.HOSTS or not start or not website(url)
            or urlsplit(url).hostname not in evidence.HOSTS[slug]
            or urlsplit(url).query or not isinstance(html, str) or len(html) > 2000000):
        return []
    roster = {name_key(n) for n in festival.get("lineup") or [] if name_key(n)}
    if not roster:
        return []
    rows = []
    if slug == "motocultor-festival" and urlsplit(url).path not in ("", "/"):
        try:
            rows = evidence.parse_motocultor_html(
                html, source_url=url, edition_year=int(start[:4]), today=today)
        except ValueError:
            pass
    links = ArtistLinks(url, roster)
    links.feed(html)
    for name, metadata in links.results:
        rows.append(dict(artistName=name, festivalSlug=slug, editionYear=int(start[:4]),
                         sourceUrl=url, observedOn=today.isoformat(), **metadata))
    parser = Scripts()
    parser.feed(html)
    for block in parser.blocks:
        try:
            data = json.loads(block)
        except (ValueError, RecursionError):
            continue
        for root in items(data):
            if not isinstance(root, dict):
                continue
            for event in [root, *items(root.get("@graph"))]:
                if not isinstance(event, dict) or event.get("@type") not in ("Event", "MusicEvent", "Festival"):
                    continue
                when = event.get("startDate")
                if not isinstance(when, str) or when[:10] != start:
                    continue
                for artist in items(event.get("performer")):
                    if not isinstance(artist, dict) or artist.get("@type") != "MusicGroup":
                        continue
                    label = artist.get("name")
                    if name_key(label) not in roster:
                        continue
                    row = dict(artistName=label, festivalSlug=slug, editionYear=int(start[:4]),
                               sourceUrl=url, observedOn=today.isoformat())
                    genres = [g for g in items(artist.get("genre")) if name_key(g)]
                    if genres and name_key(" / ".join(genres)):
                        row["genreLabel"] = " / ".join(genres)
                    country = artist.get("countryOfOrigin")
                    if isinstance(country, dict):
                        country = country.get("name")
                    if name_key(country):
                        row["countryLabel"] = country
                    logos = {url_hint(v, url) for v in items(artist.get("logo"))} - {None}
                    if logos:
                        row["logoUrls"] = sorted(logos)[:5]
                    if set(row) & evidence.OPTIONAL:
                        rows.append(row)
    combined = {}
    conflicts = set()
    for r in rows:
        k = key(r)
        if k[2] not in roster:
            continue
        target = combined.setdefault(k, r.copy())
        for field in evidence.OPTIONAL.intersection(r):
            if field in target and target[field] != r[field]:
                conflicts.add((k, field))
            target[field] = r[field]
    for k, field in conflicts:
        combined[k].pop(field, None)
    return [r for r in combined.values() if set(r) & evidence.OPTIONAL][:500]


def key(row):
    return (row["festivalSlug"], row["editionYear"], name_key(row["artistName"]), row["sourceUrl"])


def merge(previous, rows, today):
    if not isinstance(previous, list) or len(previous) > LIMIT:
        raise ValueError("Invalid live festival memory")
    memory = {key(r): r for r in evidence.validate(
        {"schema": evidence.SCHEMA, "observations": previous}, today)}
    for row in rows:
        valid = evidence.validate_row(row, today)
        k = key(valid)
        if k not in memory and len(memory) >= LIMIT:
            continue
        memory[k] = valid
    return [memory[k] for k in sorted(memory)]


def attach(report, festivals, watch, today):
    if watch.get("schema") != "grossesondes.source-watch.v1":
        raise ValueError("Invalid festival watch")
    rows = merge(watch.get(FIELD, []), [], today)
    roster = {(f.get("slug"), int(f["startDate"][:4]), name_key(n))
              for f in festivals["festivals"] if isinstance(f, dict) and date(f.get("startDate"))
              for n in f.get("lineup") or [] if name_key(n)}
    names = report["festivalNames"]
    for row in names.values():
        row.pop(FIELD, None)
    for r in rows:
        if key(r)[:3] not in roster:
            continue
        ident = evidence.stable_name_key(r["artistName"])
        row = names.get(ident)
        if row and r["festivalSlug"] in row["festivalSlugs"]:
            row.setdefault(FIELD, []).append(r)
    report["counts"]["liveFestivalArtistHints"] = sum(FIELD in row for row in names.values())


class ArtistLinks(HTMLParser):
    """Only explicit artist-specific labels on official roster links."""
    def __init__(self, source, roster):
        super().__init__()
        self.source = source
        self.roster = roster
        self.current = None
        self.results = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.current = None
            href = url_hint(attrs.get("href"), self.source)
            if (href and urlsplit(href).hostname == urlsplit(self.source).hostname
                    and urlsplit(href).path.startswith(("/artiste/", "/artistes/", "/artist/"))):
                self.current = (attrs, [], [])
        if tag == "img" and self.current:
            alt = name_key(attrs.get("alt"))
            target = url_hint(attrs.get("src"), self.source)
            if target and alt:
                self.current[2].append((alt, target))

    def handle_data(self, data):
        if self.current:
            self.current[1].append(data)

    def handle_endtag(self, tag):
        if tag != "a" or not self.current:
            return
        attrs, labels, images = self.current
        self.current = None
        name = " ".join(" ".join(labels).split()) or attrs.get("data-artist")
        if name_key(name) not in self.roster:
            return
        facts = {}
        for source, field in (("data-genre", "genreLabel"), ("data-country", "countryLabel")):
            if name_key(attrs.get(source)):
                facts[field] = attrs[source]
        key_name = name_key(name)
        logos = {target for alt, target in images
                 if alt in {"logo " + key_name, key_name + " logo", "logo de " + key_name}}
        if logos:
            facts["logoUrls"] = sorted(logos)[:5]
        if facts:
            self.results.append((name, facts))
