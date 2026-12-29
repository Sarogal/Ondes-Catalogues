"""Frozen cross-checked Party.San historical nominations, research only.

The source is partial; 2020/2021 were cancelled; early incomplete editions are omitted.
No observation is a verified performance or an editorial admission.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "partySanHistoricalResearch"
SOURCE = "https://www.party-san.de/history"
ARTIFACT_SHA256 = "bc1f27bce0ecdf18bc3e3f8b812a9e9823def5ea711e6f47d80ce8413b56c9e6"
YEARS = tuple(range(1998, 2020)) + tuple(range(2022, 2027))
HOLD = {"???", "borknager", "cowboy bob and trailer trash"}
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bDJ\b|\^\{", re.I)


def review_artifact(review):
    """Validate an exact immutable source and return research-only editions."""
    if not isinstance(review, dict):
        raise ValueError("Invalid Party.San historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != "grossesondes.music.party-san-historical-research.v1"
            or review.get("source") != SOURCE
            or review.get("dateSources") != ["https://musicbrainz.org/series/494346ac-29f6-448c-a18c-c9a13f10899e",
                                              "https://www.setlist.fm/festivals/partysan-metal-open-air-1bd6bd50.html"]
            or review.get("sourceType") != "cross-checked-factual-artist-date-observations"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Party.San historical research artifact")
    editions = review["editions"]
    if tuple(row["year"] for row in editions) != YEARS:
        raise ValueError("Changed Party.San edition inventory")
    result = []
    for edition in editions:
        year = edition["year"]
        start, end = date(edition["startDate"]), date(edition["endDate"])
        if (not start or not end or start > end
                or not start.startswith(str(year) + "-")
                or not end.startswith(str(year) + "-")
                or not 0 < len(edition["lineup"]) <= 500):
            raise ValueError("Invalid Party.San edition inventory")
        eligible, seen = [], set()
        cancelled = {name_key(label) for label in edition["cancelledLabels"]}
        if set(edition["genreHints"]) != (set(edition["lineup"]) if year >= 2005 else set()):
            raise ValueError("Invalid Party.San documentary genre hints")
        for label in edition["lineup"]:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid Party.San artist label")
            if key in seen or key in HOLD or key in cancelled or NOTE.search(label):
                continue
            seen.add(key)
            eligible.append(label)
        result.append({"slug": "party-san", "startDate": start,
                       "endDate": end, "source": edition["source"], "lineup": eligible,
                       "coverage": "partial", "performanceVerified": False})
    return result
