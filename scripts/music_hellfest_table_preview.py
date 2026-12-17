#!/usr/bin/env python3
"""Offline review-only Hellfest running-order extraction from pinned HTML snapshots.

Never downloads, admits, publishes, or writes the musical registry. A reviewer
selects table indices and layout from the exact licensed snapshot. Ambiguous
cells are held, not guessed. The generated JSON is NOT a production archive.
"""
import argparse
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, parse_qs

from automation.concerts.festival_music_encyclopedia import name_key

MAX_BYTES = 12_000_000
DAY = re.compile(r"(?:jeudi|vendredi|samedi|dimanche|lundi|mardi|mercredi)\s+\d{1,2}/\d{1,2}", re.I)
CLOCK = r"(?:[01]?\d|2[0-3])\s*(?:h|:)\s*(?:[0-5]\d|\d)(?!\d)"
TIME = re.compile(CLOCK + r"(?:\s*(?:>|–|—|-|à)\s*(?:" + CLOCK + r"|\?))?", re.I)
WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
CANCELLED = re.compile(r"\b(?:annul[eé]e?s?|cancelled|canceled|pas de rempla[cç]ant|set annul[eé])\b", re.I)


def uncertain_markup(attrs):
    style = (attrs.get("style") or "").lower().replace(" ", "")
    return ("line-through" in style or "display:none" in style
            or "visibility:hidden" in style or "hidden" in attrs
            or (attrs.get("aria-hidden") or "").lower() == "true")
PLACEHOLDER = {"", "-", "—", "–", "n/a", "tba", "tbc", "pause", "surprise",
               "à confirmer", "a confirmer", "annulé", "annule", "concert"}


class Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = self.row = self.cell = None
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            if self.table is not None:
                raise ValueError("Nested tables require editorial review")
            self.table = []
        elif self.table is not None and tag == "tr":
            self.row = []
        elif self.row is not None and tag in ("td", "th"):
            if self.cell is not None:
                raise ValueError("Unclosed table cell")
            self.cell = {"tag": tag, "text": [], "ambiguous": uncertain_markup(attrs),
                         "span": attrs.get("colspan", "1"),
                         "rowspan": attrs.get("rowspan", "1")}
        elif self.cell is not None:
            if uncertain_markup(attrs) or tag in {"script", "style", "template", "iframe", "noscript"}:
                self.cell["ambiguous"] = True
            if tag in {"s", "strike", "del", "sup"}:
                self.skip += 1
            if tag in {"br", "ul", "ol", "li", "p", "div"} and not self.skip:
                self.cell["ambiguous"] = True

    def handle_endtag(self, tag):
        if self.cell is not None and tag in {"s", "strike", "del", "sup"}:
            self.skip = max(0, self.skip - 1)
        elif self.cell is not None and tag in {"td", "th"}:
            self.cell["text"] = " ".join("".join(self.cell["text"]).split())
            self.row.append(self.cell)
            self.cell = None
            self.skip = 0
        elif tag == "tr" and self.row is not None:
            if self.cell is not None:
                raise ValueError("Unclosed table cell")
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.row is not None:
                raise ValueError("Unclosed table row")
            self.tables.append(self.table)
            self.table = None

    def handle_data(self, data):
        if self.cell is not None and not self.skip:
            self.cell["text"].append(data)


def extract(raw, *, tables, layout, start, end, revision, today):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Invalid snapshot size")
    u = urlsplit(revision)
    query = parse_qs(u.query)
    if (u.scheme, u.netloc, u.path) != ("https", "fr.wikipedia.org", "/w/index.php") \
            or u.fragment or set(query) != {"oldid"} or len(query["oldid"]) != 1 \
            or not re.fullmatch(r"[1-9]\d{0,14}", query["oldid"][0]):
        raise ValueError("An exact French Wikipedia revision URL is required")
    first, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if (first.isoformat() != start or last.isoformat() != end
            or first.year not in set(range(2006, 2027)) - {2020, 2021}
            or first.year != last.year or first > last or last >= today
            or first.month != 6 or last.month != 6 or (last-first).days > 10):
        raise ValueError("Invalid past physical edition")
    if layout not in {"time_artist", "artist_only", "shared_time_artist"}:
        raise ValueError("Explicit supported layout required")
    if (not isinstance(tables, list) or not 1 <= len(tables) <= 30
            or any(type(i) is not int or i < 0 for i in tables)
            or len(set(tables)) != len(tables)):
        raise ValueError("Explicit unique table indices required")
    parser = Tables()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if parser.table is not None or any(i >= len(parser.tables) for i in tables):
        raise ValueError("Missing or incomplete table")
    names = {}
    held = 0
    for index in tables:
        rows = parser.tables[index]
        if len(rows) < 2:
            raise ValueError("Empty running order")
        header, data = rows[0], rows[1:]
        width = 2 if layout == "time_artist" else 1
        offset = 1 if layout == "shared_time_artist" else 0
        if offset:
            clock_header = header[0] if header else {}
            if (clock_header.get("tag") not in {"th", "td"}
                    or clock_header.get("ambiguous") is not False
                    or clock_header.get("span") != "1"
                    or clock_header.get("rowspan") != "1"
                    or clock_header.get("text", "").casefold() not in {"", "horaire", "horaires", "heure"}):
                raise ValueError("Unrecognized shared clock header")
        days = header[offset:]
        if not 1 <= len(days) <= 8 or any(
                c["tag"] != "th" or c["ambiguous"] or c["rowspan"] != "1"
                or c["span"] != str(width) or not DAY.fullmatch(c["text"])
                for c in days):
            raise ValueError("Unrecognized day header; review table selection")
        header_dates = []
        for c in days:
            day, month = map(int, re.search(r"(\d{1,2})/(\d{1,2})$", c["text"]).groups())
            actual = dt.date(first.year, month, day)
            if (not first <= actual <= last
                    or c["text"].split()[0].casefold() != WEEKDAYS[actual.weekday()]):
                raise ValueError("Header outside selected edition or wrong weekday")
            header_dates.append(actual)
        if header_dates != sorted(set(header_dates)):
            raise ValueError("Duplicate or unordered days")
        for row in data:
            if len(row) != len(days)*width + offset or any(
                    c["tag"] != "td" or c["span"] != "1" or c["rowspan"] != "1"
                    for c in row):
                held += 1
                continue
            if offset and (row[0]["ambiguous"] or not TIME.fullmatch(row[0]["text"])):
                held += 1
                continue
            for i in range(offset, len(row), width):
                if width == 2 and (row[i]["ambiguous"] or not TIME.fullmatch(row[i]["text"])):
                    held += 1
                    continue
                cell = row[i+width-1]
                label = cell["text"]
                key = name_key(label)
                if (cell["ambiguous"] or not key or key in PLACEHOLDER
                        or CANCELLED.search(label)
                        or TIME.fullmatch(label) or DAY.fullmatch(label)):
                    held += 1
                    continue
                names.setdefault(key, label)
    return {"schema": "grossesondes.music.historical-table-preview.v1",
            "slug": "hellfest", "startDate": start, "endDate": end,
            "source": revision, "sourceSha256": hashlib.sha256(raw).hexdigest(),
            "attribution": "Contributeurs de Wikipédia en français (historique de la révision)",
            "sourceLicense": "CC-BY-SA-4.0",
            "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
            "changes": "Extraction des cellules artistes, exclusions et dédoublonnage nominal",
            "selectedTables": tables, "heldCellsOrRows": held,
            "lineup": sorted(names.values(), key=name_key), "coverage": "partial",
            "performanceVerified": False, "publicationAllowed": False,
            "approvalsProposed": 0, "requiresEditorialReview": True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--html", required=True, type=Path)
    p.add_argument("--table", required=True, type=int, action="append")
    p.add_argument("--layout", required=True, choices=["time_artist", "artist_only", "shared_time_artist"])
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--revision", required=True)
    a = p.parse_args()
    if a.html.stat().st_size > MAX_BYTES:
        raise SystemExit("Snapshot too large")
    result = extract(a.html.read_bytes(), tables=a.table, layout=a.layout,
                     start=a.start, end=a.end, revision=a.revision,
                     today=dt.date.today())
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
