"""Bounded read-only replay of unresolved street conflicts at known venues.

Requires an existing independent official source and the shared advisory cache.
The observer cannot change the geographic verifier's result. A corroboration
is a research dossier only; neither a proposal nor a Publisher input.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter

import acceslibre_street_conflict as conflict
import existing_venue_geo_evidence as evidence

MAX_VENUES = 4


def replay(catalogue, today, lookup, *, slot=0, limit=MAX_VENUES,
           source_for=evidence.registered_venue_source,
           verify=evidence.verify_venue_source):
    if (type(today) is not dt.date or type(slot) is not int or slot < 0
            or type(limit) is not int or not 1 <= limit <= MAX_VENUES
            or not isinstance(catalogue, dict)
            or not isinstance(catalogue.get("venues"), list)):
        raise ValueError("invalid bounded research input")
    venues = catalogue["venues"]
    if any(not isinstance(v, dict) or not isinstance(v.get("id"), str)
           for v in venues) or len({v["id"] for v in venues}) != len(venues):
        raise ValueError("invalid venue identities")
    queue = []
    for venue in venues:
        if not evidence.eligible(venue):
            continue
        row = lookup(venue.get("name"), venue.get("city"),
                     venue.get("postalCode"), today)
        if row is None:
            continue
        source = source_for(venue)
        if source is not None:
            queue.append((venue, source))
    queue.sort(key=lambda pair: pair[0]["id"])
    start = (slot * limit) % len(queue) if queue else 0
    selected = (queue[start:] + queue[:start])[:limit]
    counts = Counter()
    dossiers = []
    for venue, source in selected:
        observed = []

        def observe(site, tags, position, center, website, match):
            # Recheck the *fresh official* identity, not just catalogue input.
            row = lookup(site.get("name"), site.get("city"),
                         site.get("postalCode"), today)
            if row is not None:
                observed.append(conflict.corroborate(
                    site, tags, position, center, website, [row]))

        try:
            verify(source, venue, street_conflict_observer=observe)
            counts["normal_verification_succeeded"] += 1
        except evidence.StandaloneGeoHeld as exc:
            if (exc.stage == "registered_geo" and exc.detail == "osm_street_conflict"
                    and len(observed) == 1 and observed[0] is not None):
                counts["corroborated_street_conflict"] += 1
                dossiers.append(dict(venueId=venue["id"], **observed[0]))
            else:
                counts["held_" + exc.detail] += 1
        except evidence.StandaloneAddressHeld:
            counts["held_official_address"] += 1
        except (ValueError, TypeError, KeyError, OSError, TimeoutError):
            counts["held_other"] += 1
    return {"schema": "grossesondes.concert.acceslibre-held-street-replay.v1",
            "day": today.isoformat(), "eligible_with_cache_and_registered_source": len(queue),
            "examined": len(selected), "counts": dict(counts),
            "dossiers": dossiers, "publicationAllowed": False,
            "publisherAuthorityGranted": False, "approvalsProposed": 0}
