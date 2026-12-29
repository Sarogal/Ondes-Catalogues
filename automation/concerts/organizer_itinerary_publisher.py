"""Independent replay of reviewed organizer/artist touring evidence at a known site.

A private report is only a target. Fresh exact organizer and artist listings
are bound to committed manifests; geographical evidence is independently
obtained from the existing BAN/named OSM verifier. No new site, inferred
coordinates, ticket fetch, artist admission, or public write is authorized.
"""
from __future__ import annotations

import datetime as dt
import math
import re

import artist_itinerary_witness as artist_tour
import generic_music_event as music
import independent_named_site_geo as geo
import organizer_visible_itinerary as itinerary
import source_evidence_probe as probe
import venue_address_osm_source as address
from triage import words

MAX_PIN_DISTANCE = 125  # same threshold as existing physical-site admission


def require(ok, reason):
    if not ok:
        raise ValueError("Organizer itinerary: " + reason)


def target_from_check(check):
    """Use a corroborated private observation only to select fresh evidence."""
    require(isinstance(check, dict)
            and check.get("freshOrganizerArtistItineraryMatch") is True
            and check.get("publicationAllowed") is False
            and check.get("publisherAuthorityGranted") is False,
            "not a private corroborated lead")
    org, artist = check.get("organizerObservation"), check.get("artistObservation")
    require(isinstance(org, dict) and isinstance(artist, dict)
            and check.get("candidateId") == org.get("candidateId")
            and check.get("date") == org.get("date") == artist.get("date")
            and artist.get("sameTicketCampaignLinked") is True
            and artist.get("country") == "France",
            "inconsistent private observations")
    return {"candidateId": org.get("candidateId"), "date": org.get("date"),
            "venue": org.get("venue"), "department": org.get("department"),
            "city": artist.get("city"), "sourcePage": org.get("organizerPage"),
            "eventUrl": org.get("organizerPage"), "sourceLabel": itinerary.LABEL,
            "ticketUrl": org.get("ticketUrl"),
            "artistNamesToVerify": org.get("artistNames"),
            "venueCityHintOnly": True, "artistPage": artist.get("artistPage")}


def _postal_department(postcode):
    if not isinstance(postcode, str) or not re.fullmatch(r"\d{5}", postcode):
        return None
    if postcode.startswith(("97", "98")):
        return postcode[:3]
    if postcode.startswith("20"):
        # Corsican postcodes alone cannot disambiguate administrative 2A/2B.
        return "20"
    return postcode[:2]


def _same_venue(site, target):
    return (isinstance(site, dict)
            and bool(words(site.get("name"))) and bool(words(site.get("city")))
            and itinerary._venue_key(site["name"]) == itinerary._venue_key(target["venue"])
            and words(site["city"]) == words(target["city"])
            and site.get("department") == target["department"])


def _street_site(site):
    # A precise numbered street may be followed by a district descriptor in
    # the existing catalogue (e.g. "25 rue X, ZI de Y"). Do not treat the
    # industrial-zone label as part of the street, or drop any arbitrary
    # address component. The exact house/street/postcode/city and named OSM
    # feature remain mandatory; the public address is never modified.
    raw = site["address"]
    parts = raw.split(",")
    if (len(parts) == 2 and re.match(r"^\s*\d{1,4}\s+", parts[0])
            and re.fullmatch(r"(?:zi|za|zac|zone industrielle|zone d activites?) .+",
                             words(parts[1]))):
        return dict(site, address=parts[0].strip())
    return site


def replay(target, venues, today, *, fetch=probe.safe_fetch):
    """Return only verified facts; fetch afresh on each invocation.

    `venues` is the current trusted published catalogue, not a discovery
    address or a private registry hint. Refuse ambiguous existing sites,
    missing exact address, geography conflicts and all stale source claims.
    """
    require(type(today) is dt.date and isinstance(target, dict)
            and isinstance(venues, (list, tuple)), "invalid replay inputs")
    require(all(isinstance(target.get(k), str) and target[k].strip()
                for k in ("candidateId", "date", "venue", "department", "city",
                          "sourcePage", "artistPage", "ticketUrl")), "invalid target")
    require(dt.date.fromisoformat(target["date"]) >= today, "expired concert")
    source = probe.reviewed_itinerary_source(target)
    artists = [s for s in artist_tour.witness_sources(target)
               if s["url"] == target["artistPage"]]
    require(source is not None and len(artists) == 1, "unreviewed source pair")
    matches = [s for s in venues if _same_venue(s, target)]
    require(len(matches) == 1, "unknown or ambiguous published venue")
    site = matches[0]
    postcode_dept = _postal_department(site.get("postalCode"))
    require(address.eligible_address(site)
            and (postcode_dept == target["department"]
                 or (postcode_dept == "20" and target["department"] in ("2A", "2B")))
            and isinstance(site.get("id"), str) and site["id"],
            "published venue lacks a precise matching French address")
    pin = (site.get("latitude"), site.get("longitude"))
    require(all(type(v) in (int, float) and math.isfinite(v) for v in pin)
            and -90 <= pin[0] <= 90 and -180 <= pin[1] <= 180,
            "invalid published map pin")
    cache = {}
    org = probe.replay_organizer_itinerary(fetch(source["url"], cache), target, source, today)
    require(org is not None, "fresh organizer date or complete bill no longer matches")
    artist = artist_tour.verify(fetch(artists[0]["url"], cache), artists[0], org,
                                site["city"], today)
    require(artist is not None, "fresh independent artist date no longer matches")
    require(music.independently_relevant_genre(org["genreLabels"]),
            "no explicit qualifying genre in this organizer bill")

    def bounded(url, limit):
        body = fetch(url, cache)
        require(isinstance(body, str) and 0 < len(body.encode("utf-8")) <= min(limit, probe.MAX_BYTES),
                "independent French address or named OSM response unavailable")
        return body, url

    feature, lat, lon, precision = geo.verify(_street_site(site), bounded)
    require(precision in {"named-site-point", "named-site-area"}
            and isinstance(feature, str) and bool(feature)
            and type(lat) in (int, float) and type(lon) in (int, float)
            and math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180
            and geo._distance_meters(lat, lon, *pin) <= MAX_PIN_DISTANCE,
            "published pin differs from fresh named physical site")
    return {"candidateId": org["candidateId"], "date": org["date"],
            "venueId": site["id"], "organizerVenue": org["venue"],
            "department": org["department"], "city": site["city"],
            "organizer": source["name"], "organizerPage": source["url"],
            "artistPage": artists[0]["url"], "ticketUrl": org["ticketUrl"],
            "officialArtistNames": org["artistNames"],
            "officialGenreLabels": org["genreLabels"], "namedOsmUrl": feature,
            "independentLocationVerified": True, "ticketPageFetched": False,
            "publicationAllowed": False}


PROFILE = "dynamic-existing-venue-organizer-artist-itinerary-v1"
CHECKED = ["artists", "date", "venue", "genre", "independentArtistTour", "independentLocation", "ticketLink"]


def _approval(facts, artists, reviewed_at):
    # Existing shared concrete identity safeguards, not guessed aliases or
    # an independent encyclopedic admission. Every name must be in the bill.
    import event_site_pair_recheck as pairs
    names = facts["officialArtistNames"]
    # Reject known collisions even if one of several claims is canonical.
    for name in names:
        require(not any(words(name) == words(alias)
                        for a in artists for alias in a.get("aliases", [])
                        if isinstance(alias, str) and words(a.get("name")) != words(name)),
                "artist name conflicts with another known identity alias")
    ids, fresh = pairs._artists(names, {"artists": list(artists)})
    ident = ("go-c-" + facts["date"].replace("-", "") + "-" +
             words(facts["city"]).replace(" ", "-")[:72].strip("-") + "-" +
             words(names[0]).replace(" ", "-")[:72].strip("-"))
    require(len(ident) <= 155, "invalid stable event identifier")
    proof = {"url": facts["organizerPage"], "proofType": PROFILE,
             "checkedAt": reviewed_at, "checkedFields": list(CHECKED),
             **{k: facts[k] for k in ("candidateId", "organizerVenue", "department", "city",
                   "artistPage", "ticketUrl", "officialArtistNames", "officialGenreLabels", "namedOsmUrl")}}
    event = {"id": ident, "title": " + ".join(names), "date": facts["date"],
             "time": None, "artistIds": ids, "venueId": facts["venueId"],
             "genres": facts["officialGenreLabels"], "status": "confirmed",
             "officialUrl": facts["organizerPage"], "ticketUrl": facts["ticketUrl"],
             "organizer": facts["organizer"], "sourceType": "organisateur"}
    return {"reviewDecision": "approved", "reviewedBy": "independent-official-verifier",
            "reviewedAt": reviewed_at, "officialEvidence": [proof], "event": event,
            "newArtists": fresh}


def propose(check, catalogue, today, *, fetch=probe.safe_fetch):
    """Produce an unsigned approval preview, never write the private ledger."""
    facts = replay(target_from_check(check), catalogue["venues"], today, fetch=fetch)
    approval = _approval(facts, catalogue["artists"], today.isoformat())
    event = approval["event"]
    require(not any(e.get("id") == event["id"] or
                    (e.get("date") == event["date"] and
                     (e.get("ticketUrl") == event["ticketUrl"] or
                      (e.get("venueId") == event["venueId"] and
                       bool(set(e.get("artistIds") or []) & set(event["artistIds"])))))
                    for e in catalogue["events"] if isinstance(e, dict)),
            "already published or conflicting concert")
    return approval


def validate(approval, venues, artists, today, *, fetch=None):
    """Publisher gate: reconstruct the complete expected approval from scratch.

    This is an explicit distinct contract, not OSM website attribution to
    an organizer. The signed private report cannot grant source authority.
    The production Publisher independently repeats BOTH live pages and BAN/OSM.
    """
    if fetch is None:
        fetch = probe.safe_fetch
    require(isinstance(approval, dict) and isinstance(venues, dict) and isinstance(artists, dict),
            "invalid approval replay context")
    event, evidence = approval.get("event"), approval.get("officialEvidence")
    require(isinstance(event, dict) and isinstance(evidence, list) and len(evidence) == 1
            and isinstance(evidence[0], dict) and evidence[0].get("proofType") == PROFILE,
            "wrong proof profile")
    proof = evidence[0]
    checked = dt.date.fromisoformat(approval.get("reviewedAt", ""))
    require(dt.timedelta(0) <= today - checked <= dt.timedelta(days=7), "stale source review")
    target = {"candidateId": proof.get("candidateId"), "date": event.get("date"),
              "venue": proof.get("organizerVenue"), "department": proof.get("department"),
              "city": proof.get("city"), "sourcePage": proof.get("url"),
              "eventUrl": event.get("officialUrl"), "sourceLabel": itinerary.LABEL,
              "ticketUrl": proof.get("ticketUrl"), "artistNamesToVerify": proof.get("officialArtistNames"),
              "venueCityHintOnly": True, "artistPage": proof.get("artistPage")}
    facts = replay(target, list(venues.values()), today, fetch=fetch)
    from scripts.concerts_cloud_sync import generic_publisher_genre_attested
    require(generic_publisher_genre_attested(facts["officialGenreLabels"]),
            "Publisher genre scope not independently attested")
    expected = _approval(facts, list(artists.values()), checked.isoformat())
    require(approval == expected, "signed event, bill, identity, proof or location differs from fresh data")
    return True
