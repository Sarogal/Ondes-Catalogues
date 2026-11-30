"""Fresh, private artist website navigation evidence from registered venues.

A first-party event may explicitly link its named performers to their sites.
These links are stronger navigation context than an unverified directory
hint, but do not alone authenticate a domain, qualify a genre or approve an
event. No trust transfer, generic-name matching or registry mutation.
"""
from __future__ import annotations

import datetime as dt
import unicodedata
from collections import Counter
from urllib.parse import urlsplit

import discover
import official_rss_jsonld_bridge as bridge
import official_venue_single_source as registered
import open_world_frontier as frontier
import open_world_site_research as sites
import source_evidence_probe as probe
import source_admission_intake as intake

SCHEMA = "grossesondes.concert.artist-venue-link-research.v1"
MAX_EVENTS = 4


def exact(value):
    return (" ".join(unicodedata.normalize("NFC", value).casefold().split())
            if isinstance(value, str) else "")


def links(candidate, venue, html):
    """Match one exact structured MusicEvent and its individual performer URLs."""
    url = candidate.get("sourceUrl")
    if sites.safe_page(url) != url or not url or not isinstance(html, str):
        return []
    events = [node for node in discover.read_ld(html) if isinstance(node, dict)
              and bridge._event_types(node.get("@type")) & {"MusicEvent", "Event"}]
    if len(events) != 1 or "MusicEvent" not in bridge._event_types(events[0].get("@type")):
        return []
    event = events[0]
    canonical = event.get("url")
    if canonical is not None and canonical != url:
        return []
    status = event.get("eventStatus")
    if isinstance(status, dict):
        status = status.get("@id") or status.get("name")
    if status is not None and (not isinstance(status, str)
            or status.rsplit("/", 1)[-1] != "EventScheduled"):
        return []
    start = event.get("startDate")
    try:
        # Require a full ISO date; do not infer missing years or dates.
        if (not isinstance(start, str) or len(start) < 10
                or dt.date.fromisoformat(start[:10]).isoformat() != start[:10]
                or start[:10] != candidate.get("date")):
            return []
        if len(start) > 10:
            if start[10] != "T":
                return []
            dt.datetime.fromisoformat(start)
    except ValueError:
        return []
    location = event.get("location")
    if isinstance(location, list) and len(location) == 1:
        location = location[0]
    if not isinstance(location, dict) or exact(location.get("name")) != exact(venue.get("name")):
        return []
    address = location.get("address")
    if not isinstance(address, dict) or exact(address.get("addressLocality")) != exact(venue.get("city")):
        return []
    country = address.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name") or country.get("@id")
    if country is not None and exact(country) not in {"fr", "france"}:
        return []
    bill = bridge.official_named_bill(event.get("performer"))
    wanted = [exact(n) for n in frontier.observed_artists(candidate)]
    if not bill or not wanted or len(set(wanted)) != len(wanted):
        return []
    actual = [exact(n) for n in bill[0]]
    if len(set(actual)) != len(actual) or set(actual) != set(wanted):
        return []
    performers = event["performer"]
    performers = performers if isinstance(performers, list) else [performers]
    out = []
    for performer in performers:
        name = performer["name"]
        if exact(name) not in wanted:
            continue
        target = performer.get("url")
        if not isinstance(target, str) or sites.safe_page(target) != target:
            continue
        if (urlsplit(target).hostname.removeprefix("www.") ==
                urlsplit(url).hostname.removeprefix("www.")):
            continue
        out.append({"artistName": name, "artistUrl": target,
                    "eventUrl": url, "eventDate": candidate["date"],
                    "venueId": venue["id"],
                    "evidenceKind": "fresh-registered-venue-structured-performer-link",
                    "officialDomainVerified": False, "publicationAllowed": False})
    return out


def build(registry, catalogue, today, *, slot=0, limit=MAX_EVENTS,
          fetch=probe.safe_fetch, origin=registered.official_origin):
    if (type(today) is not dt.date or type(slot) is not int or slot < 0
            or type(limit) is not int or not 1 <= limit <= MAX_EVENTS
            or registry.get("schema") != intake.REGISTRY_SCHEMA
            or not isinstance(registry.get("items"), dict)
            or catalogue.get("schemaVersion") != 1
            or not isinstance(catalogue.get("venues"), list)):
        raise ValueError("invalid bounded artist-link research")
    venues = {}
    for venue in catalogue["venues"]:
        if isinstance(venue, dict):
            key = (exact(venue.get("name")), exact(venue.get("city")))
            venues.setdefault(key, []).append(venue)
    queue = {}
    conflicts = set()
    for row in registry["items"].values():
        if not isinstance(row, dict) or row.get("status", "pending_review") != "pending_review":
            continue
        lead = row.get("candidate")
        if (not isinstance(lead, dict) or lead.get("reviewBucket") != "genre_unknown"
                or lead.get("publicationAllowed") is not False
                or lead.get("cancellationNotice") is True
                or lead.get("possibleExistingConcert") is True):
            continue
        try:
            if dt.date.fromisoformat(lead.get("date")) < today:
                continue
        except (ValueError, TypeError):
            continue
        matches = venues.get((exact(lead.get("venue")), exact(lead.get("city"))), [])
        url = lead.get("sourceUrl")
        if (len(matches) != 1 or not url or sites.safe_page(url) != url
                or not origin(matches[0], url)):
            continue
        if url in conflicts:
            continue
        identity = (lead["date"], matches[0]["id"],
                    tuple(sorted(exact(n) for n in frontier.observed_artists(lead))))
        if not identity[2]:
            continue
        previous = queue.get(url)
        if previous is not None and previous[0] != identity:
            conflicts.add(url)
            del queue[url]
            continue
        queue[url] = (identity, lead, matches[0])
    ordered = sorted(queue)
    start = (today.toordinal() * limit + slot * limit) % len(ordered) if ordered else 0
    selected = (ordered[start:] + ordered[:start])[:limit]
    facts, counts, cache = [], Counter(), {}
    for url in selected:
        _, lead, venue = queue[url]
        try:
            found = links(lead, venue, fetch(url, cache))
        except (ValueError, TypeError, KeyError, OSError, TimeoutError, RecursionError):
            counts["fetch_or_parse_held"] += 1
            continue
        counts["matched_performer_links" if found else "no_exact_performer_link"] += 1
        facts.extend(found)
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "eligibleEventPages": len(queue), "ambiguousEventUrls": len(conflicts),
            "eventPagesChecked": len(selected), "linkObservations": len(facts),
            "counts": dict(counts), "facts": facts, "officialDomainsAuthenticated": 0,
            "publicationAllowed": False, "approvalsProposed": 0}
