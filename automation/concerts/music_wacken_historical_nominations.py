"""Pinned CC BY-SA Wacken 1990–2019 nominations; never editorial admissions.

The rendered source has mismatched advertised counts in some editions and
may include non-musical acts. Coverage is deliberately partial. The exact
artifact is frozen; future revisions need a separate explicit review.
"""
import hashlib
import json
import re

from automation.concerts.festival_music_encyclopedia import date, name_key

FIELD = "wackenHistoricalResearch"
RECENT_FIELD = "wackenRecentHistoricalResearch"
RECENT_ARTIFACT_SHA256 = "64693e695d25938c5cb5ee87ac349c1c6020a74fd4658f278a42672ff3076369"
RECENT_YEARS = (2022, 2023, 2024, 2025, 2026)
RECENT_HOLD = frozenset({"kay ray", "adrian kühn und franzi kusche", "metalchor e.v.", "adrian pauls rockin’ roncalli show", "wacken firefighters", "victims of madness"})
SOURCE = "https://de.wikipedia.org/w/index.php?oldid=272287265&title=Wacken_Open_Air%2FLine-ups"
ARTIFACT_SHA256 = "0a6d6a1f5b6e812bf9bc0b5a77b4bc4ac6a02f471ce5abf0cf79fe2344d2a00e"
NOTE = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bspecial guests?\b|\bmit\b|\bfirefighters\b|\bDJ\b|\+ Guests", re.I)
HOLD = frozenset({
    "rage & lingua mortis orchestra", "doro & warlock 86", "paul di’ anno & killers",
    "paul di’anno & killers", "accept & orchestra", "apocalyptica & orchestra",
    "eric fish & friends", "hansen & friends", "max & igor cavalera return to roots",
    "livekaraoke rockstarz", "reverend jürgen & igor", "roland grapow & band",
    "henry rollins", "wacken firefighters", "markus krebs", "bülent ceylan",
    "victims of madness", "wacken slam battle", "hellzapoppin",
})


def review_artifact(review):
    """Return bounded past edition nominations; labels are not identities."""
    return _review(review, ARTIFACT_SHA256, "grossesondes.music.wacken-historical-research.v1", tuple(range(1990, 2020)))


def review_recent_artifact(review):
    """Separate immutable continuation; cancellations never nominate a name."""
    return _review(review, RECENT_ARTIFACT_SHA256, "grossesondes.music.wacken-historical-research-recent.v1", RECENT_YEARS, recent=True)


def _review(review, digest, schema, years, *, recent=False):
    if not isinstance(review, dict):
        raise ValueError("Invalid Wacken historical research artifact")
    raw = json.dumps(review, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != digest
            or review.get("schema") != schema
            or review.get("source") != SOURCE
            or review.get("sourceLicense") != "CC-BY-SA-4.0"
            or review.get("licenseUrl") != "https://creativecommons.org/licenses/by-sa/4.0/"
            or review.get("coverage") != "partial"
            or review.get("publicationAllowed") is not False
            or review.get("performanceVerified") is not False
            or type(review.get("approvalsProposed")) is not int
            or review["approvalsProposed"] != 0):
        raise ValueError("Unreviewed Wacken historical research artifact")
    editions = review["editions"]
    if len(editions) != len(years):
        raise ValueError("Incomplete Wacken edition inventory")
    result = []
    for year, edition in zip(years, editions):
        start, end = date(edition["startDate"]), date(edition["endDate"])
        if (edition["year"] != year or not start or not end
                or not start <= end or not start.startswith(str(year))
                or not end.startswith(str(year)) or not 0 < len(edition["lineup"]) <= 1000):
            raise ValueError("Invalid Wacken edition inventory")
        cancelled = {name_key(label) for label in edition["cancelledLabels"]} if recent else set()
        if recent and ("" in cancelled or (year == 2025 and (start != "2025-07-30"
                or edition.get("dateCorrectionSource") != "https://www.wacken.com/en/news-details/thank-you-metalheads-woa-2025-is-sold-out!/"))):
            raise ValueError("Invalid Wacken recent edition provenance")
        eligible = []
        seen = set()
        for label in edition["lineup"]:
            key = name_key(label)
            if not key:
                raise ValueError("Invalid Wacken artist label")
            if key in seen or key in HOLD or key in cancelled or NOTE.search(label) or (recent and key in RECENT_HOLD):
                continue
            seen.add(key)
            eligible.append(label)
        result.append({"slug": "wacken-open-air", "startDate": start, "endDate": end,
                       "source": SOURCE, "lineup": eligible, "coverage": "partial",
                       "performanceVerified": False})
    return result
