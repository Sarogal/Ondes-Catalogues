"""Review the exact 2020s licensed artifact, without admitting identities.

Editorial holds are deliberately conservative and never silently rewrite a
source label. A held label may be a valid artist but needs separate review.
"""
import hashlib
import json
import re
from collections import Counter

from automation.concerts.festival_music_encyclopedia import name_key

ARTIFACT_SHA256 = "f618a1c4b354f5cd12d503e360b926ed027fb9c2f22504b8f5203ccefaab7c1b"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=242136769"
HTML_SHA256 = "50f0b2391bd47f4c669d974493d71a7dfc93ae25a15a3114c1cb4fa2377e2d86"
SCHEMA = "grossesondes.music.historical-batch-review.v1"
LANGUAGE_SUFFIX = re.compile(r"\s+\([a-z]{2,3}\)$", re.I)
COMPOUND = re.compile(r"\s/\s")
EDITORIAL_HOLD = frozenset({
    "20 secconds falling man", "abbath « doom occulta »", "body count ft. ice-t",
    "converge : bloodmoon", "corvus corax : era metallum", "didier wampas psycho attaks",
    "mike mccolgan & the bomb squad", "mikkey dee with friends",
    "mono & the jo quail quartet", "myrkur : folkesange", "novelist",
    "sun o)))", "the offsprings", "vreid 1184 show", "årabrot « rite of dionysus »",
    "††† (crosses)",
})
DATES = (
    ("2022-06-17", "2022-06-19"), ("2022-06-23", "2022-06-26"),
    ("2023-06-15", "2023-06-18"), ("2024-06-27", "2024-06-30"),
    ("2025-06-19", "2025-06-22"), ("2026-06-18", "2026-06-21"),
)
EXPECTED = (144, 162, 172, 174, 169, 173)
EXPECTED_RETAINED = (141, 158, 160, 168, 164, 172)


def hold_reason(label):
    key = name_key(label)
    if not key:
        return "invalid_label"
    if LANGUAGE_SUFFIX.search(label):
        return "language_suffix"
    if COMPOUND.search(label):
        return "compound"
    if key in EDITORIAL_HOLD:
        return "editorial_hold"
    return None


def review_artifact(review):
    """Return research-only rows and a count report; never mutate input."""
    if not isinstance(review, dict):
        raise ValueError("Invalid licensed archive")
    raw = (json.dumps(review, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != SCHEMA or review.get("source") != SOURCE
            or review.get("sourceSha256") != HTML_SHA256
            or review.get("excludedTables") != [0, 1, 2, 3, 4, 5]
            or review.get("publicationAllowed") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0
            or review.get("requiresEditorialReview") is not True):
        raise ValueError("Unreviewed 2020s archive artifact")
    editions = review.get("editions")
    if not isinstance(editions, list) or len(editions) != len(DATES):
        raise ValueError("Incomplete edition inventory")
    rows, reasons, before, after = [], Counter(), set(), set()
    for i, row in enumerate(editions):
        if (row.get("slug") != "hellfest" or row.get("source") != SOURCE
                or row.get("sourceSha256") != HTML_SHA256
                or row.get("sourceLicense") != "CC-BY-SA-4.0"
                or row.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
                or not row.get("attribution") or row.get("coverage") != "partial"
                or row.get("performanceVerified") is not False
                or row.get("publicationAllowed") is not False
                or row.get("approvalsProposed") != 0
                or row.get("requiresEditorialReview") is not True
                or (row.get("startDate"), row.get("endDate")) != DATES[i]
                or row.get("selectedTables") != list(range(6+6*i, 12+6*i))):
            raise ValueError("Unreviewed edition provenance")
        labels = row.get("lineup")
        if not isinstance(labels, list) or len(labels) != EXPECTED[i]:
            raise ValueError("Changed nominal inventory")
        retained = []
        for label in labels:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid source label")
            before.add(key)
            reason = hold_reason(label)
            if reason:
                reasons[reason] += 1
            else:
                retained.append(label)
                after.add(key)
        if len(retained) != EXPECTED_RETAINED[i]:
            raise ValueError("Changed editorial inventory")
        rows.append({"slug": row["slug"], "startDate": row["startDate"],
                     "endDate": row["endDate"], "source": SOURCE, "lineup": retained,
                     "coverage": "partial", "performanceVerified": False})
    if len(before) != 909 or len(after) != 878 or sum(reasons.values()) != 31:
        raise ValueError("Changed cross-edition inventory")
    return rows, {"schema": "grossesondes.music.hellfest-2020s-editorial-counts.v1",
                  "rawDistinctNames": len(before), "eligibleDistinctNames": len(after),
                  "heldDistinctNames": len(before-after),
                  "eligibleObservations": sum(len(r["lineup"]) for r in rows),
                  "heldObservations": sum(reasons.values()),
                  "holdReasons": dict(sorted(reasons.items())),
                  "publicationAllowed": False, "approvalsProposed": 0}
