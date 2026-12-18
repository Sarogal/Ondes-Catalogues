"""One-request, count-only diagnostic of pinned Motocultor 2023–2025 lists.

No artist export, registry write, performance proof, slot or admission.
Other years (including cancelled 2020) are intentionally outside scope.
"""
import argparse
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from automation.concerts.festival_music_encyclopedia import name_key

TITLE = "Liste des programmations du Motocultor Festival"
REVISION = 239388857
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=" + str(REVISION)
API = "https://fr.wikipedia.org/w/api.php"
MAX_BYTES = 16_000_000
USER_AGENT = "GrossesOndesArchiveReview/1.0 (https://github.com/Sarogal/Ondes-Catalogues)"
DATES = {2023: 17, 2024: 15, 2025: 14}
DAYS = ("jeudi", "vendredi", "samedi", "dimanche")
CANCELLATION = re.compile(r"annul\w*|remplac\w*|auraient\s+d[ûu]\s+jouer", re.I)
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
UNSAFE = {"s", "strike", "del", "script", "style", "template", "iframe", "noscript"}


def compact(parts):
    return " ".join("".join(parts).split())


def hidden(attrs):
    return ("hidden" in attrs or attrs.get("aria-hidden") == "true"
            or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                              attrs.get("style", ""), re.I)))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected API redirect")


def request_url():
    return API + "?" + urlencode({
        "action": "parse", "oldid": str(REVISION), "prop": "text|revid",
        "format": "json", "formatversion": "2", "maxlag": "5",
    })


def response_snapshot(body):
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX_BYTES:
        raise ValueError("Unexpected response size")
    data = json.loads(body)
    if not isinstance(data, dict) or any(k in data for k in ("error", "errors", "warnings")):
        raise ValueError("API error or warning")
    record = data.get("parse")
    if (not isinstance(record, dict) or record.get("title") != TITLE
            or type(record.get("revid")) is not int or record["revid"] != REVISION
            or not isinstance(record.get("text"), str)):
        raise ValueError("Unexpected article/revision")
    raw = record["text"].encode("utf-8")
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Unexpected HTML size")
    return raw


class EditionLists(HTMLParser):
    """Capture only list items under exact edition headings; never parse prose."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading = None
        self.year = None
        self.seen = set()
        self.rows = {year: [] for year in DATES}
        self.paragraphs = {year: [] for year in DATES}
        self.li = None
        self.p = None
        self.skip = []
        self.held = False

    def handle_starttag(self, tag, attrs):
        attrs = {k: v or "" for k, v in attrs}
        classes = set(attrs.get("class", "").split())
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.append(tag)
            return
        if tag in {"sup", "span"} and ("reference" in classes or
                                       "mw-editsection" in classes or
                                       "mw:Extension/ref" in attrs.get("typeof", "")):
            self.skip.append(tag)
            return
        if tag in HEADINGS:
            if self.heading is not None or self.li is not None or self.p is not None:
                raise ValueError("Nested heading or unclosed item")
            self.year = None
            self.heading = (tag, [], hidden(attrs))
            return
        if self.heading is not None:
            if tag in UNSAFE or hidden(attrs):
                raise ValueError("Uncertain heading")
            return
        if self.year is None:
            return
        if tag == "li":
            if self.li is not None or self.p is not None:
                raise ValueError("Nested list or paragraph")
            self.li = []
            self.held = hidden(attrs)
        elif tag == "p" and self.li is None:
            if self.p is not None:
                raise ValueError("Nested paragraph")
            self.p = []
        elif tag in {"table", "script", "style", "template", "iframe", "noscript"}:
            raise ValueError("Unexpected markup in selected edition")
        elif self.li is not None:
            if tag in UNSAFE or tag == "sup" or hidden(attrs):
                self.held = True
            if tag == "br":
                self.li.append(" ")

    def handle_data(self, data):
        if self.skip:
            return
        if self.heading is not None:
            self.heading[1].append(data)
        elif self.li is not None:
            self.li.append(data)
        elif self.p is not None:
            self.p.append(data)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if self.heading is not None and tag == self.heading[0]:
            match = re.fullmatch(r"édition\s+(202[3-5])", compact(self.heading[1]), re.I)
            if tag == "h3" and match:
                year = int(match.group(1))
                if year in self.seen or self.heading[2]:
                    raise ValueError("Duplicate or hidden selected edition")
                self.seen.add(year)
                self.year = year
            self.heading = None
        elif tag == "li" and self.li is not None:
            self.rows[self.year].append((compact(self.li), self.held))
            self.li = None
        elif tag == "p" and self.p is not None:
            paragraph = compact(self.p)
            if paragraph:
                self.paragraphs[self.year].append(paragraph)
            self.p = None


def diagnostic(body, today):
    raw = response_snapshot(body)
    parser = EditionLists()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if (parser.seen != set(DATES) or parser.heading is not None
            or parser.li is not None or parser.p is not None or parser.skip):
        raise ValueError("Incomplete selected edition inventory")
    all_keys, edition_rows = set(), []
    for year, day in sorted(DATES.items()):
        start = dt.date(year, 8, day)
        end = start + dt.timedelta(days=3)
        if type(today) is not dt.date or end >= today:
            raise ValueError("Nonhistorical edition")
        rows = parser.rows[year]
        if len(rows) != 4:
            raise ValueError("Expected exactly four daily lists")
        inventory, counts, holds = set(), [], 0
        for i, (row, held) in enumerate(rows):
            prefix = rf"{DAYS[i]}\s+{day+i}\s+août(?:\s+{year})?\s*:\s*(.+)"
            match = re.fullmatch(prefix, row, re.I)
            if not match or held or CANCELLATION.search(row):
                raise ValueError("Unexpected date/day or uncertain daily list")
            # Delimiters differ by edition. In slash years, preserve commas
            # inside names. Never split ampersands or hyphens.
            value = match.group(1)
            items = re.split(r",\s+", value) if year == 2023 else re.split(r"\s+/\s+", value)
            if not 2 <= len(items) <= 200:
                raise ValueError("Unexpected daily list size")
            for item in items:
                key = name_key(item)
                if not key:
                    raise ValueError("Invalid source token")
                # Count possible editorial holds, without rewriting the source.
                holds += int("(" in item or ")" in item or item.endswith("."))
                inventory.add(key)
            counts.append(len(items))
        all_keys.update(inventory)
        edition_rows.append({"year": year, "startDate": start.isoformat(), "endDate": end.isoformat(),
                             "dailyTokenCounts": counts, "distinctTokens": len(inventory),
                             "possibleEditorialHolds": holds,
                             "otherParagraphs": len(parser.paragraphs[year]),
                             "paragraphsWithCancellationTerms": sum(bool(CANCELLATION.search(p))
                                                                   for p in parser.paragraphs[year])})
    return {"schema": "grossesondes.music.motocultor-archive-probe.v1",
            "source": SOURCE, "htmlSha256": hashlib.sha256(raw).hexdigest(),
            "editions": edition_rows, "distinctTokensAcrossEditions": len(all_keys),
            "requiresEditorialReview": True, "performanceVerified": False,
            "publicationAllowed": False, "approvalsProposed": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response", type=Path)
    source.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        if args.fetch:
            req = Request(request_url(), headers={"User-Agent": USER_AGENT,
                                                  "Accept": "application/json"})
            with build_opener(NoRedirect()).open(req, timeout=20) as response:
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Unexpected API content type")
                body = response.read(MAX_BYTES + 1)
        else:
            with args.response.open("rb") as stream:
                body = stream.read(MAX_BYTES + 1)
        print(json.dumps(diagnostic(body, dt.date.today()), sort_keys=True))
    except (OSError, ValueError, UnicodeError, RecursionError, KeyError):
        raise SystemExit("Motocultor diagnostic held; no retry, artist export or import")


if __name__ == "__main__":
    main()
