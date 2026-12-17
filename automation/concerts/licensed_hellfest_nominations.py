"""Read the exact licensed Hellfest review artifact as research nominations.

The raw review file is the attribution and license record. No assertion of
identity, genre, actual performance or publication authority is made here.
A changed artifact requires a new reviewed digest and explicit code review.
"""
import hashlib
import json
import re

ARTIFACT_SHA256 = "ae9c0ad3a79b9b07b5ee41004300b1fc35cb26020c9aef43466ee3443a7ee515"
SCHEMA = "grossesondes.music.licensed-historical-review.v1"
SOURCE = "https://fr.wikipedia.org/w/index.php?oldid=241631329"
LANGUAGE_SUFFIX = re.compile(r"\s+\([a-z]{2,3}\)$", re.I)
COMPOUND = re.compile(r"\s/\s")
# Observed source spelling needs individual review, not speculative repair.
EDITORIAL_HOLD = frozenset({"today is a day"})


def nominations(review):
    """Return isolated source rows without silently correcting raw labels."""
    from automation.concerts.festival_music_encyclopedia import name_key

    if not isinstance(review, dict):
        raise ValueError("Invalid licensed archive review")
    raw = (json.dumps(review, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if (hashlib.sha256(raw).hexdigest() != ARTIFACT_SHA256
            or review.get("schema") != SCHEMA or review.get("source") != SOURCE
            or review.get("sourceLicense") != "CC-BY-SA-4.0"
            or review.get("publicationAllowed") is not False
            or review.get("approvalsProposed") != 0
            or review.get("requiresEditorialReview") is not True):
        raise ValueError("Unreviewed licensed archive artifact")
    result = []
    for row in review["editions"]:
        names = [name for name in row["lineup"]
                 if name_key(name) and not LANGUAGE_SUFFIX.search(name)
                 and not COMPOUND.search(name) and name_key(name) not in EDITORIAL_HOLD]
        result.append({
            "slug": row["slug"], "startDate": row["startDate"], "endDate": row["endDate"],
            "source": SOURCE, "lineup": names, "coverage": "partial",
            "performanceVerified": False,
        })
    return result
