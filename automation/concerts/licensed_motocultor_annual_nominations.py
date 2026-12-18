"""Research-only gate for the exact reviewed annual Motocultor artifact.

The raw documentary quarantine is retained verbatim. Exclusions are tied to
an EDITION and do not blacklist an artist from other evidence. No automatic
identity resolution, canonical rewriting, performance proof or admission.
"""
from collections import Counter
import hashlib
import json

from automation.concerts.festival_music_encyclopedia import name_key

ARTIFACT_SHA256 = "6fadeab5eff2ed6fbe32e271434b4bce0af619ce41a9b08482130fca58070dd5"
NOMINAL_SHA256 = "72b5f1177a31bc834169e693cc13ab2956863622e4f4bafe3977b2cf9b15a693"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=239388857"
HTML_SHA256 = "f4b92e1c3ed014442320f7e66277d73303fe73adc8be4d867c639455d101d124"
REFERENCE_HTML_SHA256 = "062871c1ff4049112d5eddd71ea3e6f72ce44b5f85803dda3797ac81ab3a3a66"
SCHEMA = "grossesondes.music.motocultor-annual-quarantine-review.v1"
YEARS = tuple(range(2010, 2020)) + (2022,)
DATES = ((27, 29), (19, 21), (17, 19), (16, 18), (15, 17), (14, 16),
         (19, 21), (18, 20), (17, 19), (15, 18), (18, 21))
EXPECTED = (42, 42, 43, 45, 45, 64, 65, 58, 66, 69, 106)
EXPECTED_RETAINED = (41, 40, 42, 43, 43, 56, 63, 55, 65, 68, 103)
# Swashbuckle is mentioned in the source cancellation note; the 2013 strike
# is corroborated by the festival communiqué in RockUrLife (18 Aug 2013).
# The festival's 29 July 2015 announcement (Radio Metal) and post-event
# Metal Obs report support the exact six 2015 holds. See PR #1630 comments.
CANCELLED = {
    2011: frozenset({"swashbuckle"}),
    2013: frozenset({"eyehategod"}),
    2015: frozenset({"cryptopsy", "delain", "kyle gass band", "wehrmacht", "manzer", "trouble"}),
}
# Do not split compounds, strip ambiguous punctuation or silently substitute
# another spelling. Justin(e), Entombed A.D. and ten56. are genuine spellings.
EDITORIAL = {
    2010: frozenset({"les 3 fromages et karma zero."}),
    2011: frozenset({"lapidation."}),
    2012: frozenset({"pervert asshole et warmachine."}),
    2013: frozenset({"voight kampff."}),
    2014: frozenset({"et arcania."}),
    2015: frozenset({"drakwald."}),
    2016: frozenset({"furia (deux concerts)", "sordid ship."}),
    2017: frozenset({"toter fish."}),
    2018: frozenset({"serenius."}),
    2019: frozenset({"third meridian."}),
    2022: frozenset({"týr."}),
}
# Independently corroborated spellings: Temple of Baal (Hard Force 2014),
# Der Weg Einer Freiheit (Culture Metal 2015), The New Roses and Perfecitizen
# (Radio Metal 2017), Exocrine (festival update 2022), Naheulband (ticketing
# and Culture Metal 2022). Their variants are held, not rewritten here.
SPELLING = {
    2014: frozenset({"temple of ball"}),
    2015: frozenset({"der weg einher freiheit"}),
    2017: frozenset({"the news roses", "perfecityzen"}),
    2022: frozenset({"exorcine", "natheulband"}),
}


def hold_reason(year, label):
    key = name_key(label)
    if not key:
        return "invalid_label"
    if key in CANCELLED.get(year, ()):
        return "edition_cancellation"
    if key in SPELLING.get(year, ()):
        return "source_spelling_conflict"
    if key in EDITORIAL.get(year, ()):
        return "editorial_hold"
    return None


def review_artifact(review):
    """Return bounded dated nomination rows and count report, never mutate input."""
    if not isinstance(review, dict):
        raise ValueError("Invalid annual Motocultor archive")
    raw = (json.dumps(review, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != SCHEMA or review.get("source") != SOURCE
            or review.get("sourceSha256") != HTML_SHA256
            or review.get("referenceHtmlSha256") != REFERENCE_HTML_SHA256
            or review.get("nominalSha256") != NOMINAL_SHA256
            or review.get("quarantineRender") is not True
            or review.get("renderFingerprintMatched") is not False
            or review.get("excludedYears") != [2020, 2021]
            or review.get("editionDatesVerifiedByWorkflow") is not False
            or review.get("requiresEditorialReview") is not True
            or review.get("publicationAllowed") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed annual Motocultor quarantine artifact")
    editions = review.get("editions")
    if not isinstance(editions, list) or len(editions) != len(YEARS):
        raise ValueError("Incomplete annual edition inventory")
    rows, reasons, before, after = [], Counter(), set(), set()
    for i, row in enumerate(editions):
        year = YEARS[i]
        start_day, end_day = DATES[i]
        start, end = f"{year}-08-{start_day:02d}", f"{year}-08-{end_day:02d}"
        if (row.get("schema") != "grossesondes.music.historical-list-preview.v1"
                or row.get("slug") != "motocultor-festival" or row.get("year") != year
                or row.get("source") != SOURCE or row.get("sourceSha256") != HTML_SHA256
                or (row.get("startDate"), row.get("endDate")) != (start, end)
                or not isinstance(row.get("dateSource"), str) or not row["dateSource"].startswith("https://")
                or row.get("sourceLicense") != "CC-BY-SA-4.0"
                or row.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
                or not row.get("attribution") or not row.get("attributionUrl")
                or row.get("coverage") != "partial" or row.get("performanceVerified") is not False
                or row.get("publicationAllowed") is not False
                or type(row.get("approvalsProposed")) is not int or row["approvalsProposed"] != 0
                or row.get("requiresEditorialReview") is not True):
            raise ValueError("Unreviewed annual edition provenance")
        labels, struck = row.get("lineup"), row.get("struckOutIndices")
        if (not isinstance(labels, list) or len(labels) != EXPECTED[i]
                or not isinstance(struck, list)
                or (year != 2013 and struck)
                or (year == 2013 and (len(struck) != 1 or type(struck[0]) is not int
                    or not 0 <= struck[0] < len(labels) or name_key(labels[struck[0]]) != "eyehategod"))):
            raise ValueError("Changed annual nominal or strike inventory")
        retained, unique = [], set()
        for index, label in enumerate(labels):
            key = name_key(label)
            if not key or key in unique:
                raise ValueError("Invalid or duplicate annual label")
            unique.add(key)
            before.add(key)
            reason = hold_reason(year, label)
            if index in struck and reason != "edition_cancellation":
                raise ValueError("Unheld struck-out observation")
            if reason:
                reasons[reason] += 1
            else:
                retained.append(label)
                after.add(key)
        if len(retained) != EXPECTED_RETAINED[i]:
            raise ValueError("Changed annual editorial inventory")
        rows.append({"slug": row["slug"], "startDate": start, "endDate": end,
                     "source": SOURCE, "lineup": retained, "coverage": "partial",
                     "performanceVerified": False})
    nominal = [{k: row[k] for k in ("year", "startDate", "endDate", "dateSource",
                                   "lineup", "struckOutIndices", "secondaryNotesSha256")}
               for row in editions]
    nominal_raw = json.dumps(nominal, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(nominal_raw).hexdigest() != NOMINAL_SHA256:
        raise ValueError("Changed exact annual nominal inventory")
    if (len(before) != 526 or len(after) != 501
            or reasons != {"edition_cancellation": 8, "editorial_hold": 12,
                           "source_spelling_conflict": 6}):
        raise ValueError("Changed cross-edition inventory")
    return rows, {
        "schema": "grossesondes.music.motocultor-annual-editorial-counts.v1",
        "rawDistinctNames": len(before), "eligibleDistinctNames": len(after),
        "heldDistinctNames": len(before-after),
        "eligibleObservations": sum(len(r["lineup"]) for r in rows),
        "heldObservations": sum(reasons.values()), "holdReasons": dict(sorted(reasons.items())),
        "publicationAllowed": False, "approvalsProposed": 0,
    }
