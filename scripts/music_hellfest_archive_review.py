"""Pinned 2000s Hellfest review; never modifies a registry or proposes admission.

The public diagnostic prints counts only. An explicit local output path can
hold a licensed review JSON; no output file is created by default.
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

REVISION = 241631329
HTML_SHA256 = "08f5092ffc643cf9291ecbbf96b1aee8d21a871055a1e17bc29bdd86c9223f75"
# Index, year, count, held: observed in the successful read-only diagnostic.
TABLES = (
    (0, 2006, 34, 2), (1, 2006, 34, 2),
    (2, 2007, 25, 2), (3, 2007, 27, 0), (4, 2007, 29, 1),
    (5, 2008, 23, 1), (6, 2008, 21, 0), (7, 2008, 39, 3),
    (8, 2009, 27, 0), (9, 2009, 22, 3), (10, 2009, 27, 0), (11, 2009, 27, 0),
)
LAYOUT = "shared_time_artist"


def pinned_url():
    return probe.API + "?" + urlencode({
        "action": "parse", "oldid": str(REVISION), "prop": "text|revid",
        "format": "json", "formatversion": "2", "maxlag": "5",
    })


def build_review(body, today):
    raw, revision = probe.response_snapshot(body)
    if revision != REVISION or hashlib.sha256(raw).hexdigest() != HTML_SHA256:
        raise ValueError("Pinned revision or HTML fingerprint mismatch")
    inventory = probe.inventory(body, today)
    expected = [{"table": i, "year": y, "layout": LAYOUT, "names": n, "held": h}
                for i, y, n, h in TABLES]
    if (inventory["matched"] != expected or inventory["tables"] != len(TABLES)
            or inventory["unknownTables"] or inventory["ambiguousTables"]):
        raise ValueError("Pinned table inventory mismatch")
    editions = []
    for start, end in probe.EDITIONS:
        year = int(start[:4])
        selected = [i for i, y, _, _ in TABLES if y == year]
        if not selected:
            continue
        editions.append(preview.extract(raw, tables=selected, layout=LAYOUT,
                                        start=start, end=end,
                                        revision=inventory["source"], today=today))
    return {"schema": "grossesondes.music.historical-batch-review.v1",
            "source": inventory["source"], "sourceSha256": HTML_SHA256,
            "editions": editions, "requiresEditorialReview": True,
            "publicationAllowed": False, "approvalsProposed": 0}


def counts(review):
    all_names = set()
    rows = []
    for edition in review["editions"]:
        keys = {preview.name_key(n) for n in edition["lineup"]}
        all_names.update(keys)
        rows.append({"year": int(edition["startDate"][:4]), "distinctNames": len(keys),
                     "held": edition["heldCellsOrRows"]})
    return {"schema": "grossesondes.music.historical-batch-counts.v1",
            "source": review["source"], "sourceSha256": review["sourceSha256"],
            "editions": rows, "distinctAcrossEditions": len(all_names),
            "publicationAllowed": False, "approvalsProposed": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response", type=Path, help="Local MediaWiki JSON response")
    source.add_argument("--fetch", action="store_true", help="One pinned GET; no retry")
    parser.add_argument("--output", type=Path, help="Explicit new local review JSON")
    args = parser.parse_args()
    try:
        if args.fetch:
            req = Request(pinned_url(), headers={"User-Agent": probe.USER_AGENT,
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
            # Never overwrite an existing review or production file.
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(review, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
        print(json.dumps(counts(review), sort_keys=True))
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise SystemExit("Pinned review unavailable or mismatched; no retry or import")


if __name__ == "__main__":
    main()
