"""Pinned historical review of the six Hellfest periods 2022–2026.

The revision, HTML digest and 36 table inventories come from diagnostic
#1615. Six unrecognized tables remain excluded. Counts only on stdout;
optional review export retains provenance, without publication authority.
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

REVISION = 242136769
HTML_SHA256 = "50f0b2391bd47f4c669d974493d71a7dfc93ae25a15a3114c1cb4fa2377e2d86"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=" + str(REVISION)
TABLE_COUNT = 42
# Index, exact start date, nominal observations, held cells/rows.
EXPECTED = (
    (6, "2022-06-17", 21, 3),
    (7, "2022-06-17", 18, 9),
    (8, "2022-06-17", 25, 2),
    (9, "2022-06-17", 27, 0),
    (10, "2022-06-17", 27, 0),
    (11, "2022-06-17", 26, 1),
    (12, "2022-06-23", 23, 9),
    (13, "2022-06-23", 24, 8),
    (14, "2022-06-23", 30, 6),
    (15, "2022-06-23", 31, 5),
    (16, "2022-06-23", 28, 8),
    (17, "2022-06-23", 26, 10),
    (18, "2023-06-15", 28, 4),
    (19, "2023-06-15", 27, 9),
    (20, "2023-06-15", 30, 6),
    (21, "2023-06-15", 28, 8),
    (22, "2023-06-15", 29, 7),
    (23, "2023-06-15", 30, 6),
    (24, "2024-06-27", 25, 3),
    (25, "2024-06-27", 28, 8),
    (26, "2024-06-27", 31, 5),
    (27, "2024-06-27", 31, 5),
    (28, "2024-06-27", 29, 7),
    (29, "2024-06-27", 30, 6),
    (30, "2025-06-19", 26, 6),
    (31, "2025-06-19", 29, 7),
    (32, "2025-06-19", 29, 7),
    (33, "2025-06-19", 28, 8),
    (34, "2025-06-19", 28, 7),
    (35, "2025-06-19", 29, 7),
    (36, "2026-06-18", 27, 5),
    (37, "2026-06-18", 28, 8),
    (38, "2026-06-18", 30, 6),
    (39, "2026-06-18", 28, 8),
    (40, "2026-06-18", 30, 6),
    (41, "2026-06-18", 30, 6),
)
EXCLUDED = (0, 1, 2, 3, 4, 5)


def request_url():
    return probe.API + "?" + urlencode({
        "action": "parse", "oldid": str(REVISION), "prop": "text|revid",
        "format": "json", "formatversion": "2", "maxlag": "5",
    })


def build_review(body, today):
    raw, revision = probe.response_snapshot(body, "2020s")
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
    dates = {start: (start, end) for start, end in probe.EDITIONS_2020S}
    if set(year for _, year, _, _ in EXPECTED) != set(dates):
        raise ValueError("Incomplete edition inventory")
    for index, year, n, held in EXPECTED:
        start, end = dates[year]
        row = preview.extract(raw, tables=[index], layout="artist_only",
                              start=start, end=end, revision=SOURCE, today=today)
        if len(row["lineup"]) != n or row["heldCellsOrRows"] != held:
            raise ValueError("Pinned table inventory mismatch")
    editions = []
    for year, (start, end) in sorted(dates.items()):
        indices = [index for index, y, _, _ in EXPECTED if y == year]
        editions.append(preview.extract(raw, tables=indices, layout="artist_only",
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
        for entry, edition in zip(result["editions"], review["editions"]):
            entry.update(startDate=edition["startDate"], endDate=edition["endDate"])
        result["excludedTables"] = len(EXCLUDED)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError, UnicodeError, RecursionError, KeyError):
        raise SystemExit("Pinned 2020s review unavailable or mismatched; no retry or import")


if __name__ == "__main__":
    main()
