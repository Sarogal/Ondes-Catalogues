"""Qualify a freshly discovered organizer event page for private review.

No network, no catalogue mutation, no new event identity authorization.
The caller must derive the lead from a fresh registered organizer page.
A future Publisher must independently repeat both source reads and checks.
"""
from datetime import date
import re

from grossesondes_linked_edition_leads import (
    base_name, normalized, same_brand, safe_same_host, date_pairs,
)
from grossesondes_visible_artist_cards import Parser
from grossesondes_official_html_edition import (
    MONTHS, MONTH_WORD, CANCEL, explicit_ranges, dominant_visible_range, fold,
)
from grossesondes_structured_edition import no_same_edition_jsonld_contradiction

WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
WD = "|".join(WEEKDAYS)
REPEATED = re.compile(
    r"(?:(?:du)\s+)?(?P<wd1>" + WD + r")?\s*"
    r"(?P<d1>\d{1,2})\s+(?P<m1>" + MONTH_WORD + r")\s+(?P<y1>20[2-4]\d)"
    r"\s+(?:au|to|[-–—])\s+(?P<wd2>" + WD + r")?\s*"
    r"(?P<d2>\d{1,2})\s+(?P<m2>" + MONTH_WORD + r")\s+(?P<y2>20[2-4]\d)",
    re.I,
)
GENRE = re.compile(r"\b(?:metal|rock|punk|hardcore|metalcore|deathcore|"
                   r"grindcore|stoner|doom|sludge|thrash|gothique|gothic)\b")
AUXILIARY = re.compile(
    r"\b(?:warm up|warmup|after party|afterparty|before party|"
    r"soiree de soutien|billetterie|tickets|annulation|tournee|off festival)\b")


def repeated_period(text):
    match = REPEATED.fullmatch(fold(text).strip())
    if not match:
        return None
    try:
        g = match.groupdict()
        first = date(int(g["y1"]), MONTHS[g["m1"]], int(g["d1"]))
        last = date(int(g["y2"]), MONTHS[g["m2"]], int(g["d2"]))
        if (g["wd1"] and WEEKDAYS[first.weekday()] != g["wd1"]
                or g["wd2"] and WEEKDAYS[last.weekday()] != g["wd2"]
                or first.year != last.year
                or not 0 <= (last - first).days <= 7):
            return False
        return first, last
    except (ValueError, KeyError):
        return False


def detail_periods(nodes, year):
    """Read date-only blocks, not prose, descriptions or prices."""
    periods = set()
    for node in nodes:
        if node.tag not in {"p", "div", "span", "h2", "h3", "h4", "time"}:
            continue
        text = node.text().strip()
        if not 0 < len(text) <= 120:
            continue
        repeated = repeated_period(text)
        if repeated is False:
            return None
        if repeated:
            periods.add(repeated)
            continue
        # A standalone numeric range or explicit compact month range is
        # evidence, never a date embedded in unrelated editorial prose.
        numeric = date_pairs(text)
        if len(numeric) == 1 and re.fullmatch(
                r"\s*\d{1,2}/\d{1,2}/20[2-4]\d\s+(?:au|to|[-–—])\s+"
                r"\d{1,2}/\d{1,2}/20[2-4]\d\s*", text, re.I):
            periods.update(numeric)
            continue
        value = fold(text)
        for begin, end, first, last in explicit_ranges(value, year):
            prefix = value[:begin].strip()
            suffix = value[end:].strip()
            if prefix not in ("", *WEEKDAYS) or suffix:
                continue
            if prefix and WEEKDAYS[first.weekday()] != prefix:
                return None
            periods.add((first, last))
    return periods


def qualify_linked_edition(html, lead, parent, today, permitted):
    """Return a private, independently re-readable exact-date observation."""
    if (not isinstance(html, str) or not 0 < len(html) <= 650_000
            or not isinstance(lead, dict) or not isinstance(parent, dict)
            or lead.get("review_only") is not True
            or lead.get("publication_authorized") is not False
            or lead.get("source_url") != parent.get("officialSite")):
        return None
    try:
        target = lead["detail_url"]
        if safe_same_host(target, lead["source_url"], permitted) != target:
            return None
        first = date.fromisoformat(lead["start_date_hint"])
        last = date.fromisoformat(lead["end_date_hint"])
        if (not date.fromisoformat(today) <= first <= last
                or first.year != last.year or (last - first).days > 7):
            return None
        brand = base_name(parent.get("name", ""))
        title = lead["title_hint"]
        if not same_brand(title, brand):
            return None
        if AUXILIARY.search(normalized(title)[len(brand):]):
            return None
        parser = Parser()
        parser.feed(html)
        parser.close()
        nodes = list(parser.root.walk())
        headings = {normalized(n.text()) for n in nodes if n.tag == "h1"}
        if headings != {normalized(title)}:
            return None
        # Require a festival classification and genre outside the brand.
        # A generic venue agenda, concert or ticket notice is not sufficient.
        visible = normalized(parser.root.text())
        if not re.search(r"\bfestivals?\b", visible):
            return None
        outside_brand = re.sub(
            r"(?<![a-z0-9])" + re.escape(brand) + r"(?![a-z0-9])",
            " ", visible)
        if not GENRE.search(outside_brand):
            return None
        # Cancellation in a title or a short named edition block is a veto.
        for n in nodes:
            if n.tag not in {"h1", "h2", "h3", "p"}:
                continue
            text = fold(n.text())
            if (n.tag == "h1" or (len(text) <= 600 and brand in normalized(text))) and CANCEL.search(text):
                return None
        periods = detail_periods(nodes, first.year)
        if not periods or dominant_visible_range(periods) != (first, last):
            return None
        canonical = brand + " " + str(first.year)
        if not all(no_same_edition_jsonld_contradiction(html, name, first, last)
                   for name in (canonical, title)):
            return None
        return dict(lead, detail_verified=True,
                    qualification="EXACT_LINKED_EDITION_DETAIL",
                    verified_at=today)
    except (ValueError, TypeError, KeyError, RecursionError):
        return None
