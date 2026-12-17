"""Pinned, main-stage historical review of the ten Hellfest editions 2010–2019.

The exact revision, HTML digest and 56 table inventories are from diagnostic
#1599. Seven unsupported tables remain deliberately outside this review.
Only counts are printed; optional local export is exclusively created.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from scripts import music_hellfest_archive_probe as probe
from scripts import music_hellfest_table_preview as preview
from scripts.music_hellfest_archive_review import counts

REVISION = 241679087
HTML_SHA256 = "a042817762d1a2979dbd9f27b7b560b14cd5e92dcd224d8b350f0ffd10533566"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=" + str(REVISION)
TABLE_COUNT = 63
# Index, edition, nominal observations, held cells/rows.
EXPECTED = (
    (0, 2010, 22, 2),
    (1, 2010, 26, 1),
    (2, 2010, 23, 4),
    (3, 2010, 34, 5),
    (4, 2011, 22, 2),
    (5, 2011, 27, 3),
    (6, 2011, 25, 2),
    (7, 2011, 38, 1),
    (8, 2012, 23, 1),
    (9, 2012, 25, 2),
    (10, 2012, 26, 1),
    (11, 2012, 27, 0),
    (12, 2012, 25, 1),
    (13, 2012, 25, 1),
    (15, 2013, 24, 0),
    (16, 2013, 27, 0),
    (17, 2013, 27, 0),
    (18, 2013, 26, 1),
    (19, 2013, 27, 0),
    (20, 2013, 25, 2),
    (22, 2014, 21, 3),
    (23, 2014, 24, 3),
    (24, 2014, 27, 0),
    (25, 2014, 25, 2),
    (26, 2014, 25, 2),
    (27, 2014, 23, 4),
    (29, 2015, 24, 0),
    (30, 2015, 24, 3),
    (31, 2015, 27, 0),
    (32, 2015, 26, 1),
    (33, 2015, 26, 1),
    (34, 2015, 25, 2),
    (36, 2016, 20, 4),
    (37, 2016, 27, 0),
    (38, 2016, 27, 0),
    (39, 2016, 27, 0),
    (40, 2016, 24, 6),
    (41, 2016, 26, 1),
    (43, 2017, 23, 1),
    (44, 2017, 25, 2),
    (45, 2017, 26, 1),
    (46, 2017, 27, 0),
    (47, 2017, 26, 1),
    (48, 2017, 26, 1),
    (50, 2018, 24, 3),
    (51, 2018, 26, 1),
    (52, 2018, 26, 1),
    (53, 2018, 26, 1),
    (54, 2018, 27, 0),
    (55, 2018, 25, 2),
    (57, 2019, 23, 4),
    (58, 2019, 26, 1),
    (59, 2019, 27, 0),
    (60, 2019, 26, 1),
    (61, 2019, 27, 0),
    (62, 2019, 26, 1),
)
EXCLUDED = (14, 21, 28, 35, 42, 49, 56)


def request_url():
    return probe.API + "?" + urlencode({
        "action": "parse", "oldid": str(REVISION), "prop": "text|revid",
        "format": "json", "formatversion": "2", "maxlag": "5",
    })


def build_review(body, today):
    raw, revision = probe.response_snapshot(body, "2010s")
    if revision != REVISION or hashlib.sha256(raw).hexdigest() != HTML_SHA256:
        raise ValueError("Pinned revision or rendered HTML mismatch")
    parser = preview.Tables()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if parser.table is not None or len(parser.tables) != TABLE_COUNT:
        raise ValueError("Unexpected table count")
    selected = [index for index, _, _, _ in EXPECTED]
    if (len(set(selected)) != len(selected)
            or len(set(EXCLUDED)) != len(EXCLUDED)
            or set(selected) & set(EXCLUDED)
            or set(selected) | set(EXCLUDED) != set(range(TABLE_COUNT))):
        raise ValueError("Incomplete or overlapping table inventory")
    dates = {int(start[:4]): (start, end) for start, end in probe.EDITIONS_2010S}
    if set(year for _, year, _, _ in EXPECTED) != set(dates):
        raise ValueError("Incomplete edition inventory")
    for index, year, n, held in EXPECTED:
        start, end = dates[year]
        row = preview.extract(raw, tables=[index], layout="time_artist",
                              start=start, end=end, revision=SOURCE, today=today)
        if len(row["lineup"]) != n or row["heldCellsOrRows"] != held:
            raise ValueError("Pinned table inventory mismatch")
    editions = []
    for year, (start, end) in sorted(dates.items()):
        indices = [index for index, y, _, _ in EXPECTED if y == year]
        editions.append(preview.extract(raw, tables=indices, layout="time_artist",
                                        start=start, end=end, revision=SOURCE, today=today))
    return {"schema": "grossesondes.music.historical-batch-review.v1",
            "source": SOURCE, "sourceSha256": HTML_SHA256,
            "editions": editions, "excludedTables": list(EXCLUDED),
            "requiresEditorialReview": True, "publicationAllowed": False,
            "approvalsProposed": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response", type=Path)
    source.add_argument("--fetch", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.fetch:
            req = Request(request_url(), headers={"User-Agent": probe.USER_AGENT,
                                                  "Accept": "application/json"})
            with build_opener(probe.NoRedirect()).open(req, timeout=20) as response:
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Unexpected content type")
                body = response.read(probe.MAX_RESPONSE + 1)
        else:
            with args.response.open("rb") as stream:
                body = stream.read(probe.MAX_RESPONSE + 1)
        review = build_review(body, dt.date.today())
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(review, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
        result = counts(review)
        result["excludedTables"] = len(EXCLUDED)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError, UnicodeError, RecursionError, KeyError):
        raise SystemExit("Pinned 2010s review unavailable or mismatched; no retry or import")


if __name__ == "__main__":
    main()
