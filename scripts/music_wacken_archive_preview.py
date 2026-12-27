"""Offline research preview; no source authentication or admission."""
import hashlib
import re
from datetime import date
from automation.concerts.festival_music_encyclopedia import name_key

SOURCE = re.compile(r"https://www\.wacken\.com/(?:en|de)/news-details/[a-z0-9-]+/")
MAX_ROWS = 500

def preview(source, edition, observed_on, today, document, labels):
    if not isinstance(source, str) or not SOURCE.fullmatch(source):
        raise ValueError("Unreviewed source URL")
    if type(edition) is not int or not 1990 <= edition <= today.year + 2:
        raise ValueError("Invalid edition")
    if type(observed_on) is not date or observed_on > today:
        raise ValueError("Invalid observation date")
    if not isinstance(document, bytes) or not 0 < len(document) <= 2_000_000:
        raise ValueError("Invalid document size")
    if not isinstance(labels, list) or not 0 < len(labels) <= MAX_ROWS:
        raise ValueError("Invalid nominal inventory")
    rows = []
    seen = set()
    for label in labels:
        if not isinstance(label, str) or not 0 < len(label) <= 200 or label != label.strip() or any(ord(c) < 32 for c in label):
            raise ValueError("Invalid label")
        key = name_key(label)
        if not key:
            raise ValueError("Invalid normalized label")
        if label in seen:
            continue
        seen.add(label)
        rows.append({"label": label, "nameKey": key, "requiresIdentityReview": True})
    return {"schema": "grossesondes.music.wacken-archive-preview.v1",
            "slug": "wacken-open-air", "edition": edition, "source": source,
            "observedOn": observed_on.isoformat(),
            "documentSha256": hashlib.sha256(document).hexdigest(),
            "sourceAuthenticated": False, "labelsVerifiedAgainstDocument": False,
            "coverage": "unknown", "performanceVerified": False,
            "publicationAllowed": False, "approvalsProposed": 0, "rows": rows}
