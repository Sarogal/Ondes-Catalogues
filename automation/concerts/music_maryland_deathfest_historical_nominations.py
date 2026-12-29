"""Frozen CC BY-SA Maryland Deathfest historical nominations, research only.

The source is partial; 2020/2021 were cancelled and 2023 was skipped.
No observation is a verified performance or an editorial admission.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "marylandDeathfestHistoricalResearch"
SOURCE = "https://de.wikipedia.org/w/index.php?oldid=267609691&title=Maryland_Deathfest"
ARTIFACT_SHA256 = "1b6be399f871a42e2f6be6555e3da7c2aa65a80579d00a7841d674d23d77296b"
YEARS = tuple(range(2003, 2020)) + (2022, 2024, 2025, 2026)
HOLD = {"mobb deep", "???"}
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bDJ\b|\^\{", re.I)


def review_artifact(review):
    """Validate an exact immutable source and return research-only editions."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Maryland Deathfest historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != "grossesondes.music.maryland-deathfest-historical-research.v1"
            or review.get("source") != SOURCE
            or review.get("corroboratingSource") != "https://deathfests.com/history/"
            or review.get("sourceLicense") != "CC-BY-SA-4.0"
            or review.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Maryland Deathfest historical research artifact")
    editions = review["editions"]
    if tuple(row["year"] for row in editions) != YEARS:
        raise ValueError("Changed Maryland Deathfest edition inventory")
    result = []
    for edition in editions:
        year = edition["year"]
        start, end = date(edition["startDate"]), date(edition["endDate"])
        if (not start or not end or start > end
                or not start.startswith(str(year) + "-")
                or not end.startswith(str(year) + "-")
                or not 0 < len(edition["lineup"]) <= 500):
            raise ValueError("Invalid Maryland Deathfest edition inventory")
        eligible, seen = [], set()
        for label in edition["lineup"]:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid Maryland Deathfest artist label")
            if key in seen or key in HOLD or NOTE.search(label):
                continue
            seen.add(key)
            eligible.append(label)
        result.append({"slug": "maryland-deathfest", "startDate": start,
                       "endDate": end, "source": SOURCE, "lineup": eligible,
                       "coverage": "partial", "performanceVerified": False})
    return result
