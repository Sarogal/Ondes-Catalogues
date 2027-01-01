"""Party.San annual bands pages: discovery only, not performance or genre proof."""
import datetime as dt
from html.parser import HTMLParser
import re


class Cards(HTMLParser):
    """Read linked level-three headings and text up to the next heading."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.heading = None
        self.name = []
        self.body = []
        self.linked = False
        self.rows = []

    def finish(self):
        if self.name and self.linked:
            self.rows.append((" ".join("".join(self.name).split()),
                              " ".join(" ".join(self.body).split())))
        self.name, self.body, self.linked = [], [], False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "template", "nav"}:
            self.hidden += 1
        if self.hidden:
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.finish()
            self.heading = tag
        elif tag == "a" and self.heading == "h3" and dict(attrs).get("href"):
            self.linked = True

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "template", "nav"}:
            self.hidden = max(0, self.hidden - 1)
        if not self.hidden and tag == self.heading:
            self.heading = None

    def handle_data(self, data):
        if self.hidden:
            return
        if self.heading == "h3":
            self.name.append(data)
        elif self.name and self.heading is None:
            self.body.append(data)


def roster(html, year):
    from scripts.music_festival_archive_engine import label, require, MAX_NAMES
    reader = Cards()
    reader.feed(html)
    reader.close()
    reader.finish()
    names, cancelled = [], set()
    for name, body in reader.rows:
        if not re.search(r"\bStyle\s*:", body, re.I):
            continue
        require(label(name))
        if re.search(r"\b(?:has cancelle?d|has canceled|cancelled|canceled)\b", body, re.I):
            cancelled.add(name.casefold())
            continue
        dates = re.findall(r"\badded on\s*:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\b", body, re.I)
        require(len(dates) == 1)
        day, month, raw_year = map(int, dates[0])
        require(dt.date(raw_year, month, day).year in (year-1, year))
        # A performance description is not an alias or artist identity.
        if not re.search(r"\bplays\b|\btribute to\b|\bfeat\.", name, re.I):
            names.append(name)
    names = list(dict.fromkeys(n for n in names if n.casefold() not in cancelled))
    require(1 <= len(names) <= MAX_NAMES)
    return names
