"""Read-only common musical name index. No identity merge or event authority.

Private source documents remain the owners of their evidence. This index
returns typed references for research by Concerts, Festivals and future
poster readers, never an identity or genre decision based on a name alone.
"""
from collections import defaultdict

from festival_music_encyclopedia import name_key

SCHEMA = "grossesondes.music.common-name-index.v1"


def _mapping(doc, schema, field, gate="publicationAllowed"):
    if (not isinstance(doc, dict) or doc.get("schema") != schema
            or doc.get(gate) is not False
            or not isinstance(doc.get(field), dict)):
        raise ValueError("Invalid musical source document")
    return doc[field]


def _labels(value):
    if not isinstance(value, list):
        raise ValueError("Invalid musical names")
    return [label for label in value if name_key(label)]


def build(encyclopedia, festival_research, international):
    """Build a deterministic in-memory index; inputs are never modified.

    international is the admissions registry itself, not its scheduler wrapper.
    Exact name/alias overlap is a navigation hint, not a cross-source merge.
    The returned index contains no genre claims or logo assets.
    """
    concerts = _mapping(encyclopedia,
        "grossesondes.concert.artist-encyclopedia.v1", "artists")
    festivals = _mapping(festival_research,
        "grossesondes.music.festival-wikidata-research.v1", "festivalNames")
    admitted = _mapping(international,
        "grossesondes.music.international-admissions.v1", "artists",
        "eventPublicationAllowed")
    if (encyclopedia.get("approvalsProposed") != 0
            or festival_research.get("approvalsProposed") != 0):
        raise ValueError("Unexpected musical approval proposals")
    revoked_q = international.get("revokedWikidataIds")
    revoked_m = international.get("revokedMusicBrainzIds")
    if not isinstance(revoked_q, list) or not isinstance(revoked_m, list):
        raise ValueError("Missing revocation lists")
    names = defaultdict(set)
    totals = dict.fromkeys(("concert", "festival_name", "international"), 0)

    def add(kind, ident, labels):
        if not isinstance(ident, str) or not ident:
            raise ValueError("Missing musical reference")
        keys = {name_key(label) for label in labels} - {""}
        if not keys:
            raise ValueError("Missing musical name")
        totals[kind] += 1
        for key in keys:
            names[key].add((kind, ident))

    for ident, row in concerts.items():
        if (not isinstance(row, dict) or row.get("artistId") != ident
                or row.get("publicationAllowed") is not False):
            raise ValueError("Invalid local artist")
        if row.get("status") == "catalogue_identity":
            add("concert", ident, [row.get("name"), *_labels(row.get("aliases"))])
    for ident, row in festivals.items():
        if (not isinstance(row, dict) or row.get("festivalNameId") != ident
                or row.get("publicationAllowed") is not False):
            raise ValueError("Invalid festival name")
        if row.get("archived") is False or row.get("futureConcertResearchEnabled") is True:
            add("festival_name", ident, _labels(row.get("observedNames")))
    for ident, row in admitted.items():
        if (not isinstance(row, dict) or row.get("wikidataId") != ident
                or row.get("eventPublicationAllowed") is not False
                or row.get("scope") != "artist_music_only"):
            raise ValueError("Invalid international artist")
        if (row.get("status") == "accepted" and ident not in revoked_q
                and row.get("musicbrainzId") not in revoked_m):
            add("international", ident, [row.get("name")])
    buckets = {key: [{"source": kind, "reference": ident}
                     for kind, ident in sorted(refs)]
               for key, refs in sorted(names.items())}
    return {
        "schema": SCHEMA, "publicationAllowed": False, "approvalsProposed": 0,
        "counts": {"referencesBySource": totals, "distinctNameKeys": len(buckets),
                   "multiReferenceNames": sum(len(v) > 1 for v in buckets.values())},
        "nameBuckets": buckets,
    }


def lookup(index, name):
    """Return all exact normalized name references, never pick a winner."""
    buckets = _mapping(index, SCHEMA, "nameBuckets")
    refs = buckets.get(name_key(name), [])
    return {"references": [dict(row) for row in refs],
            "identityResolved": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False,
            "requiresDisambiguation": len(refs) > 1}
