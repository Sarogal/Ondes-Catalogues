"""One-request public MediaWiki diagnostic, with no registry or artist output.

Only the explicitly allowlisted French 2000s, 2010s and 2020s articles are permitted. The Action API returns parsed HTML
and its revision in one response. A success is structural evidence, not proof
of performances or authorization to import an edition. No automatic retries.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from scripts import music_hellfest_table_preview as preview

TITLE = "Programmations du Hellfest dans les années 2000"
API = "https://fr.wikipedia.org/w/api.php"
MAX_RESPONSE = 16_000_000
USER_AGENT = "GrossesOndesArchiveReview/1.0 (https://github.com/Sarogal/Ondes-Catalogues)"
EDITIONS = (
    ("2006-06-23", "2006-06-25"),
    ("2007-06-22", "2007-06-24"),
    ("2008-06-20", "2008-06-22"),
    ("2009-06-19", "2009-06-21"),
)
TITLE_2010S = "Programmations du Hellfest dans les années 2010"
# Main festival dates, not pre-parties or satellite events.
EDITIONS_2010S = (
    ("2010-06-18", "2010-06-20"), ("2011-06-17", "2011-06-19"),
    ("2012-06-15", "2012-06-17"), ("2013-06-21", "2013-06-23"),
    ("2014-06-20", "2014-06-22"), ("2015-06-19", "2015-06-21"),
    ("2016-06-17", "2016-06-19"), ("2017-06-16", "2017-06-18"),
    ("2018-06-22", "2018-06-24"), ("2019-06-21", "2019-06-23"),
)
TITLE_2020S = "Programmations du Hellfest dans les années 2020"
# Two disjoint weekends in 2022; cancelled years and future editions excluded.
EDITIONS_2020S = (
    ("2022-06-17", "2022-06-19"), ("2022-06-23", "2022-06-26"),
    ("2023-06-15", "2023-06-18"), ("2024-06-27", "2024-06-30"),
    ("2025-06-19", "2025-06-22"), ("2026-06-18", "2026-06-21"),
)
LAYOUTS = ("shared_time_artist", "time_artist", "artist_only")


def decade_config(decade):
    if decade == "2000s":
        return TITLE, EDITIONS
    if decade == "2010s":
        return TITLE_2010S, EDITIONS_2010S
    if decade == "2020s":
        return TITLE_2020S, EDITIONS_2020S
    raise ValueError("Unsupported archive decade")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected API redirect")


def request_url(decade="2000s"):
    title, _ = decade_config(decade)
    return API + "?" + urlencode({
        "action": "parse", "page": title, "prop": "text|revid",
        "format": "json", "formatversion": "2", "maxlag": "5",
    })


def response_snapshot(body, decade="2000s"):
    title, _ = decade_config(decade)
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX_RESPONSE:
        raise ValueError("Invalid API response size")
    data = json.loads(body)
    if not isinstance(data, dict) or "error" in data or "errors" in data:
        raise ValueError("API error or invalid response")
    record = data.get("parse")
    if not isinstance(record, dict) or record.get("title") != title:
        raise ValueError("Unexpected article title")
    revision = record.get("revid")
    if type(revision) is not int or not 1 <= revision < 10**15:
        raise ValueError("Invalid revision")
    html = record.get("text")
    if not isinstance(html, str):
        raise ValueError("Missing parsed HTML")
    raw = html.encode("utf-8")
    if not 0 < len(raw) <= preview.MAX_BYTES:
        raise ValueError("Invalid HTML size")
    return raw, revision


class EditionTables(preview.Tables):
    """Associate tables with exact visible top-level edition headings only."""

    def __init__(self, decade="2010s"):
        super().__init__()
        self.decade = decade
        self.heading = None
        self.year = None
        self.table_years = []

    def handle_starttag(self, tag, attrs):
        if self.table is None:
            if tag == "h2":
                if self.heading is not None:
                    raise ValueError("Nested edition heading")
                self.year = None
                self.heading = {"parts": [], "held": preview.uncertain_markup(dict(attrs))}
            elif self.heading is not None:
                if tag == "table":
                    raise ValueError("Table inside edition heading")
                if (preview.uncertain_markup(dict(attrs))
                        or tag in {"s", "strike", "del", "sup", "script", "style",
                                   "template", "iframe", "noscript"}):
                    self.heading["held"] = True
            if tag == "table":
                self.table_years.append(self.year)
        super().handle_starttag(tag, attrs)

    def handle_data(self, data):
        if self.heading is not None:
            self.heading["parts"].append(data)
        super().handle_data(data)

    def handle_endtag(self, tag):
        if tag == "h2" and self.heading is not None:
            label = " ".join("".join(self.heading["parts"]).split())
            pattern = (r"édition\s+(201[0-9])" if self.decade == "2010s"
                       else r"édition\s+(202[2-6])")
            match = re.fullmatch(pattern, label, re.I)
            self.year = int(match.group(1)) if match and not self.heading["held"] else None
            self.heading = None
        super().handle_endtag(tag)


def inventory(body, today, decade="2000s"):
    _, editions = decade_config(decade)
    raw, revision = response_snapshot(body, decade)
    parser = EditionTables(decade) if decade != "2000s" else preview.Tables()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if parser.table is not None or len(parser.tables) > 200:
        raise ValueError("Incomplete or oversized table structure")
    contextual = decade != "2000s"
    if contextual and (parser.heading is not None or len(parser.table_years) != len(parser.tables)):
        raise ValueError("Incomplete edition context")
    source = "https://fr.wikipedia.org/w/index.php?oldid=" + str(revision)
    matched, unknown, ambiguous = [], 0, 0
    unresolved, resolved_by_heading = [], 0
    for index, table in enumerate(parser.tables):
        candidates = []
        header = table[0] if table else []
        # Prefilter the finite header dates before invoking the full parser.
        # Calendar dates alone can match multiple editions.
        labels = [c["text"] for c in header if preview.DAY.fullmatch(c["text"])]
        if not labels:
            unknown += 1
            if contextual:
                unresolved.append({"table": index, "headingYear": parser.table_years[index],
                                   "candidateYears": [], "reason": "unrecognized_header"})
            continue
        for start, end in editions:
            first, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
            valid_days = {(first + dt.timedelta(days=i)).strftime("%d/%m")
                          for i in range((last-first).days + 1)}
            header_days = {"/".join(part.zfill(2) for part in label.split()[-1].split("/"))
                           for label in labels}
            if not header_days <= valid_days:
                continue
            for layout in LAYOUTS:
                width = 2 if layout == "time_artist" else 1
                offset = 1 if layout == "shared_time_artist" else 0
                if (len(header) != len(labels) + offset
                        or any(c["span"] != str(width) for c in header[offset:])):
                    continue
                try:
                    row = preview.extract(raw, tables=[index], layout=layout,
                                          start=start, end=end, revision=source,
                                          today=today)
                except ValueError:
                    continue
                candidates.append({"table": index, "year": int(start[:4]),
                                   "layout": layout, "names": len(row["lineup"]),
                                   "held": row["heldCellsOrRows"]})
                if decade == "2020s":
                    candidates[-1].update(startDate=start, endDate=end)
        if contextual:
            year = parser.table_years[index]
            calendar_years = sorted({row["year"] for row in candidates})
            eligible = [row for row in candidates if row["year"] == year]
            if len(eligible) == 1:
                matched.append(eligible[0])
                resolved_by_heading += int(len(calendar_years) > 1)
            else:
                if len(eligible) > 1 or (year is None and candidates):
                    ambiguous += 1
                else:
                    unknown += 1
                reason = ("missing_edition_heading" if year is None
                          else "ambiguous_layout" if len(eligible) > 1
                          else "heading_calendar_conflict" if candidates
                          else "unsupported_table")
                unresolved.append({"table": index, "headingYear": year,
                                   "candidateYears": calendar_years, "reason": reason})
        elif len(candidates) == 1:
            matched.append(candidates[0])
        elif candidates:
            ambiguous += 1
        else:
            unknown += 1
    result = {"schema": "grossesondes.music.historical-api-probe.v1",
            "source": source, "htmlSha256": hashlib.sha256(raw).hexdigest(),
            "tables": len(parser.tables), "matched": matched,
            "unknownTables": unknown, "ambiguousTables": ambiguous,
            "publicationAllowed": False, "approvalsProposed": 0}
    if contextual:
        result.update(resolvedByHeading=resolved_by_heading, unresolved=unresolved)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decade", choices=("2000s", "2010s", "2020s"), default="2000s")
    args = parser.parse_args()
    req = Request(request_url(args.decade), headers={"User-Agent": USER_AGENT,
                                          "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=20) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("Unexpected content type")
            body = response.read(MAX_RESPONSE + 1)
        result = inventory(body, dt.date.today(), args.decade)
    except (OSError, ValueError, UnicodeError, RecursionError):
        # Do not log untrusted remote strings, URLs or content.
        raise SystemExit("MediaWiki probe unavailable or structurally inconclusive; no retry")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
