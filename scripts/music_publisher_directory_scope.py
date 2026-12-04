"""Publisher-side musical scope from independently attributed performer IDs.

Not a publishing contract. Call only with fresh, independently authenticated
official event data and committed trusted registers; never collector payloads.
A venue's exact structured performer sameAs may identify a directory entry,
but no name lookup, co-performer inference or arbitrary URL fetch is allowed.
"""
import re
from urllib.parse import urlsplit

from scripts import concert_artist_scope_contract as scope
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as reciprocal
from scripts import music_international_admission_contract as contract


def identifiers(person):
    """Recognize only canonical HTTPS directory links on the performer itself."""
    scope.require(isinstance(person, dict) and scope.exact(person.get("name"))
                  and scope.folded(person["name"]))
    types = person.get("@type")
    types = [types] if isinstance(types, str) else types
    scope.require(isinstance(types, list) and types in (["MusicGroup"], ["Person"]))
    links = person.get("sameAs", [])
    links = [links] if isinstance(links, str) else links
    scope.require(isinstance(links, list) and len(links) <= 20
                  and all(isinstance(s, str) and 1 <= len(s) <= 2048 for s in links))
    found = {"wikidata": set(), "musicbrainz": set()}
    for url in links:
        if any(ord(c) <= 32 or ord(c) == 127 for c in url):
            raise ValueError("Invalid performer URL")
        p = urlsplit(url)
        if p.hostname not in ("www.wikidata.org", "wikidata.org", "musicbrainz.org"):
            continue
        scope.require(p.scheme == "https" and p.netloc == p.hostname
                      and not p.query and not p.fragment)
        if p.hostname.endswith("wikidata.org"):
            match = re.fullmatch(r"/(?:wiki|entity)/(Q[1-9][0-9]{0,15})", p.path)
            scope.require(match is not None and contract.qid(match[1]))
            found["wikidata"].add(match[1])
        else:
            match = re.fullmatch(r"/artist/([0-9a-f-]{36})", p.path)
            scope.require(match is not None and contract.mbid(match[1]))
            found["musicbrainz"].add(match[1])
    scope.require(all(len(v) <= 1 for v in found.values()))
    return {k: next(iter(v), None) for k,v in found.items()}


def performer_scope(person, single_state, international_state, *, other_known_names,
                    genre_attested):
    """Return one artist's editorial scope, without copying genre metadata.

    The caller independently binds the named event performer, and supplies
    other current/archived catalogue names (including aliases) except for the
    independently resolved performer. This is not a name-to-local-ID resolver.
    """
    scope.require(callable(genre_attested)
                  and isinstance(other_known_names, (list, tuple))
                  and all(scope.folded(n) for n in other_known_names))
    single.validate(single_state)
    owners, revoked_q, revoked_m = reciprocal.validate(international_state)
    ids = identifiers(person)
    q, m = ids["wikidata"], ids["musicbrainz"]
    name = person["name"]
    folded = scope.folded(name)
    scope.require(all(scope.folded(n) != folded for n in other_known_names)
                  and (q is not None or m is not None)
                  and q not in revoked_q and m not in revoked_m)
    keys = {source+":"+i for source,i in ids.items() if i is not None}
    scope.require(not keys.intersection(single_state["revoked"]))
    single_rows = [row for key,row in single_state["artists"].items()
                   if key in keys or scope.folded(row["name"]) == folded]
    international_rows = [row for key,row in international_state["artists"].items()
                          if key == q or row["musicbrainzId"] == m
                          or scope.folded(row["name"]) == folded]
    scope.require(len(single_rows)+len(international_rows) == 1)
    if international_rows:
        row = international_rows[0]
        # Both independently attributed IDs are required for reciprocal reuse.
        reciprocal.lookup(international_state, wikidata_id=q, musicbrainz_id=m,
                          official_artist_name=name)
        mode = "reciprocal"
    else:
        row = single_rows[0]
        source = row["source"]
        scope.require(source in ids and ids[source] == row["sourceIdentifier"]
                      and len(keys) == 1)
        single.lookup(single_state, source=source, identifier=ids[source],
                      official_artist_name=name, other_known_names=other_known_names)
        mode = source
    types = person["@type"]
    kind = "Group" if types in ("MusicGroup", ["MusicGroup"]) else "Person"
    scope.require(row["artistType"] == kind and genre_attested(row["genres"]))
    return {"scope": "artist_music_only", "source": mode,
            "eventPublicationAllowed": False, "genreMetadataCopied": False}
