"""Pure review of a first-party festival performer with independent identity.

Only a privileged reviewer may supply freshly fetched, authenticated raw
MusicEvent and directory entities. The source must have been bound to this
edition independently, not chosen from an intake report. This verifier does
not fetch, store admissions, grant commercial rights or publish concerts.
A specialized festival classification is only a scope-review signal.
"""
import datetime as dt
from urllib.parse import urlsplit

from scripts import concert_artist_scope_contract as scope
from scripts import music_festival_trust_policy as trust
from scripts import music_international_admission_contract as directory

SCHEMA = "grossesondes.music.festival-performer-evidence.v1"


def verify(policy, festival, raw, entity, *, actual_url, expected_mbid,
           expected_name, today, genre_attested):
    scope.require(type(today) is dt.date and callable(genre_attested)
                  and directory.mbid(expected_mbid) and scope.exact(expected_name))
    entries = trust.validate(policy)
    classification = trust.classify(festival, entries, today=today)
    scope.require(classification in trust.POLICIES)
    key = tuple(festival[k] for k in ("slug", "startDate", "endDate"))
    edition = entries[key]
    # The reviewer authenticates source ownership and raw document separately.
    # Require exact approved page, no source URL selected by a performer.
    scope.require(actual_url == edition["reviewUrl"]
                  and isinstance(raw, dict)
                  and raw.get("@type") in ("MusicEvent", "Festival")
                  and raw.get("url") == actual_url
                  and raw.get("startDate") == edition["startDate"]
                  and raw.get("endDate") == edition["endDate"]
                  and raw.get("eventStatus") == "https://schema.org/EventScheduled")
    performers = raw.get("performer")
    scope.require(isinstance(performers, list) and 1 <= len(performers) <= 1000
                  and all(isinstance(p, dict) and scope.exact(p.get("name"))
                          for p in performers))
    folded = scope.folded(expected_name)
    scope.require(bool(folded))
    matches = [p for p in performers if scope.folded(p["name"]) == folded]
    scope.require(len(matches) == 1)
    artist = matches[0]
    scope.require(scope.exact(artist["name"]) == scope.exact(expected_name)
                  and artist.get("@type") in ("MusicGroup", "Person")
                  and artist.get("eventStatus") in (None, "https://schema.org/EventScheduled"))
    links = artist.get("sameAs")
    links = [links] if isinstance(links, str) else links
    scope.require(isinstance(links, list) and 1 <= len(links) <= 30
                  and all(isinstance(x, str) and len(x) <= 2048 for x in links))
    # Exact canonical link explicitly attached to the performer. Names alone
    # never bind a festival artist to a directory identity.
    prefix = "https://musicbrainz.org/artist/"
    mb_links = [x for x in links if urlsplit(x).hostname == "musicbrainz.org"]
    scope.require(mb_links == [prefix + expected_mbid])
    scope.require(isinstance(entity, dict) and entity.get("id") == expected_mbid
                  and scope.exact(entity.get("name")) == scope.exact(expected_name)
                  and entity.get("type") == {"MusicGroup":"Group", "Person":"Person"}[artist["@type"]])
    # Explicit artist-level genres, never inherited from the event or edition.
    genres = artist.get("genre", [])
    genres = [genres] if isinstance(genres, str) else genres
    scope.require(isinstance(genres, list) and len(genres) <= 30
                  and all(scope.exact(g) for g in genres))
    supported = sorted({g for g in genres if genre_attested([g])})
    mb_genres = entity.get("genres", [])
    scope.require(isinstance(mb_genres, list) and len(mb_genres) <= 100
                  and all(isinstance(g, dict) and scope.exact(g.get("name"))
                          and type(g.get("count")) is int and g["count"] > 0
                          for g in mb_genres))
    labels = [g["name"] for g in mb_genres]
    scope.require(not directory.electronic_conflict(genres + labels))
    # An explicit out-of-scope individual genre is not overridden by festival
    # membership. Directory contradictions need review, not fallback.
    scope.require(not genres or supported)
    scope.require(not labels or any(genre_attested([g]) for g in labels))
    if supported:
        outcome = "individual_genre_corroborated"
    elif classification == "specialized_scope_candidate":
        outcome = "specialized_scope_review_required"
    else:
        outcome = "individual_genre_required"
    return {"schema": SCHEMA, "festivalSlug": edition["slug"],
            "festivalStartDate": edition["startDate"], "festivalEndDate": edition["endDate"],
            "sourceUrl": actual_url, "observedOn": today.isoformat(),
            "name": artist["name"], "musicbrainzId": expected_mbid,
            "artistType": entity["type"], "genres": supported,
            "outcome": outcome, "scope": "artist_music_only",
            "requiresEditorialAdmission": True, "commercialReuseCleared": False,
            "admissionAllowed": False, "eventPublicationAllowed": False}
