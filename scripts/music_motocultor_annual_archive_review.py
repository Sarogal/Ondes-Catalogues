"""Export a licensed, non-importable annual Motocultor documentary review.

The 2013 struck-out token remains explicitly held, not a nomination. Never
infer actual performances or musical identities, rewrite labels, or export
secondary lists as artists. Changed MediaWiki rendering remains quarantined;
only a separately reviewed exact artifact could ever seed research.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
from urllib.request import Request, build_opener

from automation.concerts.festival_music_encyclopedia import name_key
from scripts import music_motocultor_annual_archive_probe as annual
from scripts import music_motocultor_archive_probe as pinned
from scripts import music_motocultor_archive_review as daily

SCHEMA = "grossesondes.music.motocultor-annual-quarantine-review.v1"
REFERENCE_HTML_SHA256 = "062871c1ff4049112d5eddd71ea3e6f72ce44b5f85803dda3797ac81ab3a3a66"
# Exact independent count-only diagnostic (PR #1628, run 50331310675).
# primary tokens, distinct, possible holds, lists, paragraphs, unsafe lists,
# cancellation lists (secondary), cancellation paragraphs, primary held.
FIELDS = ("primaryTokenCount", "primaryDistinctTokens", "possibleEditorialHolds",
          "listItems", "paragraphs", "unsafeListItems", "secondaryCancellationLists",
          "cancellationParagraphs", "primaryListHeld")
EXPECTED = {
    2010: (42, 42, 1, 1, 1, 0, 0, 1, False),
    2011: (42, 42, 2, 2, 1, 0, 1, 1, False),
    2012: (43, 43, 1, 1, 0, 0, 0, 0, False),
    2013: (0, 0, 0, 1, 0, 1, 0, 0, True),
    2014: (45, 45, 2, 1, 1, 0, 0, 1, False),
    2015: (64, 64, 1, 1, 1, 0, 0, 1, False),
    2016: (65, 65, 3, 1, 0, 0, 0, 0, False),
    2017: (58, 58, 1, 1, 0, 0, 0, 0, False),
    2018: (66, 66, 1, 1, 1, 0, 0, 1, False),
    2019: (69, 69, 1, 1, 0, 0, 0, 0, False),
    2022: (106, 106, 2, 1, 0, 0, 0, 0, False),
}
EXPECTED_DISTINCT = 500
# Separate date corroboration reviewed and linked in PR #1628.
# Sources are recorded for provenance, not fetched or treated as performance proof.
DATES = {
    2010: (27, 29, "https://www.auxportesdumetal.com/interviews/MotocultorFestival2010-fr.html"),
    2011: (19, 21, "https://www.lagrosseradio.com/webzine-metal/p4814-dossier-motocultor-2011/"),
    2012: (17, 19, "https://www.radiometal.com/article/les-dates-du-motocultor-festival-2012-sont-connues%2C46284"),
    2013: (16, 18, "https://www.ouifm.fr/festival-motocultor"),
    2014: (15, 17, "https://www.radiometal.com/article/reportage-video-lequipe-du-motocultor-vous-propose-de-revivre-son-edition-2014%2C160657"),
    2015: (14, 16, "https://theheavychronicles.com/2015/06/motocultor-2015/"),
    2016: (19, 21, "https://www.radiometal.com/article/le-motocultor-festival-annonce-son-running-order%2C217859"),
    2017: (18, 20, "https://culture.newstank.fr/article/view/99792/morbihan-18300-spectateurs-10e-edition-festival-motocultor-12.html"),
    2018: (17, 19, "https://www.golfedumorbihan-vannesagglomeration.bzh/wp-content/uploads/2024/10/N04.pdf#page=29"),
    2019: (15, 18, "https://www.radiometal.com/article/running-order-motocultor-open-air-2019-connu%2C332344"),
    2022: (18, 21, "https://www.fcf-bretagne.com/events/motocultor-festival"),
}
STRIKE_TAGS = {"s", "strike", "del"}
START, END = "\ue000", "\ue001"


class MarkedAnnualLists(annual.AnnualLists):
    """Mark strike boundaries in list text, without interpreting a name."""
    def __init__(self):
        super().__init__()
        self.strike_tag = None

    def handle_starttag(self, tag, attrs):
        if not self.skip and self.year is not None:
            attributes = {k: v or "" for k, v in attrs}
            classes = set(attributes.get("class", "").split())
            reference = tag in {"sup", "span"} and ("reference" in classes
                        or "mw-editsection" in classes
                        or "mw:Extension/ref" in attributes.get("typeof", ""))
            if not reference:
                if pinned.hidden(attributes):
                    raise ValueError("Hidden annual markup")
                if tag in STRIKE_TAGS:
                    if self.li is None or self.strike_tag is not None:
                        raise ValueError("Invalid strike boundary")
                    self.strike_tag = tag
                    self.li.append(START)
                elif tag in pinned.UNSAFE or tag == "sup":
                    raise ValueError("Unsafe annual markup")
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.skip:
            if self.li is not None and tag in STRIKE_TAGS:
                if self.strike_tag != tag:
                    raise ValueError("Unmatched strike boundary")
                self.li.append(END)
                self.strike_tag = None
            if tag == "li" and self.strike_tag is not None:
                raise ValueError("Unclosed strike boundary")
        super().handle_endtag(tag)


def decode_primary(marked):
    labels, struck = [], []
    for token in re.split(r",\s+", marked):
        if START in token or END in token:
            if not (token.startswith(START) and token.endswith(END)
                    and token.count(START) == 1 and token.count(END) == 1):
                raise ValueError("Strike is not exactly one complete source token")
            token = token[1:-1]
            struck.append(len(labels))
        if not name_key(token):
            raise ValueError("Invalid annual token")
        labels.append(token)
    if not 2 <= len(labels) <= 200 or len({name_key(n) for n in labels}) != len(labels):
        raise ValueError("Unexpected or duplicate annual token inventory")
    return labels, struck


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def build_review(body, today):
    raw = pinned.response_snapshot(body)
    report = annual.diagnostic(body, today)
    expected = {r["year"]: tuple(r[k] for k in FIELDS) for r in report["editions"]}
    if expected != EXPECTED or report["distinctPrimaryTokensAcrossEditions"] != EXPECTED_DISTINCT:
        raise daily.ReviewHeld("annual_inventory_changed", report)
    observed = hashlib.sha256(raw).hexdigest()
    if report["htmlSha256"] != observed or report["source"] != pinned.SOURCE:
        raise ValueError("Unbound annual diagnostic")
    html = raw.decode("utf-8")
    if START in html or END in html or re.search(r"&#(?:x0*e00[01]|0*(?:57344|57345));?", html, re.I):
        raise ValueError("Unexpected marker in source")
    parser = MarkedAnnualLists()
    parser.feed(html)
    parser.close()
    if (parser.seen != set(annual.YEARS) or parser.heading is not None
            or parser.li is not None or parser.p is not None or parser.skip or parser.strike_tag):
        raise ValueError("Incomplete marked inventory")
    editions = []
    for r in report["editions"]:
        year = r["year"]
        rows, notes = parser.rows[year], parser.paragraphs[year]
        if len(rows) != r["listItems"] or len(notes) != r["paragraphs"]:
            raise ValueError("Changed marked annual structure")
        first, unsafe = rows[0]
        if any(held or START in text or END in text for text, held in rows[1:]):
            raise ValueError("Unreviewed markup in secondary note")
        labels, struck = decode_primary(first)
        if year == 2013:
            if not unsafe or len(struck) != 1 or not r["primaryListHeld"]:
                raise ValueError("2013 requires exactly one held strike token")
        elif unsafe or struck or r["primaryListHeld"] or len(labels) != r["primaryTokenCount"]:
            raise ValueError("Unexpected annual primary list")
        # No cancellation prose exported as names. Hash the exact compact
        # secondary notes for the later editorial check of the source.
        if pinned.CANCELLATION.search(first):
            raise ValueError("Cancellation prose in annual primary list")
        first_day, last_day, source = DATES[year]
        start, end = dt.date(year, 8, first_day), dt.date(year, 8, last_day)
        if not start <= end < today:
            raise ValueError("Nonhistorical source date")
        editions.append({
            "schema": "grossesondes.music.historical-list-preview.v1",
            "slug": "motocultor-festival", "year": year,
            "startDate": start.isoformat(), "endDate": end.isoformat(), "dateSource": source,
            "source": pinned.SOURCE, "sourceSha256": observed,
            "sourceLicense": daily.LICENSE, "licenseUrl": daily.LICENSE_URL,
            "attribution": daily.ATTRIBUTION, "attributionUrl": daily.ATTRIBUTION_URL,
            "changes": "Extraction des listes annuelles, conservation des libellés, identification des barrés; pas de preuve de prestation",
            "coverage": "partial", "lineup": labels, "struckOutIndices": struck,
            "secondaryNotesSha256": digest({"lists": [text for text, _ in rows[1:]], "paragraphs": notes}),
            "diagnostic": r, "performanceVerified": False, "requiresEditorialReview": True,
            "publicationAllowed": False, "approvalsProposed": 0,
        })
    nominal = [{k: row[k] for k in ("year", "startDate", "endDate", "dateSource",
                                   "lineup", "struckOutIndices", "secondaryNotesSha256")}
               for row in editions]
    return {
        "schema": SCHEMA, "source": pinned.SOURCE, "sourceSha256": observed,
        "referenceHtmlSha256": REFERENCE_HTML_SHA256,
        "renderFingerprintMatched": observed == REFERENCE_HTML_SHA256,
        "nominalSha256": digest(nominal), "quarantineRender": True,
        "excludedYears": [2020, 2021], "editionDatesVerifiedByWorkflow": False,
        "editions": editions, "requiresEditorialReview": True,
        "publicationAllowed": False, "approvalsProposed": 0,
    }


def counts(review):
    rows = review["editions"]
    return {
        "schema": "grossesondes.music.motocultor-annual-review-counts.v1",
        "source": review["source"], "sourceSha256": review["sourceSha256"],
        "referenceHtmlSha256": review["referenceHtmlSha256"],
        "renderFingerprintMatched": review["renderFingerprintMatched"],
        "nominalSha256": review["nominalSha256"], "quarantineRender": True,
        "rawObservations": sum(len(r["lineup"]) for r in rows),
        "rawDistinctNames": len({name_key(n) for r in rows for n in r["lineup"]}),
        "struckOutObservations": sum(len(r["struckOutIndices"]) for r in rows),
        "editions": [{"year": r["year"], "rawObservations": len(r["lineup"]),
                      "struckOutObservations": len(r["struckOutIndices"]),
                      "requiresCancellationReview": r["diagnostic"]["requiresCancellationReview"]}
                     for r in rows],
        "requiresEditorialReview": True, "publicationAllowed": False, "approvalsProposed": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--response", type=Path)
    source.add_argument("--fetch", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.fetch:
            req = Request(pinned.request_url(), headers={"User-Agent": pinned.USER_AGENT,
                                                        "Accept": "application/json"})
            with build_opener(pinned.NoRedirect()).open(req, timeout=20) as response:
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Unexpected API content type")
                body = response.read(pinned.MAX_BYTES + 1)
        else:
            with args.response.open("rb") as stream:
                body = stream.read(pinned.MAX_BYTES + 1)
        review = build_review(body, dt.date.today())
        daily.write_review(args.output, review)
        print(json.dumps(counts(review), sort_keys=True))
    except daily.ReviewHeld as exc:
        print(json.dumps({"heldReason": exc.reason, "diagnostic": exc.report,
                          "publicationAllowed": False, "approvalsProposed": 0}, sort_keys=True))
        raise SystemExit("Annual Motocultor review held; no retry or import")
    except (OSError, ValueError, UnicodeError, RecursionError, KeyError):
        raise SystemExit("Annual Motocultor review held; no retry or import")


if __name__ == "__main__":
    main()
