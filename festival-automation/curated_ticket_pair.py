"""Reviewed institution -> exact organizer ticket: bounded, offline evidence.

No network, publication, admission or source-independence authority. This
contract is reusable by an independent Publisher recheck of both fresh pages;
private observations are merely selectors and never evidence for publication.
"""
import re
from curated_future_lead_watch import (
    _VisibleBody, _day_bill_dates, _day_bill_names, WEEKDAYS,
    visible_day_bill, validated_day_bill,
)
from source_qualification import normalized

MONTHS = ("janvier", "fevrier", "mars", "avril", "mai", "juin",
          "juillet", "aout", "septembre", "octobre", "novembre", "decembre")
CANCEL = re.compile(r"\b(?:annule|annulee|reporte|reportee|cancelled|postponed)\b")
TICKET_LABEL = re.compile(r"\b(?:billetterie|reservation|reserver|reservez|tickets?)\b")
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


class _Article(_VisibleBody):
    """Only visible headings, list items and anchors, in document order."""

    def __init__(self):
        super().__init__()
        self.frames = []
        self.blocks = []
        self.links = []
        self.heading_spans = {}

    def handle_starttag(self, tag, attrs):
        if tag in ("nav", "footer", "aside", "header"):
            attrs = list(attrs) + [("hidden", "")]
        super().handle_starttag(tag, attrs)
        if (tag in HEADINGS | {"li", "ul", "ol", "a"}
                and self.stack and not self.stack[-1][1]):
            self.frames.append((len(self.stack), tag, dict(attrs), [], len(self.parts)))
            if tag in ("ul", "ol"):
                self.blocks.append(("list", ""))

    def handle_data(self, value):
        super().handle_data(value)
        if not self.stack or not self.stack[-1][1]:
            for _, _, _, parts, _ in self.frames:
                parts.append(value)

    def handle_endtag(self, tag):
        depth = len(self.stack)
        super().handle_endtag(tag)
        while self.frames and self.frames[-1][0] > len(self.stack):
            level, kind, attrs, parts, start = self.frames.pop()
            if level != depth or kind != tag:
                # A malformed or implicitly closed proof block is not usable.
                self.blocks.append(("invalid", ""))
                continue
            value = " ".join(" ".join(parts).split())
            if kind in HEADINGS or kind == "li":
                if kind in HEADINGS:
                    self.heading_spans[len(self.blocks)] = (start, len(self.parts))
                self.blocks.append((kind, value))
            elif kind in ("ul", "ol"):
                self.blocks.append(("endlist", ""))
            elif kind == "a":
                self.links.append((attrs.get("href"), value))


def _contains(text, phrase):
    return bool(phrase and re.search(r"(?<![a-z0-9])" + re.escape(phrase)
                                    + r"(?![a-z0-9])", text))


def institution_day_bill(lead, institution_url, html):
    """Exact daily headings/lists + advertised total + visible ticket link.

    Caller must supply the institution URL from a reviewed registry, never
    from private memory or the page itself. No link is followed here.
    """
    days = _day_bill_dates(lead)
    if not days or not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    try:
        p = _Article()
        p.feed(html)
        p.close()
        if p.frames or len(p.parts) >= 16000 or len(p.blocks) > 500:
            return None
        text = normalized(" ".join(p.parts))
        if CANCEL.search(text) or not all(_contains(text, phrase) for phrase in (
                normalized(lead["name"]), lead["date_phrase"], normalized(lead["city_hint"]))):
            return None
        if not any(href == lead["source_url"] and TICKET_LABEL.search(normalized(label))
                   for href, label in p.links):
            return None
        if any(kind == "invalid" for kind, _ in p.blocks):
            return None
        # Match the announced total in the programme INTRO, not a day's
        # narrative ("four other bands") or practical information elsewhere.
        programme = [i for i, (kind, label) in enumerate(p.blocks)
                     if kind in HEADINGS and normalized(label) ==
                     f"programmation {days[0].year}"]
        if len(programme) != 1:
            return None
        result = []
        last_index = programme[0]
        first_index = None
        day_headers = []
        for day in days:
            title = f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month-1]} {day.year}"
            indexes = [i for i, (kind, label) in enumerate(p.blocks)
                       if kind in HEADINGS and normalized(label) == title]
            if len(indexes) != 1 or indexes[0] <= last_index:
                return None
            last_index = indexes[0]
            day_headers.append(last_index)
            if first_index is None:
                first_index = last_index
            # A subordinate heading and a paragraph may introduce the bill.
            # Accept exactly one flat list in this day's own heading section,
            # never a list attached to the following equal/higher heading.
            level = int(p.blocks[last_index][0][1])
            end = next((i for i in range(last_index + 1, len(p.blocks))
                        if p.blocks[i][0] in HEADINGS and
                        int(p.blocks[i][0][1]) <= level), len(p.blocks))
            lists = [i for i in range(last_index + 1, end)
                     if p.blocks[i][0] == "list"]
            if len(lists) != 1:
                return None
            i = lists[0] + 1
            names = []
            while i < end and p.blocks[i][0] == "li":
                names.append(p.blocks[i][1])
                i += 1
            if i >= end or p.blocks[i][0] != "endlist" or not _day_bill_names(names):
                return None
            result.append({"date_hint": day.isoformat(), "artist_names": names})
        # The days must be the contiguous peer headings of the programme.
        # Reject intervening or extra dated sections, not unrelated H3 headings.
        peer_level = int(p.blocks[day_headers[0]][0][1])
        if any(int(p.blocks[i][0][1]) != peer_level for i in day_headers):
            return None
        peers = [i for i in range(first_index, day_headers[-1] + 1)
                 if p.blocks[i][0] in HEADINGS and int(p.blocks[i][0][1]) <= peer_level]
        if peers != day_headers:
            return None
        extra = next((label for kind, label in p.blocks[day_headers[-1]+1:]
                      if kind in HEADINGS and int(kind[1]) <= peer_level), "")
        if re.match(r"^(?:" + "|".join(WEEKDAYS) + r")\s+\d", normalized(extra)):
            return None
        intro = normalized(" ".join(p.parts[
            p.heading_spans[programme[0]][1]:p.heading_spans[first_index][0]]))
        unique = {normalized(n) for row in result for n in row["artist_names"]}
        count = sum(len(row["artist_names"]) for row in result)
        totals = {int(n) for n in re.findall(r"\b([0-9]{1,3})\s+(?:groupes|artistes)\b", intro)}
        words = ("un", "deux", "trois", "quatre", "cinq", "six", "sept",
                 "huit", "neuf", "dix", "onze", "douze", "treize", "quatorze",
                 "quinze", "seize")
        # Written counts are only useful when explicitly attached to a plural
        # roster noun; ignore the generic singular noun in other descriptions.
        for number, word in enumerate(words[1:], 2):
            if re.search(r"\b" + word + r"\s+(?:groupes|artistes)\b", intro):
                totals.add(number)
        if count != len(unique) or totals != {count}:
            return None
        return validated_day_bill(dict(lead, source_url=institution_url), {
            "source_url": institution_url, "days": result,
            "review_only": True, "publication_authorized": False,
        })
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return None


def matching_day_bills(lead, institution_url, primary, institution):
    """Compare exact days and normalized names, never union mismatched lists."""
    primary = validated_day_bill(lead, primary)
    institution = validated_day_bill(dict(lead, source_url=institution_url), institution)
    if primary is None or institution is None:
        return None
    for a, b in zip(primary["days"], institution["days"]):
        if {normalized(n) for n in a["artist_names"]} != {normalized(n) for n in b["artist_names"]}:
            return None
    return {"days": primary["days"], "sources": [lead["source_url"], institution_url],
            "review_only": True, "publication_authorized": False,
            "independent_publisher_verified": False}


def paired_day_bill(lead, institution_url, ticket_html, institution_html):
    """Pure fresh-page contract; no inherited state or authorized public row."""
    return matching_day_bills(
        lead, institution_url, visible_day_bill(lead, ticket_html),
        institution_day_bill(lead, institution_url, institution_html))

