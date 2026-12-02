"""Independent artist-only evidence from a single authenticated source.

The privileged reviewer must fetch raw entities from the fixed directory
endpoints, or fetch a separately authenticated first-party site with robots
and network safety checks. Expected identity and official source bindings
must come from that reviewer, never from a discovery report. This module
does not fetch, persist, grant editorial admission or publish events.

An existing cross-directory identifier is routed to reciprocal review rather
than ignored. Absence of such an identifier is not an identity conflict.
"""
import datetime as dt
import hashlib
from pathlib import Path
import sys
from urllib.parse import urlsplit

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_genre_taxonomy as taxonomy

# A Wikidata human is not necessarily a musical performer. Require an
# explicit musician or singer occupation in the single-directory route.
MUSIC_OCCUPATIONS = {"Q639669", "Q177220"}


def _proof(source, identifier, name, artist_type, genres, *, today,
           source_url, license_id, genre_attested):
    scope.require(type(today) is dt.date and scope.exact(name)
                  and artist_type in ("Group", "Person")
                  and callable(genre_attested))
    supported = sorted({label for label in genres if genre_attested([label])})
    scope.require(bool(supported))
    return {"schema": "grossesondes.music.independent-source-evidence.v1",
            "source": source, "sourceIdentifier": identifier, "sourceUrl": source_url,
            "name": name, "artistType": artist_type, "genres": supported,
            "observedOn": today.isoformat(), "genreEvidenceLicense": license_id,
            "commercialReuseCleared": False, "scope": "artist_music_only",
            "requiresEditorialAdmission": True, "eventPublicationAllowed": False}


def wikidata(entity, *, expected_qid, expected_name, today, genre_attested):
    scope.require(contract.qid(expected_qid) and scope.exact(expected_name)
                  and isinstance(entity, dict) and entity.get("id") == expected_qid
                  and entity.get("type") == "item" and "missing" not in entity)
    scope.require(not contract.claim_values(entity, "P434", "external-id"))
    kinds = contract.claim_values(entity, "P31", "wikibase-item")
    scope.require(len(kinds) == 1 and next(iter(kinds)) in contract.KIND)
    kind = contract.KIND[next(iter(kinds))]
    if kind == "Person":
        occupations = contract.claim_values(entity, "P106", "wikibase-item")
        scope.require(bool(occupations & MUSIC_OCCUPATIONS))
    labels = entity.get("labels")
    scope.require(isinstance(labels, dict))
    names = [row.get("value") for lang, row in labels.items()
             if lang in ("en", "fr") and isinstance(row, dict)
             and scope.exact(row.get("value")) == scope.exact(expected_name)]
    scope.require(bool(names))
    claims = contract.claim_values(entity, "P136", "wikibase-item")
    genres = [taxonomy.GENRES[q] for q in sorted(claims & taxonomy.GENRES.keys())]
    return _proof("wikidata", expected_qid, names[0], kind, genres, today=today,
                  source_url=contract.WIKIDATA + expected_qid, license_id="CC0-1.0",
                  genre_attested=genre_attested)


def musicbrainz(entity, *, expected_mbid, expected_name, today, genre_attested):
    scope.require(contract.mbid(expected_mbid) and scope.exact(expected_name)
                  and isinstance(entity, dict) and entity.get("id") == expected_mbid
                  and scope.exact(entity.get("name")) == scope.exact(expected_name)
                  and entity.get("type") in ("Group", "Person"))
    relations = entity.get("relations")
    scope.require(isinstance(relations, list) and len(relations) <= 500
                  and all(isinstance(row, dict) for row in relations))
    # A linked identity must use the reciprocal path; no bypass of a conflict.
    scope.require(not any(row.get("type") == "wikidata" and row.get("ended") is not True
                          for row in relations))
    rows = entity.get("genres")
    scope.require(isinstance(rows, list) and 1 <= len(rows) <= 100
                  and all(isinstance(row, dict) and scope.exact(row.get("name"))
                          and type(row.get("count")) is int and row["count"] > 0
                          for row in rows))
    labels = [row["name"] for row in rows]
    # Reuse the Publisher's predicate for individual genre scope. A mixed
    # artist may have non-metal influences; no inference from tags alone.
    genres = [label for label in taxonomy.GENRES.values() if taxonomy.matches(label, labels)]
    return _proof("musicbrainz", expected_mbid, entity["name"], entity["type"],
                  genres, today=today, source_url="https://musicbrainz.org/artist/" + expected_mbid,
                  license_id="CC-BY-NC-SA-3.0", genre_attested=genre_attested)


def official_site(source, catalogue, html, actual_url, *, today, genre_attested):
    """Reuse the existing first-party parser on an independently trusted binding.

    Source and catalogue must be authenticated by the reviewer beforehand.
    HTTPS and matching name alone do not authenticate a website. Do not pass
    an unreviewed discovery source or allow a fallback from conflicting data.
    """
    scope.require(isinstance(source, dict) and source.get("sourceRole") == "artist_official"
                  and source.get("enabled") is True
                  and isinstance(catalogue, dict) and isinstance(catalogue.get("artists"), list)
                  and isinstance(html, str) and 0 < len(html) <= 600_000
                  and type(today) is dt.date
                  and isinstance(source.get("url"), str) and isinstance(actual_url, str)
                  and source["url"] == actual_url)
    url = urlsplit(actual_url)
    scope.require(url.scheme == "https" and bool(url.hostname)
                  and not url.username and not url.password and not url.query and not url.fragment
                  and url.port in (None, 443))
    rows = [r for r in catalogue["artists"] if isinstance(r, dict)
            and r.get("id") == source.get("artistId")]
    scope.require(len(rows) == 1 and scope.exact(rows[0].get("name"))
                  and rows[0].get("artistType") in ("Group", "Person"))
    artist = rows[0]
    # These are the existing generic, independently reviewed site extractors.
    root = str(Path(__file__).resolve().parents[1] / "automation" / "concerts")
    if root not in sys.path:
        sys.path.insert(0, root)
    import artist_genre_knowledge as knowledge
    import artist_genre_preflight as preflight
    try:
        fact = knowledge.independently_verify_artist_profile(
            source, catalogue, html, actual_url, today)
    except ValueError:
        # Existing fallback explicitly refuses an unresolved structured profile.
        fact = preflight._direct_official_description(
            source, catalogue, html, actual_url, today)
    scope.require(fact.get("artistId") == artist["id"]
                  and fact.get("artistName") == artist["name"]
                  and fact.get("publicationAllowed") is False
                  and fact.get("eventDateLocationAndLineupProved") is False)
    identifier = hashlib.sha256(actual_url.encode("utf-8")).hexdigest()
    return _proof("official_site", identifier, artist["name"], artist["artistType"],
                  fact["genres"], today=today, source_url=actual_url,
                  license_id="first-party-factual-genre-no-content-reuse",
                  genre_attested=genre_attested)
