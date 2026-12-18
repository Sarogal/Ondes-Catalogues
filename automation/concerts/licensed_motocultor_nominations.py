"""Research-only admission of one editorially reviewed, quarantined archive.

The changed HTML rendering is NOT approved generally. Only the exact retained
artifact and its separately pinned nominal inventory may enter common research.
No source label is rewritten and none establishes a performance or identity.
"""
import hashlib
import json
from collections import Counter

from automation.concerts.festival_music_encyclopedia import name_key

ARTIFACT_SHA256 = "2e0fdc84bc72804598228d32c56dce4923335eafb502334960c073c9fc3588e1"
NOMINAL_SHA256 = "df0405bbbd575c33f5b3d612401f09dbc8b3b7086bd556cd361dba7220356ce8"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=239388857"
HTML_SHA256 = "fff38b520f5a5441c148cde5fe338fb462f0b955d15673d822c9d7a86bb93bb9"
REFERENCE_HTML_SHA256 = "877c556440a467fb2080e889468b8bed46740b3624328e9b13076dd13d896323"
SCHEMA = "grossesondes.music.motocultor-quarantine-review.v1"
DATES = (("2023-08-17", "2023-08-20"), ("2024-08-15", "2024-08-18"),
         ("2025-08-14", "2025-08-17"))
DAILY = ((19, 30, 30, 26), (19, 30, 30, 30), (20, 29, 30, 30))
EXPECTED = (105, 109, 109)
EXPECTED_RETAINED = (98, 109, 106)
# Hanabie. (https://hanabie.jp/) and Venom Inc. (label: Nuclear Blast)
# are genuine punctuation, not sentence delimiters. Hold the other five
# terminal periods rather than guessing; keep descriptors separate.
# The festival's official 2025 poster spells Wyatt E. and Aggressive
# https://www.motocultor-festival.com/laffiche-finale-de-ledition-2025/
# Agricultor differently; do not silently rewrite the documentary labels.
EDITORIAL_HOLD = {
    "zeal & ardor.": "uncertain_punctuation",
    "wardruna.": "uncertain_punctuation",
    "watain.": "uncertain_punctuation",
    "stick to your guns.": "uncertain_punctuation",
    "the bloody beetroots.": "uncertain_punctuation",
    "deicide (legion set)": "performance_descriptor",
    "t.t.t. (tribute to thrash)": "performance_descriptor",
    "biohazard (line-up original)": "performance_descriptor",
    "wyatte": "source_spelling_conflict",
    "agressive agricultor": "source_spelling_conflict",
}


def hold_reason(label):
    key = name_key(label)
    return EDITORIAL_HOLD.get(key) if key else "invalid_label"


def review_artifact(review):
    """Return bounded dated nomination rows and an editorial count report."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Motocultor archive")
    raw = (json.dumps(review, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != SCHEMA or review.get("source") != SOURCE
            or review.get("sourceSha256") != HTML_SHA256
            or review.get("referenceHtmlSha256") != REFERENCE_HTML_SHA256
            or review.get("nominalSha256") != NOMINAL_SHA256
            or review.get("renderFingerprintMatched") is not False
            or review.get("quarantineRender") is not True
            or review.get("requiresEditorialReview") is not True
            or review.get("publicationAllowed") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Motocultor quarantine artifact")
    editions = review.get("editions")
    if not isinstance(editions, list) or len(editions) != len(DATES):
        raise ValueError("Incomplete edition inventory")
    rows, reasons, before, after = [], Counter(), set(), set()
    for i, row in enumerate(editions):
        if (row.get("schema") != "grossesondes.music.historical-list-preview.v1"
                or row.get("slug") != "motocultor-festival"
                or row.get("source") != SOURCE or row.get("sourceSha256") != HTML_SHA256
                or row.get("sourceLicense") != "CC-BY-SA-4.0"
                or row.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
                or not row.get("attribution") or not row.get("attributionUrl")
                or row.get("coverage") != "partial" or row.get("performanceVerified") is not False
                or row.get("publicationAllowed") is not False
                or type(row.get("approvalsProposed")) is not int or row["approvalsProposed"] != 0
                or row.get("requiresEditorialReview") is not True
                or (row.get("startDate"), row.get("endDate")) != DATES[i]
                or tuple(row.get("dailyTokenCounts", [])) != DAILY[i]):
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
    nominal = [{k: row[k] for k in ("startDate", "endDate", "dailyTokenCounts", "lineup")}
               for row in editions]
    nominal_raw = json.dumps(nominal, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(nominal_raw).hexdigest() != NOMINAL_SHA256:
        raise ValueError("Changed exact nominal inventory")
    if len(before) != 319 or len(after) != 309 or sum(reasons.values()) != 10:
        raise ValueError("Changed cross-edition inventory")
    return rows, {
        "schema": "grossesondes.music.motocultor-editorial-counts.v1",
        "rawDistinctNames": len(before), "eligibleDistinctNames": len(after),
        "heldDistinctNames": len(before-after),
        "eligibleObservations": sum(len(r["lineup"]) for r in rows),
        "heldObservations": sum(reasons.values()), "holdReasons": dict(sorted(reasons.items())),
        "publicationAllowed": False, "approvalsProposed": 0,
    }
