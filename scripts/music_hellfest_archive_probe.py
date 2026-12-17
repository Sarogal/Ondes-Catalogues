"""One-request public MediaWiki diagnostic, with no registry or artist output.

Only the explicitly allowlisted French 2000s and 2010s articles are permitted. The Action API returns parsed HTML
and its revision in one response. A success is structural evidence, not proof
of performances or authorization to import an edition. No automatic retries.
"""
import argparse
import datetime as dt
import hashlib
import json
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
LAYOUTS = ("shared_time_artist", "time_artist", "artist_only")


def decade_config(decade):
    if decade == "2000s":
        return TITLE, EDITIONS
    if decade == "2010s":
        return TITLE_2010S, EDITIONS_2010S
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


def inventory(body, today, decade="2000s"):
    _, editions = decade_config(decade)
    raw, revision = response_snapshot(body, decade)
    parser = preview.Tables()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if parser.table is not None or len(parser.tables) > 200:
        raise ValueError("Incomplete or oversized table structure")
    source = "https://fr.wikipedia.org/w/index.php?oldid=" + str(revision)
    matched, unknown, ambiguous = [], 0, 0
    for index, table in enumerate(parser.tables):
        candidates = []
        header = table[0] if table else []
        # Prefilter the finite header dates before invoking the full parser.
        # At most one eligible calendar year per recognized day sequence.
        labels = [c["text"] for c in header if preview.DAY.fullmatch(c["text"])]
        if not labels:
            unknown += 1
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
        if len(candidates) == 1:
            matched.append(candidates[0])
        elif candidates:
            ambiguous += 1
        else:
            unknown += 1
    return {"schema": "grossesondes.music.historical-api-probe.v1",
            "source": source, "htmlSha256": hashlib.sha256(raw).hexdigest(),
            "tables": len(parser.tables), "matched": matched,
            "unknownTables": unknown, "ambiguousTables": ambiguous,
            "publicationAllowed": False, "approvalsProposed": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decade", choices=("2000s", "2010s"), default="2000s")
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
