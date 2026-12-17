"""Review the exact 2010s licensed artifact, without admitting identities.

Editorial holds are deliberately conservative and never silently rewrite a
source label. A held label may be a valid artist but needs separate review.
"""
import hashlib
import json
import re
from collections import Counter

from automation.concerts.festival_music_encyclopedia import name_key

ARTIFACT_SHA256 = "2db897ba8757da659a815ff3072d0fec79e50b8d451ce900e7dde02d595b2ea6"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=241679087"
HTML_SHA256 = "a042817762d1a2979dbd9f27b7b560b14cd5e92dcd224d8b350f0ffd10533566"
SCHEMA = "grossesondes.music.historical-batch-review.v1"
LANGUAGE_SUFFIX = re.compile(r"\s+\([a-z]{2,3}\)$", re.I)
COMPOUND = re.compile(r"\s/\s")
EDITORIAL_HOLD = frozenset({
    "???", "[[d living dead!]]", "redemption lauréat voice of hell",
    "body count ft ice-t", "grave pleasures (beastmilk)", "john garcia plays kyuss",
    "schirenc plays pungent stench", "hellhammer triumph of death", "gutterdämmerung",
    "bouncil souls", "misanthope", "nigthmare", "los disitentes del sucio motel",
    "t.a.n.k. (think of a new kind)", "guida", "phil campbell and the bastards sons",
})
EXPECTED = (105, 112, 151, 155, 145, 152, 151, 153, 154, 155)
EXPECTED_RETAINED = (99, 110, 144, 145, 136, 141, 143, 147, 149, 150)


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
            or review.get("excludedTables") != [14, 21, 28, 35, 42, 49, 56]
            or review.get("publicationAllowed") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0
            or review.get("requiresEditorialReview") is not True):
        raise ValueError("Unreviewed 2010s archive artifact")
    editions = review.get("editions")
    if not isinstance(editions, list) or len(editions) != 10:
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
                or not row.get("startDate", "").startswith(str(2010+i)+"-")
                or not row.get("endDate", "").startswith(str(2010+i)+"-")):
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
    if len(before) != 1057 or len(after) != 989 or sum(reasons.values()) != 69:
        raise ValueError("Changed cross-edition inventory")
    return rows, {"schema": "grossesondes.music.hellfest-2010s-editorial-counts.v1",
                  "rawDistinctNames": len(before), "eligibleDistinctNames": len(after),
                  "heldDistinctNames": len(before-after),
                  "eligibleObservations": sum(len(r["lineup"]) for r in rows),
                  "heldObservations": sum(reasons.values()),
                  "holdReasons": dict(sorted(reasons.items())),
                  "publicationAllowed": False, "approvalsProposed": 0}
