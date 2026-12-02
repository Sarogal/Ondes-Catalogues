"""Pure private durable single-source artist admission registry.

Only an independently authorized reviewer may call the admission functions
with fresh raw data and authenticated bindings. State must be read from
trusted private storage. No generic acceptance of collector-produced proof
objects. No I/O, automatic identity merging, publication or commercial rights.
"""
import copy
import datetime as dt
import hashlib
from urllib.parse import urlsplit

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_independent_source_evidence as evidence

SCHEMA = "grossesondes.music.private-single-source-admissions.v1"
LICENSES = {"wikidata": "CC0-1.0", "musicbrainz": "CC-BY-NC-SA-3.0",
            "official_site": "first-party-factual-genre-no-content-reuse"}
MAX_ARTISTS = 50000


def empty():
    return {"schema": SCHEMA, "artists": {}, "revoked": [],
            "eventPublicationAllowed": False}


def identity(source, identifier):
    scope.require(source in LICENSES and isinstance(identifier, str))
    if source == "wikidata":
        scope.require(contract.qid(identifier))
    elif source == "musicbrainz":
        scope.require(contract.mbid(identifier))
    else:
        scope.require(len(identifier) == 64 and
                      all(c in "0123456789abcdef" for c in identifier))
    return source + ":" + identifier


def date(value):
    scope.require(isinstance(value, str))
    day = dt.date.fromisoformat(value)
    scope.require(day.isoformat() == value)
    return day


def validate(state):
    scope.require(isinstance(state, dict) and set(state) == set(empty())
                  and state["schema"] == SCHEMA and state["eventPublicationAllowed"] is False
                  and isinstance(state["artists"], dict)
                  and len(state["artists"]) <= MAX_ARTISTS)
    revoked = state["revoked"]
    scope.require(isinstance(revoked, list) and len(revoked) <= MAX_ARTISTS
                  and all(isinstance(k, str) and ":" in k for k in revoked)
                  and revoked == sorted(set(revoked)))
    for key in revoked:
        scope.require(identity(*key.split(":", 1)) == key)
    for key, row in state["artists"].items():
        scope.require(isinstance(row, dict) and set(row) == {
            "source", "sourceIdentifier", "sourceUrl", "name", "artistType",
            "genres", "genreEvidenceLicense", "commercialReuseCleared",
            "scope", "status", "admittedAt", "eventPublicationAllowed"})
        source, identifier = row["source"], row["sourceIdentifier"]
        scope.require(key == identity(source, identifier) and key not in revoked
                      and scope.exact(row["name"]) and scope.folded(row["name"])
                      and row["artistType"] in ("Group", "Person")
                      and row["genreEvidenceLicense"] == LICENSES[source]
                      and row["commercialReuseCleared"] is False
                      and row["scope"] == "artist_music_only" and row["status"] == "accepted"
                      and row["eventPublicationAllowed"] is False)
        url = row["sourceUrl"]
        scope.require(isinstance(url, str) and 1 <= len(url) <= 2048)
        if source == "wikidata":
            scope.require(url == contract.WIKIDATA + identifier)
        elif source == "musicbrainz":
            scope.require(url == "https://musicbrainz.org/artist/" + identifier)
        else:
            p = urlsplit(url)
            scope.require(p.scheme == "https" and bool(p.hostname) and
                          not p.username and not p.password and not p.query and not p.fragment
                          and p.port in (None, 443)
                          and hashlib.sha256(url.encode("utf-8")).hexdigest() == identifier)
        genres = row["genres"]
        scope.require(isinstance(genres, list) and 1 <= len(genres) <= 100
                      and all(scope.exact(g) for g in genres)
                      and genres == sorted(set(genres)))
        if source != "official_site":
            scope.require(set(genres).issubset(contract.GENRES.values()))
        date(row["admittedAt"])


def _admit(prior, proof, *, today):
    # Private internal transition, called ONLY on independently verified raw
    # source data through the three entry points below.
    validate(prior)
    scope.require(type(today) is dt.date
                  and proof["observedOn"] == today.isoformat()
                  and proof["requiresEditorialAdmission"] is True)
    key = identity(proof["source"], proof["sourceIdentifier"])
    scope.require(key not in prior["revoked"])
    old = prior["artists"].get(key)
    if old:
        scope.require(scope.exact(old["name"]) == scope.exact(proof["name"])
                      and old["artistType"] == proof["artistType"]
                      and old["sourceUrl"] == proof["sourceUrl"]
                      and date(old["admittedAt"]) <= today)
        # Do not silently replace durable evidence, even if genres changed.
        return copy.deepcopy(prior)
    result = copy.deepcopy(prior)
    row = {k: v for k, v in proof.items()
           if k not in ("schema", "requiresEditorialAdmission", "observedOn")}
    row.update(status="accepted", admittedAt=today.isoformat())
    result["artists"][key] = row
    validate(result)
    return result


def admit_wikidata(prior, entity, *, expected_qid, expected_name, today, genre_attested):
    return _admit(prior, evidence.wikidata(entity, expected_qid=expected_qid,
                  expected_name=expected_name, today=today, genre_attested=genre_attested), today=today)


def admit_musicbrainz(prior, entity, *, expected_mbid, expected_name, today, genre_attested):
    return _admit(prior, evidence.musicbrainz(entity, expected_mbid=expected_mbid,
                  expected_name=expected_name, today=today, genre_attested=genre_attested), today=today)


def admit_official_site(prior, source, catalogue, html, actual_url, *, today, genre_attested):
    return _admit(prior, evidence.official_site(source, catalogue, html, actual_url,
                  today=today, genre_attested=genre_attested), today=today)


def revoke(prior, *, source, identifier):
    validate(prior)
    key = identity(source, identifier)
    scope.require(key in prior["artists"])
    result = copy.deepcopy(prior)
    del result["artists"][key]
    result["revoked"] = sorted(set(result["revoked"]) | {key})
    validate(result)
    return result


def lookup(state, *, source, identifier, official_artist_name, other_known_names=()):
    """Artist scope only; caller independently resolves the source identity.

    Known names in other trusted registries must be supplied by the future
    integration. No name-only admission or silent cross-source merge.
    """
    validate(state)
    key = identity(source, identifier)
    row = state["artists"].get(key)
    scope.require(row is not None
                  and scope.exact(row["name"]) == scope.exact(official_artist_name)
                  and isinstance(other_known_names, (list, tuple))
                  and all(scope.folded(n) for n in other_known_names))
    name = scope.folded(row["name"])
    scope.require(sum(scope.folded(v["name"]) == name for v in state["artists"].values()) == 1
                  and all(scope.folded(n) != name for n in other_known_names))
    return {"source": source, "sourceIdentifier": identifier,
            "scope": "artist_music_only", "eventPublicationAllowed": False}
