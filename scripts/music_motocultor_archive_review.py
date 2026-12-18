"""Export an exact CC-BY-SA Motocultor review; no production writes/admission.

This deliberately does not resolve ambiguous labels, infer performance or
authenticate identities. Every token remains a documentary review candidate.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
from urllib.request import Request, build_opener

from automation.concerts.festival_music_encyclopedia import name_key
from scripts import music_motocultor_archive_probe as probe

HTML_SHA256 = "877c556440a467fb2080e889468b8bed46740b3624328e9b13076dd13d896323"
# Exact daily counts, distinct-per-edition counts and possible editorial holds
# verified by the successful diagnostic workflow in PR #1623.
EXPECTED = {
    2023: ([19, 30, 30, 26], 105, 8),
    2024: ([19, 30, 30, 30], 109, 1),
    2025: ([20, 29, 30, 30], 109, 1),
}
EXPECTED_DISTINCT = 319
SCHEMA = "grossesondes.music.historical-batch-review.v1"
LICENSE = "CC-BY-SA-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
ATTRIBUTION = "Contributeurs de Wikipédia en français (historique de la révision)"
ATTRIBUTION_URL = "https://fr.wikipedia.org/w/index.php?title=Liste_des_programmations_du_Motocultor_Festival&action=history"


class ReviewHeld(ValueError):
    """Controlled error, containing no source labels or raw response."""
    def __init__(self, reason, report=None):
        super().__init__(reason)
        self.reason = reason
        self.report = report


def build_review(body, today):
    try:
        raw = probe.response_snapshot(body)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ReviewHeld("snapshot_rejected") from exc
    try:
        result = probe.diagnostic(body, today)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ReviewHeld("structure_rejected", {"observedHtmlSha256": hashlib.sha256(raw).hexdigest()}) from exc
    if hashlib.sha256(raw).hexdigest() != HTML_SHA256:
        raise ReviewHeld("html_fingerprint_changed", result)
    # Diagnostic already rejects uncertain list structure and date prefixes.
    # Reuse its parser on the same fingerprinted bytes; no second network read.
    parser = probe.EditionLists()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    tokens, actual_daily = {}, {}
    for year, rows in parser.rows.items():
        days = []
        for row, _ in rows:
            value = row.partition(":")[2].strip()
            days.append(re.split(r",\s+", value) if year == 2023 else re.split(r"\s+/\s+", value))
        tokens[year] = [label for day in days for label in day]
        actual_daily[year] = [len(day) for day in days]
    if (result["htmlSha256"] != HTML_SHA256 or result["source"] != probe.SOURCE
            or result["distinctTokensAcrossEditions"] != EXPECTED_DISTINCT
            or set(tokens) != set(EXPECTED)
            or [row["year"] for row in result["editions"]] != sorted(EXPECTED)):
        raise ReviewHeld("edition_inventory_changed", result)
    editions = []
    for row in result["editions"]:
        year = row["year"]
        days, distinct, holds = EXPECTED[year]
        labels = tokens[year]
        if (row["dailyTokenCounts"] != days or actual_daily[year] != days
                or row["distinctTokens"] != distinct
                or row["possibleEditorialHolds"] != holds or row["otherParagraphs"]
                or row["paragraphsWithCancellationTerms"]
                or len(labels) != sum(days)
                or len({name_key(n) for n in labels}) != distinct):
            raise ReviewHeld("nominal_inventory_changed", result)
        # No guesses: even potentially ambiguous tokens remain verbatim in
        # this review artifact, not in a trusted admission or production file.
        editions.append({
            "schema": "grossesondes.music.historical-list-preview.v1",
            "slug": "motocultor-festival",
            "startDate": row["startDate"], "endDate": row["endDate"],
            "source": probe.SOURCE, "sourceSha256": HTML_SHA256,
            "sourceLicense": LICENSE, "licenseUrl": LICENSE_URL,
            "attribution": ATTRIBUTION, "attributionUrl": ATTRIBUTION_URL,
            "changes": "Extraction des listes quotidiennes, séparation des libellés, sans authentification",
            "coverage": "partial", "lineup": labels, "dailyTokenCounts": days,
            "possibleEditorialHolds": holds,
            "performanceVerified": False, "requiresEditorialReview": True,
            "publicationAllowed": False, "approvalsProposed": 0,
        })
    return {
        "schema": SCHEMA, "source": probe.SOURCE, "sourceSha256": HTML_SHA256,
        "editions": editions, "requiresEditorialReview": True,
        "publicationAllowed": False, "approvalsProposed": 0,
    }


def counts(review):
    return {
        "schema": "grossesondes.music.motocultor-archive-review-counts.v1",
        "source": review["source"], "sourceSha256": review["sourceSha256"],
        "observations": sum(len(r["lineup"]) for r in review["editions"]),
        "distinctNames": len({name_key(n) for r in review["editions"] for n in r["lineup"]}),
        "possibleEditorialHolds": sum(r["possibleEditorialHolds"] for r in review["editions"]),
        "requiresEditorialReview": True, "publicationAllowed": False, "approvalsProposed": 0,
    }


def write_review(path, review):
    # Exclusive creation: never overwrite a production file or earlier review.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(review, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response", type=Path)
    source.add_argument("--fetch", action="store_true")
    parser.add_argument("--output", type=Path, help="Explicit new review-only JSON")
    args = parser.parse_args()
    try:
        if args.fetch:
            req = Request(probe.request_url(), headers={"User-Agent": probe.USER_AGENT,
                                                        "Accept": "application/json"})
            with build_opener(probe.NoRedirect()).open(req, timeout=20) as response:
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Unexpected content type")
                body = response.read(probe.MAX_BYTES + 1)
        else:
            with args.response.open("rb") as stream:
                body = stream.read(probe.MAX_BYTES + 1)
        review = build_review(body, dt.date.today())
        if args.output:
            write_review(args.output, review)
        print(json.dumps(counts(review), sort_keys=True))
    except ReviewHeld as exc:
        print(json.dumps({"heldReason": exc.reason, "diagnostic": exc.report,
                          "publicationAllowed": False, "approvalsProposed": 0}, sort_keys=True))
        raise SystemExit("Pinned Motocultor review held; no retry or import")
    except (OSError, ValueError, UnicodeError, RecursionError, KeyError):
        raise SystemExit("Pinned Motocultor review held (read or output error); no retry or import")


if __name__ == "__main__":
    main()
