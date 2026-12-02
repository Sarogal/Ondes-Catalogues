"""Publisher-owned musical admission memory, independent of active dates.

Pure state transition only. Both inputs MUST come from independently trusted
Publisher storage; do not pass collector reports or candidate catalogues.
This module neither authenticates storage nor authorizes event publication.
"""
import copy

from scripts import concert_artist_scope_contract as scope

SCHEMA = "grossesondes.music.publisher-admission-registry.v1"
FIELDS = ("id", "title", "artistIds", "genres", "status")


def indexed(rows):
    scope.require(isinstance(rows, list))
    result = {}
    for row in rows:
        scope.require(isinstance(row, dict) and isinstance(row.get("id"), str)
                      and bool(row["id"]) and row["id"] not in result)
        result[row["id"]] = row
    return result


def id_set(value):
    scope.require(isinstance(value, list) and all(isinstance(x, str) and x for x in value)
                  and len(value) == len(set(value)))
    return set(value)


def exclusions(catalogue):
    rows = catalogue.get("editorialExclusions", [])
    scope.require(isinstance(rows, list) and all(
        isinstance(x, dict) and isinstance(x.get("eventId"), str) and x["eventId"]
        for x in rows))
    return {x["eventId"] for x in rows}


def identity(row):
    scope.require(bool(scope.exact(row.get("name")))
                  and isinstance(row.get("aliases", []), list)
                  and all(scope.exact(x) for x in row.get("aliases", [])))
    return {"id": row["id"], "name": row["name"],
            "aliases": copy.deepcopy(row.get("aliases", []))}


def receipt(row):
    return {k: copy.deepcopy(row.get(k)) for k in FIELDS}


def empty():
    return {"schema": SCHEMA, "snapshot": {"schemaVersion": 1, "artists": [],
            "events": []}, "revokedEventIds": [], "revokedArtistIds": [],
            "eventPublicationAllowed": False}


def unpack(registry):
    scope.require(isinstance(registry, dict) and registry.get("schema") == SCHEMA
                  and registry.get("eventPublicationAllowed") is False)
    snapshot = registry.get("snapshot")
    scope.require(isinstance(snapshot, dict) and snapshot.get("schemaVersion") == 1)
    artists = {k: identity(v) for k, v in indexed(snapshot.get("artists")).items()}
    events = indexed(snapshot.get("events"))
    revoked_events = id_set(registry.get("revokedEventIds"))
    revoked_artists = id_set(registry.get("revokedArtistIds"))
    scope.require(not revoked_events.intersection(events))
    for row in events.values():
        ids = row.get("artistIds")
        scope.require(isinstance(ids, list) and len(ids) == 1
                      and isinstance(ids[0], str) and ids[0] in artists
                      and ids[0] not in revoked_artists
                      and row.get("status") == "confirmed")
    return artists, events, revoked_events, revoked_artists


def advance(previous, published, *, genre_attested):
    """Update from a validated, committed catalogue, never a proposed event.

    Explicit corrections are sticky: a changed scope-defining source cannot
    silently regain its old receipt after later rotation. Identity renames
    require a new independent admission; mere absence never revokes anything.
    """
    old_artists, old_events, revoked_events, revoked_artists = unpack(previous)
    scope.require(isinstance(published, dict) and published.get("schemaVersion") == 1
                  and callable(genre_attested))
    live_artists = {k: identity(v) for k, v in indexed(published.get("artists")).items()}
    live_events = indexed(published.get("events"))
    revoked_events.update(exclusions(published))
    revoked_artists.update(id_set(published.get("retiredArtistIds", [])))
    renamed = {aid for aid in old_artists.keys() & live_artists.keys()
               if scope.exact(old_artists[aid]["name"]) != scope.exact(live_artists[aid]["name"])}
    artists = {**old_artists, **live_artists}
    events = {}
    for eid, row in old_events.items():
        aid = row["artistIds"][0]
        if (aid in revoked_artists or aid in renamed
                or (eid in live_events and receipt(live_events[eid]) != receipt(row))):
            revoked_events.add(eid)
        if eid not in revoked_events:
            events[eid] = receipt(row)

    # Archived identities are included in collision detection when admitting
    # a new source. Only already published, independently relevant solo bills
    # can seed this registry; no date or artist from a private report is used.
    evidence_view = dict(published, artists=list(artists.values()),
                         retiredArtistIds=sorted(revoked_artists),
                         editorialExclusions=[{"eventId": eid} for eid in sorted(revoked_events)])
    for eid, row in live_events.items():
        ids = row.get("artistIds")
        if (eid in revoked_events or eid in events or not isinstance(ids, list)
                or len(ids) != 1 or not isinstance(ids[0], str)
                or ids[0] not in live_artists or ids[0] in revoked_artists):
            continue
        aid = ids[0]
        # An internal sentinel cannot authorize any proposal. The existing
        # verifier only uses it to reject self-admission.
        sentinel = "registry-bootstrap-not-an-event"
        if eid == sentinel:
            continue
        try:
            scope.verify_published_artist_admission(
                evidence_view, artist_id=aid, source_event_id=eid,
                proposed_event_id=sentinel,
                official_artist_names=[live_artists[aid]["name"]],
                genre_attested=genre_attested)
        except ValueError:
            continue
        events[eid] = receipt(row)
    result = {"schema": SCHEMA, "snapshot": {"schemaVersion": 1,
              "artists": [artists[k] for k in sorted(artists)],
              "events": [events[k] for k in sorted(events)]},
              "revokedEventIds": sorted(revoked_events),
              "revokedArtistIds": sorted(revoked_artists),
              "eventPublicationAllowed": False}
    unpack(result)
    return result


def verify(registry, current, *, artist_id, source_event_id, proposed_event_id,
           official_artist_names, genre_attested):
    """Recheck a stored receipt against current independently validated state."""
    _, stored_events, _, _ = unpack(registry)
    scope.require(isinstance(current, dict) and source_event_id in stored_events)
    live_events = indexed(current.get("events"))
    if source_event_id in live_events:
        # A stale stored receipt must not survive even a correction to another
        # in-scope genre. The next refresh will persist its revocation.
        scope.require(receipt(live_events[source_event_id]) ==
                      receipt(stored_events[source_event_id]))
    return scope.verify_archived_artist_admission(
        current, registry["snapshot"], artist_id=artist_id,
        source_event_id=source_event_id, proposed_event_id=proposed_event_id,
        official_artist_names=official_artist_names, genre_attested=genre_attested,
        revoked_source_event_ids=registry["revokedEventIds"],
        revoked_artist_ids=registry["revokedArtistIds"])
