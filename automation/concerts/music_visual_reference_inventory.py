"""Private logo reference inventory: metadata only, no network or publication.

A logo is linked to a typed artist identifier, never to a spelling alone.
Source observations are preserved separately from image bytes and rights.
A record is not an authenticated artist or event, even when its source is
an official page. This inventory does not download, display or match images.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from urllib.parse import urlsplit

from scripts import music_international_admission_registry as international_registry

SCHEMA = "grossesondes.music.visual-references.v1"
KINDS = frozenset({"concert", "international"})
SOURCE_KINDS = frozenset({"artist_official", "label_official",
                          "promoter_official", "festival_official",
                          "wikimedia_commons"})
VARIANTS = frozenset({"wordmark", "symbol", "combined", "unknown"})
RIGHTS = frozenset({"unknown", "restricted", "license_documented",
                    "permission_documented"})
SHA = re.compile(r"[0-9a-f]{64}")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}")


def _require(condition):
    if not condition:
        raise ValueError("Invalid visual reference metadata")


def _https(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return False
    if any(ord(c) <= 32 or ord(c) == 127 for c in value) or "\\" in value:
        return False
    try:
        u = urlsplit(value)
        return bool(u.scheme == "https" and u.hostname and
                    not u.username and not u.password and not u.fragment)
    except ValueError:
        return False


def empty():
    return {"schema": SCHEMA, "publicationAllowed": False,
            "eventPublicationAllowed": False, "references": []}


def _validate_row(row):
    fields = {"artistSource", "artistReference", "sourceKind", "sourcePage",
              "imageUrl", "observedAt", "variant", "sha256", "rightsStatus",
              "rightsEvidenceUrl"}
    _require(isinstance(row, dict) and set(row) == fields)
    _require(row["artistSource"] in KINDS and
             isinstance(row["artistReference"], str) and
             IDENT.fullmatch(row["artistReference"]))
    if row["artistSource"] == "international":
        _require(re.fullmatch(r"Q[1-9][0-9]{0,15}", row["artistReference"]))
    _require(row["sourceKind"] in SOURCE_KINDS and row["variant"] in VARIANTS)
    _require(_https(row["sourcePage"]) and _https(row["imageUrl"]))
    try:
        day = dt.date.fromisoformat(row["observedAt"])
        _require(day.isoformat() == row["observedAt"])
    except (ValueError, TypeError):
        raise ValueError("Invalid visual observation date") from None
    digest = row["sha256"]
    _require(digest is None or isinstance(digest, str) and SHA.fullmatch(digest))
    _require(row["rightsStatus"] in RIGHTS)
    rights_url = row["rightsEvidenceUrl"]
    _require(rights_url is None or _https(rights_url))
    if row["rightsStatus"] in {"license_documented", "permission_documented"}:
        _require(_https(rights_url))
    return dict(row)


def _key(row):
    return tuple(str(row[k]) for k in sorted(row))


def validate(state):
    _require(isinstance(state, dict) and state.get("schema") == SCHEMA
             and state.get("publicationAllowed") is False
             and state.get("eventPublicationAllowed") is False
             and isinstance(state.get("references"), list))
    rows = [_validate_row(row) for row in state["references"]]
    _require(len({_key(row) for row in rows}) == len(rows))
    return rows


def eligible_artist_refs(encyclopedia, international, *, today):
    """Research only for artists already qualified in Grosses Ondes' scope.

    Use the established musical admission rules, not a second genre taxonomy.
    Festival name hints and unqualified catalogue identities are insufficient.
    International Person entries may represent band members, not band logos.
    Local qualified billed acts have no reliable Group/Person field yet.
    Both documents must come from the trusted current private pipeline.
    """
    _require(type(today) is dt.date and isinstance(encyclopedia, dict)
             and encyclopedia.get("schema") == "grossesondes.concert.artist-encyclopedia.v1"
             and encyclopedia.get("publicationAllowed") is False
             and encyclopedia.get("approvalsProposed") == 0
             and encyclopedia.get("asOf") == today.isoformat()
             and isinstance(encyclopedia.get("artists"), dict))
    international_registry.validate(international)
    eligible = set()
    for ident, row in encyclopedia["artists"].items():
        _require(isinstance(row, dict) and row.get("artistId") == ident
                 and row.get("publicationAllowed") is False)
        receipt = row.get("editorialEligibility")
        if (row.get("status") == "catalogue_identity"
                and isinstance(receipt, dict)
                and receipt.get("status") == "accepted"
                and receipt.get("scope") == "artist_music_only"
                and receipt.get("eventPublicationAllowed") is False
                and isinstance(receipt.get("basis"), list)
                and bool(set(receipt["basis"]) & {
                    "verified_individual_genre", "confirmed_published_solo_bill"})):
            eligible.add(("concert", ident))
    for ident, row in international["artists"].items():
        if (row["artistType"] == "Group"
                and dt.date.fromisoformat(row["admittedAt"]) <= today):
            eligible.add(("international", ident))
    return frozenset(eligible)


def _identity(row):
    return row["artistSource"], row["artistReference"]


def active_references(state, *, encyclopedia, international, today):
    """Reapply current scope so revoked or retired logos cannot be reused."""
    eligible = eligible_artist_refs(encyclopedia, international, today=today)
    return [row for row in validate(state) if _identity(row) in eligible]


def add(state, observations, *, encyclopedia, international, today):
    """Append only scoped observations; retain historical metadata separately."""
    eligible = eligible_artist_refs(encyclopedia, international, today=today)
    old = validate(state)
    _require(isinstance(observations, list))
    records = {_key(row): row for row in old}
    for observation in observations:
        row = _validate_row(observation)
        _require(_identity(row) in eligible)
        records.setdefault(_key(row), row)
    return {**empty(), "references": [records[k] for k in sorted(records)]}


def coverage(state):
    """Report counts only; repeated image bytes may be shared or misattributed."""
    rows = validate(state)
    artists = set()
    hashes = defaultdict(set)
    for row in rows:
        identity = (row["artistSource"], row["artistReference"])
        artists.add(identity)
        if row["sha256"]:
            hashes[row["sha256"]].add(identity)
    return {"observations": len(rows), "artistReferencesWithObservations": len(artists),
            "distinctImageHashes": len(hashes),
            "hashesWithMultipleArtistReferences": sum(len(ids) > 1 for ids in hashes.values()),
            "rightsUnknown": sum(row["rightsStatus"] == "unknown" for row in rows),
            "publicationAllowed": False, "eventPublicationAllowed": False}
