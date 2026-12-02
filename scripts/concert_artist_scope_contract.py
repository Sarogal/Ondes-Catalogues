"""Independent Publisher-side validation of an existing musical admission.

Only call with the pre-existing, historically validated public catalogue,
before applying any proposed approval. No private research report is trusted.
This contract proves editorial music scope only, never a new concert.
"""
import re
import unicodedata
from collections import defaultdict


def exact(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 160
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        return ""
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def folded(value):
    value = unicodedata.normalize("NFKD", exact(value))
    return " ".join(re.findall(r"[a-z0-9]+", value.encode("ascii", "ignore").decode()))


def require(condition):
    if not condition:
        raise ValueError("Artist editorial admission not independently corroborated")


def verify_published_artist_admission(catalogue, *, artist_id, source_event_id,
                                      proposed_event_id, official_artist_names,
                                      genre_attested):
    """Match one independently named performer to a prior solo admission.

    The caller must pass the Publisher's own genre predicate and the
    pre-proposal catalogue AFTER historical integrity checks and corrections.
    A matching name is insufficient if any known identity shares its
    folded spelling. An accepted historical bill is not individual genre
    evidence and its labels must not be copied as new event genre metadata.
    """
    require(isinstance(catalogue, dict) and catalogue.get("schemaVersion") == 1
            and isinstance(catalogue.get("artists"), list)
            and isinstance(catalogue.get("events"), list)
            and callable(genre_attested))
    require(all(isinstance(x, str) and 1 <= len(x) <= 160
                for x in (artist_id, source_event_id, proposed_event_id))
            and source_event_id != proposed_event_id
            and isinstance(official_artist_names, list)
            and 1 <= len(official_artist_names) <= 30
            and all(exact(n) for n in official_artist_names))
    names = defaultdict(set)
    collisions = defaultdict(set)
    records = {}
    for artist in catalogue["artists"]:
        require(isinstance(artist, dict)
                and isinstance(artist.get("id"), str)
                and artist["id"] not in records
                and bool(exact(artist.get("name"))))
        aid = artist["id"]
        aliases = artist.get("aliases", [])
        require(isinstance(aliases, list) and all(exact(n) for n in aliases))
        records[aid] = artist
        for label in [artist["name"], *aliases]:
            names[exact(label)].add(aid)
            if folded(label):
                collisions[folded(label)].add(aid)

    def matches(label):
        key = folded(label)
        return bool(key) and names.get(exact(label)) == {artist_id} and (
            collisions.get(key) == {artist_id})

    retired = catalogue.get("retiredArtistIds", [])
    exclusions = catalogue.get("editorialExclusions", [])
    require(isinstance(retired, list) and all(isinstance(x, str) for x in retired)
            and isinstance(exclusions, list)
            and all(isinstance(x, dict) and isinstance(x.get("eventId"), str)
                    for x in exclusions))
    require(artist_id in records and artist_id not in retired
            and matches(records[artist_id]["name"])
            and sum(matches(name) for name in official_artist_names) == 1
            and source_event_id not in {x["eventId"] for x in exclusions})
    rows = [e for e in catalogue["events"] if isinstance(e, dict)
            and e.get("id") == source_event_id]
    require(len(rows) == 1)
    event = rows[0]
    genres = event.get("genres")
    require(event.get("status") == "confirmed"
            and event.get("artistIds") == [artist_id]
            and matches(event.get("title"))
            and isinstance(genres, list) and 1 <= len(genres) <= 20
            and all(isinstance(g, str) and 2 <= len(g.strip()) <= 80
                    and genre_attested([g]) for g in genres))
    return {
        "artistId": artist_id,
        "sourceEventId": source_event_id,
        "evidenceKind": "confirmed_published_solo_bill",
        "scope": "artist_music_only",
        "eventPublicationAllowed": False,
    }


def verify_archived_artist_admission(current, historical, *, revoked_source_event_ids,
                                     revoked_artist_ids, artist_id, source_event_id,
                                     proposed_event_id, official_artist_names,
                                     genre_attested):
    """Revalidate a historical admission after catalogue rotation.

    TRUST BOUNDARY: current and historical must be independently authenticated
    Publisher catalogues, both predating the proposal. The caller must obtain
    historical from trusted publication history, never from an approval or a
    collector report, and supply cumulative editorial revocations from that
    same trusted history. This pure function does not authenticate storage.
    Absence from the active catalogue alone is not a revocation.
    """
    for catalogue in (current, historical):
        require(isinstance(catalogue, dict) and catalogue.get("schemaVersion") == 1
                and isinstance(catalogue.get("artists"), list)
                and isinstance(catalogue.get("events"), list))
    for ids in (revoked_source_event_ids, revoked_artist_ids):
        require(isinstance(ids, (list, tuple, set, frozenset))
                and all(isinstance(x, str) and x for x in ids))
    require(source_event_id not in revoked_source_event_ids
            and artist_id not in revoked_artist_ids)
    kwargs = dict(artist_id=artist_id, source_event_id=source_event_id,
                  proposed_event_id=proposed_event_id,
                  official_artist_names=official_artist_names,
                  genre_attested=genre_attested)
    # Prove the original admission independently before considering rotation.
    verify_published_artist_admission(historical, **kwargs)

    def identities(catalogue):
        result = {}
        for row in catalogue["artists"]:
            require(isinstance(row, dict) and isinstance(row.get("id"), str)
                    and row["id"] not in result and exact(row.get("name"))
                    and isinstance(row.get("aliases", []), list)
                    and all(exact(n) for n in row.get("aliases", [])))
            result[row["id"]] = row
        return result

    old, live = identities(historical), identities(current)
    # An unexplained rename needs independent editorial identity review.
    if artist_id in live:
        require(exact(live[artist_id]["name"]) == exact(old[artist_id]["name"]))
    # Preserve archived identities for collision detection, but use the latest
    # aliases for identities still present. Removed aliases are not authority.
    combined = {**old, **live}
    # Reject collisions introduced by newer or archived names; the original
    # proof above also checks the historical aliases.
    current_events = [e for e in current["events"] if isinstance(e, dict)
                      and e.get("id") == source_event_id]
    require(len(current_events) <= 1)
    source = current_events or [e for e in historical["events"]
                                if isinstance(e, dict)
                                and e.get("id") == source_event_id]
    # Current corrections win over an old favourable observation.
    evidence_view = dict(current, artists=list(combined.values()), events=source)
    return verify_published_artist_admission(evidence_view, **kwargs)
