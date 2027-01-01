"""Offline reader for the organizer's single-page Alcatraz history.

Source: https://alcatraz.be/en/history (reviewed 2027-01-01).
Each year has a div.card-body containing h2.card-title and p.card-text.
Recent editions link artist labels; older editions use plain text. The 2020
card is empty. Results are nominations only, never proof of performance,
identity, genre or admission. No network or storage authority here.
"""
import datetime as dt
from html.parser import HTMLParser
import re

MAX_HTML = 400_000
MAX_EDITION_NAMES = 1000
MAX_EDITION_YEARS = 100
MAX_TOTAL_NAMES = 10_000


def require(ok):
    if not ok:
        raise ValueError("Invalid Alcatraz history document")


class HistoryCards(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.card = None
        self.field = None
        self.link = False
        self.cards = []

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag in {"script", "style", "template", "noscript", "nav", "footer"}:
                self.hidden.append(tag)
            return
        if tag in {"script", "style", "template", "noscript", "nav", "footer"}:
            require(self.card is None)
            self.hidden.append(tag)
            return
        classes = set((dict(attrs).get("class") or "").split())
        if self.card is None:
            if tag == "div" and "card-body" in classes:
                self.card = {}
            return
        if self.field == "p" and tag == "a":
            require(not self.link)
            self.link = True
        elif self.field is None and tag in {"h2", "p"}:
            expected = "card-title" if tag == "h2" else "card-text"
            require(expected in classes and tag not in self.card
                    and (tag != "p" or "h2" in self.card))
            self.field = tag
            self.card[tag] = []
        else:
            require(False)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if self.card is None:
            return
        if tag == "a" and self.link:
            self.link = False
        elif tag == self.field:
            require(not self.link)
            self.field = None
        elif tag == "div" and self.field is None:
            require(set(self.card) == {"h2", "p"})
            self.cards.append(tuple(" ".join("".join(self.card[key]).split())
                                    for key in ("h2", "p")))
            self.card = None
        else:
            require(False)

    def handle_data(self, data):
        if not self.hidden and self.card is not None:
            if self.field:
                self.card[self.field].append(data)
            else:
                require(not data.strip())


def editions(html, today):
    """Return {year: original labels}, excluding empty/current/future editions."""
    require(type(today) is dt.date and isinstance(html, str)
            and 0 < len(html.encode("utf-8")) <= MAX_HTML)
    parser = HistoryCards()
    parser.feed(html)
    parser.close()
    require(parser.card is None and not parser.hidden
            and 1 <= len(parser.cards) <= MAX_EDITION_YEARS)
    result, seen = {}, set()
    for year_text, text in parser.cards:
        require(re.fullmatch(r"[0-9]{4}", year_text))
        year = int(year_text)
        require(2008 <= year <= 2100 and year not in seen)
        seen.add(year)
        if not text:
            # Empty 2020 is explicitly observed, not a missing roster to infer.
            require(year == 2020 or year >= today.year)
            continue
        if year >= today.year:
            continue
        # The observed separator is whitespace / whitespace, with an optional
        # trailing slash. AC/DC and other labels containing a slash stay intact.
        if text.endswith(" /"):
            text = text[:-2]
        names = [name.strip() for name in re.split(r"(?<=\s)/(?=\s)", text)]
        require(2 <= len(names) <= MAX_EDITION_NAMES
                and all(1 <= len(n) <= 160 and not any(ord(c) < 32 or ord(c) == 127 for c in n)
                        for n in names))
        result[year] = list(dict.fromkeys(names))
    require(result and sum(map(len, result.values())) <= MAX_TOTAL_NAMES)
    return dict(sorted(result.items()))
