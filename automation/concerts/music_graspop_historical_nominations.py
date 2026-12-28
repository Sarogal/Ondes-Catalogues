"""Frozen CC BY-SA Graspop archive, research nominations only.

The source omits 2016–2020 and marks 2021 cancelled. Its documented days
and artist labels are partial observations, never proof of performance.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "graspopHistoricalResearch"
SOURCE = "https://de.wikipedia.org/w/index.php?oldid=270150312&title=Graspop_Metal_Meeting%2FLine-ups"
ARTIFACT_SHA256 = "4f094473456d1835ce93ed8b9ca87ffbd79789047d526cd2645915443a9d7b6c"
YEARS = tuple(range(1996, 2016)) + (2022, 2023, 2024, 2025)
REPLACED = {2009: {"killswitch engage", "five finger death punch", "flyleaf"},
            2011: {"ozzy osbourne"}}
HOLD = {"ozzy & friends", "ihsahn & leprous", "max & igor cavalera"}
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bDJ\b", re.I)


def review_artifact(review):
    """Validate the immutable artifact and return edition-level name hints."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Graspop historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != "grossesondes.music.graspop-historical-research.v1"
            or review.get("source") != SOURCE
            or review.get("sourceLicense") != "CC-BY-SA-4.0"
            or review.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Graspop historical research artifact")
    editions = review["editions"]
    if tuple(row["year"] for row in editions) != YEARS:
        raise ValueError("Changed Graspop edition inventory")
    result = []
    for edition in editions:
        year = edition["year"]
        days = edition["days"]
        if not 1 <= len(days) <= 4:
            raise ValueError("Invalid Graspop documented days")
        dates = [date(day["date"]) for day in days]
        if (not all(d and d.startswith(str(year) + "-") for d in dates)
                or dates != sorted(set(dates))):
            raise ValueError("Invalid Graspop dates")
        eligible, seen = [], set()
        for day in days:
            if not 0 < len(day["lineup"]) <= 100:
                raise ValueError("Invalid Graspop daily inventory")
            for label in day["lineup"]:
                key = name_key(label)
                if not key:
                    raise ValueError("Invalid Graspop artist label")
                if key in seen or key in HOLD or key in REPLACED.get(year, ()) or NOTE.search(label):
                    continue
                seen.add(key)
                eligible.append(label)
        result.append({"slug": "graspop-metal-meeting", "startDate": dates[0],
                       "endDate": dates[-1], "source": SOURCE, "lineup": eligible,
                       "coverage": "partial", "performanceVerified": False})
    return result
