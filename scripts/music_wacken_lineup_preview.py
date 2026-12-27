"""Offline reader of rendered Wacken line-up HTML; never an admission source.

The live site uses client-rendered artist cards. Raw HTTP HTML may be empty.
The rolling URL does not authenticate the edition, completeness or performance.
"""
import hashlib
import re
from datetime import date
from html.parser import HTMLParser

from automation.concerts.festival_music_encyclopedia import name_key

SOURCE = "https://www.wacken.com/en/line-ups/bands/"
CARD = re.compile(r"#/bandfilter/([a-z0-9][a-z0-9_-]{0,159})#artistdetail")
MAX_ROWS = 500
MAX_BYTES = 2_000_000


class _Cards(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.slug = None
        self.title = None
        self.in_title = False
        self.in_badge = False
        self.badge_seen = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.in_title or self.in_badge:
            raise ValueError("Unexpected markup inside artist heading")
        if tag == "a":
            if self.slug is not None:
                raise ValueError("Nested artist link")
            href = attrs.get("href") or ""
            match = CARD.fullmatch(href)
            if href.startswith("#/bandfilter/") and not match:
                raise ValueError("Unexpected artist link format")
            if match:
                self.slug = match.group(1)
                self.title = None
                self.badge_seen = False
        elif self.slug is not None and tag == "h5":
            classes = set((attrs.get("class") or "").split())
            # Rendered cards may have one explicitly marked special-show badge
            # AFTER the primary name. It is not a second artist identity.
            if classes == {"card-title", "special-band-badge"}:
                if self.title is None or self.badge_seen:
                    raise ValueError("Unexpected special-show badge")
                self.badge_seen = self.in_badge = True
            elif self.title is None and {"card-title", "text-center"} <= classes and "special-band-badge" not in classes:
                self.title = []
                self.in_title = True
            else:
                raise ValueError("Unexpected artist heading")

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)

    def handle_endtag(self, tag):
        if self.in_title or self.in_badge:
            if tag != "h5":
                raise ValueError("Unclosed artist heading")
            self.in_title = self.in_badge = False
        elif tag == "a" and self.slug is not None:
            label = "".join(self.title or []).strip()
            key = name_key(label)
            if not key or len(self.rows) >= MAX_ROWS:
                raise ValueError("Invalid or oversized artist inventory")
            self.rows.append({"sourceArtistSlug": self.slug, "label": label,
                              "nameKey": key, "requiresIdentityReview": True})
            self.slug = None
            self.title = None


def preview_lineup(source, edition, observed_on, today, document):
    """Read nominal hints from supplied bytes, not a network response."""
    if source != SOURCE:
        raise ValueError("Unsupported line-up URL")
    if type(today) is not date or type(observed_on) is not date or observed_on > today:
        raise ValueError("Invalid observation date")
    if type(edition) is not int or not 1990 <= edition <= today.year + 2:
        raise ValueError("Invalid declared edition")
    if not isinstance(document, bytes) or not 0 < len(document) <= MAX_BYTES:
        raise ValueError("Invalid document size")
    parser = _Cards()
    parser.feed(document.decode("utf-8", errors="strict"))
    parser.close()
    if parser.slug is not None or not parser.rows:
        raise ValueError("Incomplete or absent rendered artist inventory")
    by_slug = {}
    for row in parser.rows:
        slug = row["sourceArtistSlug"]
        if slug in by_slug:
            if by_slug[slug] != row:
                raise ValueError("Conflicting labels for one source slug")
        else:
            by_slug[slug] = row
    return {"schema": "grossesondes.music.wacken-lineup-preview.v1",
            "source": source, "slug": "wacken-open-air", "declaredEdition": edition,
            "editionVerified": False, "observedOn": observed_on.isoformat(),
            "documentSha256": hashlib.sha256(document).hexdigest(),
            "labelsVerifiedAgainstDocument": True, "sourceAuthenticated": False,
            "coverage": "unknown", "performanceVerified": False,
            "publicationAllowed": False, "approvalsProposed": 0,
            "rows": list(by_slug.values())}
