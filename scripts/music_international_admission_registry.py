"""Durable international musical admissions, not event publication authority.

Pure transitions for a trusted Publisher-owned registry. The caller must
authenticate previous state and obtain raw API evidence independently.
A collector's status, genre hint or name-only match can never admit an artist.
An admission has no expiry. Explicit editorial revocations are sticky.
"""
import copy
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract

SCHEMA = "grossesondes.music.international-admissions.v1"


def empty():
    return {"schema": SCHEMA, "artists": {}, "revokedWikidataIds": [],
            "revokedMusicBrainzIds": [], "eventPublicationAllowed": False}


def identifiers(values, valid):
    scope.require(isinstance(values, list) and all(valid(v) for v in values)
                  and len(values) == len(set(values)))
    return set(values)


def observed_date(value):
    scope.require(isinstance(value, str))
    try:
        day = dt.date.fromisoformat(value)
    except ValueError:
        raise ValueError("Invalid admission observation date") from None
    scope.require(day.isoformat() == value)
    return day


def validate(state):
    scope.require(isinstance(state, dict) and state.get("schema") == SCHEMA
                  and state.get("eventPublicationAllowed") is False
                  and isinstance(state.get("artists"), dict))
    revoked_q = identifiers(state.get("revokedWikidataIds"), contract.qid)
    revoked_m = identifiers(state.get("revokedMusicBrainzIds"), contract.mbid)
    owners = {}
    for q, row in state["artists"].items():
        scope.require(contract.qid(q) and isinstance(row, dict)
                      and row.get("wikidataId") == q
                      and contract.mbid(row.get("musicbrainzId"))
                      and q not in revoked_q
                      and row["musicbrainzId"] not in revoked_m
                      and row["musicbrainzId"] not in owners
                      and bool(scope.exact(row.get("name")))
                      and row.get("artistType") in ("Group", "Person")
                      and row.get("evidenceKind") == "reciprocal_international_directory_genre"
                      and row.get("scope") == "artist_music_only"
                      and row.get("status") == "accepted"
                      and row.get("eventPublicationAllowed") is False)
        # Legacy records lack provenance; never infer commercial clearance.
        if "genreEvidenceBySource" in row or "genreConfidence" in row:
            sources = row.get("genreEvidenceBySource")
            scope.require(isinstance(sources, dict) and bool(sources)
                          and set(sources).issubset(contract.GENRE_EVIDENCE_LICENSES)
                          and row.get("genreEvidenceLicenses") == {
                              k: contract.GENRE_EVIDENCE_LICENSES[k] for k in sources}
                          and row.get("commercialReuseCleared") is False)
            wd = identifiers(sources.get("wikidata:P136", []), contract.qid)
            mb = identifiers(sources.get("musicbrainz:genre-associations", []), contract.qid)
            scope.require(all(sources.values()) and (wd | mb).issubset(contract.GENRES))
            level, combined = contract.genre_decision(wd, mb, wd_present=bool(wd),
                                                       mb_present=bool(mb))
            scope.require(level in contract.QUALIFIED_LEVELS
                          and row.get("genreConfidence") == level
                          and row.get("genreQids") == combined)
        elif "genreEvidenceLicenses" in row or "commercialReuseCleared" in row:
            scope.require(row.get("genreEvidenceLicenses") == contract.GENRE_EVIDENCE_LICENSES
                          and row.get("commercialReuseCleared") is False)
        genres = identifiers(row.get("genreQids"), contract.qid)
        scope.require(bool(genres) and genres.issubset(contract.GENRES)
                      and row.get("genres") == sorted(contract.GENRES[g] for g in genres))
        observed_date(row.get("admittedAt"))
        owners[row["musicbrainzId"]] = q
    return owners, revoked_q, revoked_m


def admit(state, wikidata, musicbrainz, *, expected_qid, expected_mbid,
          today, genre_attested):
    """Apply the explicit reciprocal-directory admission policy.

    Only call in an independently authorized review context with fresh API
    entities. The same identity is idempotent and keeps its first admission
    date. Identity changes require explicit review rather than replacement.
    """
    owners, revoked_q, revoked_m = validate(state)
    scope.require(type(today) is dt.date
                  and expected_qid not in revoked_q and expected_mbid not in revoked_m)
    proof = contract.verify(wikidata, musicbrainz, expected_qid=expected_qid,
                            expected_mbid=expected_mbid, genre_attested=genre_attested)
    scope.require(owners.get(expected_mbid, expected_qid) == expected_qid)
    previous = state["artists"].get(expected_qid)
    if previous is not None:
        scope.require(previous["musicbrainzId"] == expected_mbid
                      and scope.exact(previous["name"]) == scope.exact(proof["name"])
                      and previous["artistType"] == proof["artistType"]
                      and observed_date(previous["admittedAt"]) <= today)
        # Reverification is not necessary for existing admissions; a changed
        # source is a review signal, not silent replacement of durable proof.
        return copy.deepcopy(state)
    result = copy.deepcopy(state)
    proof.pop("requiresEditorialAdmission")
    proof.update(status="accepted", admittedAt=today.isoformat())
    result["artists"][expected_qid] = proof
    validate(result)
    return result


def revoke(state, *, wikidata_id, musicbrainz_id):
    """Apply an independently authorized editorial revocation, never a hint."""
    owners, revoked_q, revoked_m = validate(state)
    scope.require(contract.qid(wikidata_id) and contract.mbid(musicbrainz_id)
                  and owners.get(musicbrainz_id, wikidata_id) == wikidata_id)
    row = state["artists"].get(wikidata_id)
    scope.require(row is not None and row["musicbrainzId"] == musicbrainz_id)
    result = copy.deepcopy(state)
    del result["artists"][wikidata_id]
    result["revokedWikidataIds"] = sorted(revoked_q | {wikidata_id})
    result["revokedMusicBrainzIds"] = sorted(revoked_m | {musicbrainz_id})
    validate(result)
    return result


def lookup(state, *, wikidata_id, musicbrainz_id, official_artist_name):
    """Return scope only for an independently resolved event performer.

    IDs must be obtained by the caller's independent identity check, not by
    searching the stored name. A known homonym blocks even an exact match
    until disambiguation is explicitly implemented. No network request.
    """
    validate(state)
    scope.require(contract.qid(wikidata_id) and contract.mbid(musicbrainz_id))
    row = state["artists"].get(wikidata_id)
    scope.require(row is not None and row["musicbrainzId"] == musicbrainz_id
                  and scope.exact(row["name"]) == scope.exact(official_artist_name)
                  and bool(scope.folded(row["name"])))
    key = scope.folded(row["name"])
    scope.require(sum(scope.folded(x["name"]) == key
                      for x in state["artists"].values()) == 1)
    return {"wikidataId": wikidata_id, "musicbrainzId": musicbrainz_id,
            "evidenceKind": row["evidenceKind"], "scope": "artist_music_only",
            "eventPublicationAllowed": False}
