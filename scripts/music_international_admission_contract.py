"""Independent international artist evidence contract.

Inputs must be fresh entity responses obtained by an independent trusted
reviewer directly from the fixed Wikidata and MusicBrainz APIs, never the
collector's summaries. This module is a pure verifier, not a network client,
persistent admission authority, or permission to publish any event.
"""
import re
import uuid

from scripts import concert_artist_scope_contract as scope

QID = re.compile(r"Q[1-9][0-9]{0,15}")
from scripts import music_international_genre_taxonomy as taxonomy

GENRES = taxonomy.GENRES
KIND = {"Q215380": "Group", "Q5": "Person"}
WIKIDATA = "https://www.wikidata.org/wiki/"
GENRE_EVIDENCE_LICENSES = {"wikidata:P136": "CC0-1.0",
                           "musicbrainz:genre-associations": "CC-BY-NC-SA-3.0"}


# Fixed classifications only; never retain source text, identifiers or labels.
UNCONFIRMED_REASONS = frozenset({
    "wikidata_link_mismatch", "musicbrainz_link_mismatch", "artist_type_mismatch",
    "artist_name_mismatch", "electronic_genre_conflict", "other_genre_review",
    "no_supported_genre", "invalid_or_conflicting_evidence",
})


class UnconfirmedEvidence(ValueError):
    def __init__(self, reason):
        scope.require(isinstance(reason, str) and reason in UNCONFIRMED_REASONS)
        self.reason = reason
        super().__init__("international artist evidence unconfirmed")


def require_evidence(condition, reason):
    if not condition:
        raise UnconfirmedEvidence(reason)


def mbid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def qid(value):
    return isinstance(value, str) and QID.fullmatch(value) is not None


def claim_values(entity, prop, datatype):
    claims = entity.get("claims")
    scope.require(isinstance(claims, dict))
    rows = claims.get(prop, [])
    scope.require(isinstance(rows, list) and len(rows) <= 100)
    values = set()
    for claim in rows:
        scope.require(isinstance(claim, dict)
                      and claim.get("rank") in ("normal", "preferred", "deprecated"))
        if claim["rank"] == "deprecated":
            continue
        snak = claim.get("mainsnak")
        scope.require(isinstance(snak, dict) and snak.get("property") == prop
                      and snak.get("snaktype") == "value"
                      and snak.get("datatype") == datatype)
        data = snak.get("datavalue")
        scope.require(isinstance(data, dict))
        value = data.get("value")
        if datatype == "wikibase-item":
            scope.require(data.get("type") == "wikibase-entityid"
                          and isinstance(value, dict) and value.get("entity-type") == "item"
                          and qid(value.get("id")))
            value = value["id"]
        else:
            scope.require(data.get("type") == "string" and mbid(value))
        values.add(value)
    return values


QUALIFIED_LEVELS = {"shared_genre", "compatible_genres", "wikidata_only", "musicbrainz_only"}


def electronic_conflict(labels):
    return any(re.search(r"\b(techno|gabber|hardstyle|hardtek|frenchcore|hardcore dance|electronic dance|hardcore electro|electro hardcore|electronic hardcore|hardcore electronic|hardcore edm)\b",
                         taxonomy.label_key(x)) for x in labels)


def genre_decision(wd, mb, *, wd_present, mb_present):
    """Missing is not contradictory. Different in-scope genres are compatible."""
    scope.require(type(wd_present) is bool and type(mb_present) is bool
                  and isinstance(wd, set) and isinstance(mb, set)
                  and (wd | mb).issubset(GENRES)
                  and (not wd or wd_present) and (not mb or mb_present))
    if wd and mb:
        return ("shared_genre" if wd & mb else "compatible_genres", sorted(wd | mb))
    if wd and not mb_present:
        return "wikidata_only", sorted(wd)
    if mb and not wd_present:
        return "musicbrainz_only", sorted(mb)
    if wd or mb:
        return "other_genre_review", []
    return "no_supported_genre", []


def verify(wikidata, musicbrainz, *, expected_qid, expected_mbid, genre_attested):
    """Check reciprocal identity independently of explicit musical scope.

    A pair of directory entries is corroborated evidence, not proof that any
    newly discovered concert names this identity. Keep its source IDs and
    genre evidence for subsequent independent editorial acceptance.
    """
    scope.require(qid(expected_qid) and mbid(expected_mbid) and callable(genre_attested)
                  and isinstance(wikidata, dict) and isinstance(musicbrainz, dict))
    scope.require(wikidata.get("id") == expected_qid and wikidata.get("type") == "item"
                  and musicbrainz.get("id") == expected_mbid)
    require_evidence(claim_values(wikidata, "P434", "external-id") == {expected_mbid},
                     "wikidata_link_mismatch")
    kinds = claim_values(wikidata, "P31", "wikibase-item")
    require_evidence(len(kinds) == 1 and KIND.get(next(iter(kinds))) == musicbrainz.get("type")
                     and musicbrainz.get("type") in ("Group", "Person"), "artist_type_mismatch")
    name = musicbrainz.get("name")
    labels = wikidata.get("labels")
    scope.require(bool(scope.exact(name)) and isinstance(labels, dict))
    names = {scope.exact(row.get("value")) for lang, row in labels.items()
             if lang in ("en", "fr") and isinstance(row, dict)}
    require_evidence(scope.exact(name) in names, "artist_name_mismatch")
    relations = musicbrainz.get("relations")
    scope.require(isinstance(relations, list) and len(relations) <= 500)
    linked = set()
    for row in relations:
        scope.require(isinstance(row, dict))
        if row.get("type") != "wikidata" or row.get("ended") is True:
            continue
        url = row.get("url")
        target = url.get("resource") if isinstance(url, dict) else None
        scope.require(row.get("target-type") == "url" and isinstance(target, str))
        # Fixed canonical HTTPS relation only; no redirects or fuzzy matching.
        scope.require(target.startswith(WIKIDATA) and qid(target[len(WIKIDATA):]))
        linked.add(target[len(WIKIDATA):])
    require_evidence(linked == {expected_qid}, "musicbrainz_link_mismatch")
    wd_genres = claim_values(wikidata, "P136", "wikibase-item")
    mb_genres = musicbrainz.get("genres", [])
    scope.require(isinstance(mb_genres, list) and len(mb_genres) <= 100)
    labels = set()
    for row in mb_genres:
        scope.require(isinstance(row, dict) and bool(scope.exact(row.get("name")))
                      and type(row.get("count")) is int and row["count"] > 0)
        labels.add(scope.exact(row["name"]))
    require_evidence(not electronic_conflict(labels), "electronic_genre_conflict")
    wd = {q for q in wd_genres if q in GENRES and genre_attested([GENRES[q]])}
    mb = {q for q, label in GENRES.items() if taxonomy.matches(label, labels)
          and genre_attested([label])}
    level, supported = genre_decision(wd, mb, wd_present=bool(wd_genres),
                                      mb_present=bool(labels))
    require_evidence(level in QUALIFIED_LEVELS, level)
    sources = {}
    if wd:
        sources["wikidata:P136"] = sorted(wd)
    if mb:
        sources["musicbrainz:genre-associations"] = sorted(mb)
    return {"evidenceKind": "reciprocal_international_directory_genre",
            "wikidataId": expected_qid, "musicbrainzId": expected_mbid,
            "name": name, "artistType": musicbrainz["type"],
            "genreQids": supported, "genres": sorted(GENRES[g] for g in supported),
            "genreEvidenceLicenses": {k: GENRE_EVIDENCE_LICENSES[k] for k in sources},
            "genreEvidenceBySource": sources, "genreConfidence": level,
            "commercialReuseCleared": False,
            "scope": "artist_music_only", "requiresEditorialAdmission": True,
            "eventPublicationAllowed": False}
