"""Frozen CC BY-SA Brutal Assault historical nominations, research only.

The source is partial; 1996–1998 are month-only and 2020/2021 were cancelled.
No observation is a verified performance or an editorial admission.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "brutalAssaultHistoricalResearch"
SOURCE = "https://de.wikipedia.org/w/index.php?oldid=269340584&title=Brutal_Assault%2FLine-ups"
ARTIFACT_SHA256 = "a2ac6b00183a2eab71ab0611cbba3d34726fb365e042c63ea8ea43dc11231665"
YEARS = tuple(range(1999, 2020)) + tuple(range(2022, 2026))
HOLD = {"abbath performs immortal", "destruction derby", "igra/cybersheep",
        "igra/cybersheep soundsystem", "chci pnutí & dj hordes: igra/cybersheep soundsystems"}
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bDJ\b|\^\{", re.I)


def review_artifact(review):
    """Validate an exact immutable source and return research-only editions."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Brutal Assault historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != "grossesondes.music.brutal-assault-historical-research.v1"
            or review.get("source") != SOURCE
            or review.get("sourceLicense") != "CC-BY-SA-4.0"
            or review.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Brutal Assault historical research artifact")
    if tuple(row["year"] for row in review["undatedEditions"]) != (1996, 1997, 1998):
        raise ValueError("Changed undated Brutal Assault inventory")
    editions = review["editions"]
    if tuple(row["year"] for row in editions) != YEARS:
        raise ValueError("Changed Brutal Assault edition inventory")
    result = []
    for edition in editions:
        year = edition["year"]
        start, end = date(edition["startDate"]), date(edition["endDate"])
        if (not start or not end or start > end
                or not start.startswith(str(year) + "-")
                or not end.startswith(str(year) + "-")
                or not 0 < len(edition["lineup"]) <= 500):
            raise ValueError("Invalid Brutal Assault edition inventory")
        eligible, seen = [], set()
        cancelled = {name_key(label) for label in edition.get("cancelledLabels", [])}
        for label in edition["lineup"]:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid Brutal Assault artist label")
            if key in seen or key in HOLD or key in cancelled or NOTE.search(label):
                continue
            seen.add(key)
            eligible.append(label)
        result.append({"slug": "brutal-assault", "startDate": start,
                       "endDate": end, "source": SOURCE, "lineup": eligible,
                       "coverage": "partial", "performanceVerified": False})
    return result
