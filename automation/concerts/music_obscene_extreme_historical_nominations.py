"""Frozen cross-checked Obscene Extreme historical nominations, research only.

The source is partial; 2020 was cancelled; world tour editions are excluded.
No observation is a verified performance or an editorial admission.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "obsceneExtremeHistoricalResearch"
SOURCE = "https://www.obsceneextreme.cz/en/bands/history"
ARTIFACT_SHA256 = "1493598c4cfc3e47a721ff3b8071c3336ee8bdf029d604f305b898256f558bc3"
YEARS = tuple(range(1999, 2020)) + tuple(range(2021, 2027))
HOLD = {"???"}
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bDJ\b|\^\{", re.I)


def review_artifact(review):
    """Validate an exact immutable source and return research-only editions."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Obscene Extreme historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != "grossesondes.music.obscene-extreme-historical-research.v1"
            or review.get("source") != SOURCE
            or review.get("corroboratingSource") != "https://buyer-api.darkzin.cz/historie-festivalu/historie-obscene-extreme/"
            or review.get("sourceType") != "cross-checked-factual-artist-date-observations"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Obscene Extreme historical research artifact")
    editions = review["editions"]
    if tuple(row["year"] for row in editions) != YEARS:
        raise ValueError("Changed Obscene Extreme edition inventory")
    result = []
    for edition in editions:
        year = edition["year"]
        start, end = date(edition["startDate"]), date(edition["endDate"])
        if (not start or not end or start > end
                or not start.startswith(str(year) + "-")
                or not end.startswith(str(year) + "-")
                or not 0 < len(edition["lineup"]) <= 500):
            raise ValueError("Invalid Obscene Extreme edition inventory")
        eligible, seen = [], set()
        for label in edition["lineup"]:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid Obscene Extreme artist label")
            if key in seen or key in HOLD or NOTE.search(label):
                continue
            seen.add(key)
            eligible.append(label)
        result.append({"slug": "obscene-extreme", "startDate": start,
                       "endDate": end, "source": SOURCE, "lineup": eligible,
                       "coverage": "partial", "performanceVerified": False})
    return result
