"""Produce a licensed, review-only historical Hellfest nomination export.

One fixed MediaWiki revision, one request, no retries, no production writes.
The observed HTML digest and table inventory from the previous diagnostic
must agree. A changed render or table count requires a new editorial review.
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
from automation.concerts.festival_music_encyclopedia import name_key

REVISION = 241631329
HTML_SHA256 = "08f5092ffc643cf9291ecbbf96b1aee8d21a871055a1e17bc29bdd86c9223f75"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=" + str(REVISION)
LICENSE = "CC-BY-SA-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
ATTRIBUTION = "Contributeurs de Wikipédia en français, Programmations du Hellfest dans les années 2000"
# Index, unique names within table, held cells/rows, as observed in the real probe.
EXPECTED = (
    (2006, 0, 34, 2), (2006, 1, 34, 2),
    (2007, 2, 25, 2), (2007, 3, 27, 0), (2007, 4, 29, 1),
    (2008, 5, 23, 1), (2008, 6, 21, 0), (2008, 7, 39, 3),
    (2009, 8, 27, 0), (2009, 9, 22, 3), (2009, 10, 27, 0),
    (2009, 11, 27, 0),
)
SCHEMA = "grossesondes.music.licensed-historical-review.v1"


def request_url():
    return probe.API + "?" + urlencode({
        "action": "parse", "oldid": str(REVISION), "prop": "text|revid",
        "format": "json", "formatversion": "2", "maxlag": "5",
    })


def assemble(raw, *, today, expected):
    parser = preview.Tables()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    if parser.table is not None or len(parser.tables) != len(expected):
        raise ValueError("Unexpected table count")
    if [row[1] for row in expected] != list(range(len(expected))):
        raise ValueError("Invalid expected table inventory")
    dates = {int(start[:4]): (start, end) for start, end in probe.EDITIONS}
    by_year = {}
    for year, index, count, held in expected:
        start, end = dates[year]
        entry = preview.extract(raw, tables=[index], layout="shared_time_artist",
                                start=start, end=end, revision=SOURCE, today=today)
        if len(entry["lineup"]) != count or entry["heldCellsOrRows"] != held:
            raise ValueError("Changed table inventory")
        row = by_year.setdefault(year, {
            "slug": "hellfest", "startDate": start, "endDate": end,
            "source": SOURCE, "coverage": "partial", "performanceVerified": False,
            "selectedTables": [], "heldCellsOrRows": 0, "tableObservations": 0,
            "lineup": [],
        })
        row["selectedTables"].append(index)
        row["heldCellsOrRows"] += held
        row["tableObservations"] += count
        row["lineup"].extend(entry["lineup"])
    result = []
    for year, row in sorted(by_year.items()):
        names = {}
        for label in row["lineup"]:
            names.setdefault(name_key(label), label)
        row["lineup"] = sorted(names.values(), key=name_key)
        result.append(row)
    return result


def review_export(body, today):
    raw, revision = probe.response_snapshot(body)
    if revision != REVISION or hashlib.sha256(raw).hexdigest() != HTML_SHA256:
        raise ValueError("Pinned revision or parsed snapshot digest mismatch")
    rows = assemble(raw, today=today, expected=EXPECTED)
    if len(rows) != len(probe.EDITIONS):
        raise ValueError("Incomplete edition inventory")
    return {
        "schema": SCHEMA, "source": SOURCE, "sourceSha256": HTML_SHA256,
        "attribution": ATTRIBUTION, "sourceLicense": LICENSE,
        "licenseUrl": LICENSE_URL,
        "changes": "Extraction des noms des cellules, exclusion des cellules ambiguës et dédoublonnage par édition.",
        "publicationAllowed": False, "approvalsProposed": 0,
        "requiresEditorialReview": True, "editions": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    req = Request(request_url(), headers={"User-Agent": probe.USER_AGENT,
                                          "Accept": "application/json"})
    try:
        with build_opener(probe.NoRedirect()).open(req, timeout=20) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("Unexpected content type")
            body = response.read(probe.MAX_RESPONSE + 1)
        result = review_export(body, dt.date.today())
        # Explicit output, exclusively created; no existing registry overwritten.
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False, indent=2, sort_keys=True)
            file.write("\n")
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise SystemExit("Pinned archive export held; no retry or registry write")
    print(json.dumps({
        "schema": SCHEMA, "source": SOURCE, "sourceSha256": HTML_SHA256,
        "editions": [{"year": r["startDate"][:4], "names": len(r["lineup"]),
                      "tableObservations": r["tableObservations"],
                      "held": r["heldCellsOrRows"]} for r in result["editions"]],
        "publicationAllowed": False, "approvalsProposed": 0,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
