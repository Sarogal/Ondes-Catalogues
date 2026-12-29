"""Frozen CC BY-SA Summer Breeze historical nominations, research only.

The source is partial; 1998 is absent and 2020/2021 were cancelled.
No observation is a verified performance or an editorial admission.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "summerBreezeHistoricalResearch"
SOURCE = "https://de.wikipedia.org/w/index.php?oldid=271758943&title=Summer_Breeze%2FLine-ups"
ARTIFACT_SHA256 = "e0de5c9e4755226e3079fadfcca36e59513bc609daae10f7ff2cd5bff50818bd"
YEARS = (1997,) + tuple(range(1999, 2020)) + tuple(range(2022, 2027))
HOLD = {"ac/dx", "jasta vs. windstein", "ski king & band",
        "tarja turunen & marco hietala", "blasmusik illenschwang",
        "fantasy filmfest presents: \"metalhead\""}
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bDJ\b|\^\{", re.I)


def review_artifact(review):
    """Validate an exact immutable source and return research-only editions."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Summer Breeze historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != "grossesondes.music.summer-breeze-historical-research.v1"
            or review.get("source") != SOURCE
            or review.get("sourceLicense") != "CC-BY-SA-4.0"
            or review.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Summer Breeze historical research artifact")
    editions = review["editions"]
    if tuple(row["year"] for row in editions) != YEARS:
        raise ValueError("Changed Summer Breeze edition inventory")
    result = []
    for edition in editions:
        year = edition["year"]
        start, end = date(edition["startDate"]), date(edition["endDate"])
        if (not start or not end or start > end
                or not start.startswith(str(year) + "-")
                or not end.startswith(str(year) + "-")
                or not 0 < len(edition["lineup"]) <= 500):
            raise ValueError("Invalid Summer Breeze edition inventory")
        eligible, seen = [], set()
        for label in edition["lineup"]:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid Summer Breeze artist label")
            if key in seen or key in HOLD or NOTE.search(label):
                continue
            seen.add(key)
            eligible.append(label)
        result.append({"slug": "summer-breeze", "startDate": start,
                       "endDate": end, "source": SOURCE, "lineup": eligible,
                       "coverage": "partial", "performanceVerified": False})
    return result
