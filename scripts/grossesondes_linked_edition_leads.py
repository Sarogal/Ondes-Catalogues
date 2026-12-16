"""Discover distinct future edition links from already fetched organizer HTML.

Research only: never fetch a nominated URL here, never authorize publication,
and never reinterpret a previously published edition as a date correction.
"""
from datetime import date
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from grossesondes_visible_artist_cards import Parser

MAX_LEADS = 8
RANGE = re.compile(
    r"(?<!\d)(\d{1,2})/(\d{1,2})/(20[2-4]\d)\s+(?:au|to|[-–—])\s+"
    r"(\d{1,2})/(\d{1,2})/(20[2-4]\d)(?!\d)", re.I)


def normalized(value):
    value = unicodedata.normalize("NFKD", str(value).casefold())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(
        c for c in value if not unicodedata.combining(c))))


def base_name(value):
    return re.sub(r"\s+20[2-4]\d$", "", normalized(value)).strip()


def same_brand(title, brand):
    text = normalized(title)
    return bool(brand and (text == brand or text.startswith(brand + " ")))


def safe_same_host(href, site, permitted):
    try:
        if not isinstance(href, str) or not 0 < len(href) <= 500:
            return None
        raw = urlsplit(href)
        if (raw.scheme not in ("", "https") or raw.query or raw.fragment
                or "%" in href or "\\" in href or ".." in raw.path
                or "//" in raw.path):
            return None
        target = urljoin(site, href)
        a, b = urlsplit(site), urlsplit(target)
        if (a.scheme != "https" or b.scheme != "https"
                or a.hostname != b.hostname or b.username or b.password
                or b.port is not None or not b.path.strip("/")
                or len(b.path) > 320 or not permitted(target)
                or target.rstrip("/") == site.rstrip("/")):
            return None
        return target
    except (ValueError, TypeError):
        return None


def date_pairs(text):
    pairs = set()
    for match in RANGE.finditer(text):
        d1, m1, y1, d2, m2, y2 = map(int, match.groups())
        try:
            first, last = date(y1, m1, d1), date(y2, m2, d2)
        except ValueError:
            return set()
        if first.year != last.year or not 0 <= (last - first).days <= 7:
            return set()
        pairs.add((first, last))
    return pairs


def linked_edition_leads(html, source, parent, published, today, permitted):
    """Review-only links with a visible title and calendar in the SAME anchor.

    Only a registered organizer root and a known brand are used. A sibling
    with the same period or URL is not a new edition. A separate detail
    page must later be re-fetched and independently qualified by the Publisher.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return []
    if not isinstance(parent, dict) or parent.get("officialSite") != source:
        return []
    if not isinstance(published, (list, tuple)):
        return []
    brand = base_name(parent.get("name", ""))
    if len(brand.replace(" ", "")) < 8:
        return []
    try:
        if not permitted(source) or urlsplit(source).path not in ("", "/"):
            return []
        now = date.fromisoformat(today)
        host = urlsplit(source).hostname
        siblings = []
        for row in published:
            if not isinstance(row, dict) or not same_brand(row.get("name", ""), brand):
                continue
            if urlsplit(row.get("officialSite") or "").hostname != host:
                continue
            siblings.append(row)
        parser = Parser()
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return []
    results = {}
    conflicts = set()
    for anchor in parser.root.walk():
        if anchor.tag != "a":
            continue
        target = safe_same_host(anchor.attrs.get("href"), source, permitted)
        if not target:
            continue
        headings = [" ".join(n.text().split()) for n in anchor.walk()
                    if n.tag in {"h2", "h3", "h4", "h5", "h6"}]
        if len(headings) != 1 or not 0 < len(headings[0]) <= 180:
            continue
        title = headings[0]
        if not same_brand(title, brand):
            continue
        pairs = date_pairs(anchor.text())
        if len(pairs) != 1:
            continue
        first, last = next(iter(pairs))
        if not now <= first <= last or first.year > now.year + 2:
            continue
        years = set(re.findall(r"\b20[2-4]\d\b", title))
        if years and years != {str(first.year)}:
            continue
        if re.search(r"\b(?:annule|annulee|reporte|reportee|cancelled|postponed)\b",
                     normalized(anchor.text())):
            continue
        duplicate = False
        for row in siblings:
            if target.rstrip("/") == str(row.get("officialSite") or "").rstrip("/"):
                duplicate = True
                break
            try:
                begin = date.fromisoformat(row["startDate"])
                end = date.fromisoformat(row["endDate"])
            except (KeyError, ValueError, TypeError):
                continue
            if first <= end and begin <= last:
                duplicate = True
                break
        if duplicate:
            continue
        evidence = {"source_url": source, "detail_url": target,
                    "title_hint": title, "start_date_hint": first.isoformat(),
                    "end_date_hint": last.isoformat(),
                    "publication_authorized": False, "review_only": True}
        old = results.get(target)
        if old is not None and old != evidence:
            conflicts.add(target)
        results[target] = evidence
    return [results[url] for url in sorted(results)
            if url not in conflicts][:MAX_LEADS]
