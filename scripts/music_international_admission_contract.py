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


def verify(wikidata, musicbrainz, *, expected_qid, expected_mbid, genre_attested):
    """Check reciprocal IDs, artist type, name, and matching explicit genres.

    A pair of directory entries is corroborated evidence, not proof that any
    newly discovered concert names this identity. Keep its source IDs and
    genre evidence for subsequent independent editorial acceptance.
    """
    scope.require(qid(expected_qid) and mbid(expected_mbid) and callable(genre_attested)
                  and isinstance(wikidata, dict) and isinstance(musicbrainz, dict))
    scope.require(wikidata.get("id") == expected_qid and wikidata.get("type") == "item"
                  and musicbrainz.get("id") == expected_mbid)
    scope.require(claim_values(wikidata, "P434", "external-id") == {expected_mbid})
    kinds = claim_values(wikidata, "P31", "wikibase-item")
    scope.require(len(kinds) == 1 and KIND.get(next(iter(kinds))) == musicbrainz.get("type")
                  and musicbrainz.get("type") in ("Group", "Person"))
    name = musicbrainz.get("name")
    labels = wikidata.get("labels")
    scope.require(bool(scope.exact(name)) and isinstance(labels, dict))
    names = {scope.exact(row.get("value")) for lang, row in labels.items()
             if lang in ("en", "fr") and isinstance(row, dict)}
    scope.require(scope.exact(name) in names)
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
    scope.require(linked == {expected_qid})
    wd_genres = claim_values(wikidata, "P136", "wikibase-item")
    mb_genres = musicbrainz.get("genres")
    scope.require(isinstance(mb_genres, list) and 1 <= len(mb_genres) <= 100)
    labels = set()
    for row in mb_genres:
        scope.require(isinstance(row, dict) and bool(scope.exact(row.get("name")))
                      and type(row.get("count")) is int and row["count"] > 0)
        labels.add(scope.exact(row["name"]))
    # Reject conflicting electronic-homonym hints instead of relying on a
    # positive metal/punk label elsewhere in the same response.
    scope.require(not any(re.search(r"\b(techno|gabber|hardstyle|hardtek|frenchcore|hardcore dance|electronic dance|hardcore electro|electro hardcore|electronic hardcore|hardcore electronic|hardcore edm)\b", x)
                          for x in labels))
    supported = sorted(g for g in wd_genres if g in GENRES and taxonomy.matches(GENRES[g], labels)
                       and genre_attested([GENRES[g]]))
    scope.require(bool(supported))
    return {"evidenceKind": "reciprocal_international_directory_genre",
            "wikidataId": expected_qid, "musicbrainzId": expected_mbid,
            "name": name, "artistType": musicbrainz["type"],
            "genreQids": supported, "genres": sorted(GENRES[g] for g in supported),
            "genreEvidenceLicenses": dict(GENRE_EVIDENCE_LICENSES),
            "commercialReuseCleared": False,
            "scope": "artist_music_only", "requiresEditorialAdmission": True,
            "eventPublicationAllowed": False}
