"""Append-only contract for generic corrections of existing venue pins.

A signed row never replaces a venue identity or its original approval.
The Publisher must verify the original against its existing protections,
then replay the evidence on first application. Historical signed results
can be replayed offline after the event page disappears.
"""
from __future__ import annotations

import copy
import datetime as dt
import math
import re

from automation.concerts import existing_venue_geo_evidence as evidence

KEY = "existingVenueGeoCorrections"
PATCH = frozenset({"address", "postalCode", "latitude", "longitude",
                   "geoSource", "geoPrecision"})
PROOF = "existing-venue-official-address-ban-osm-v1"
STANDALONE_PROOF = "existing-venue-standalone-official-address-ban-osm-v1"
ACCESLIBRE_PROOF = "existing-venue-standalone-official-address-ban-osm-acceslibre-v1"
MAX_ACCESLIBRE_PENDING = 1
FIELDS = frozenset({"venueId", "eventId", "eventDate", "officialUrl",
                    "officialVenueSourceUrl", "originalVenue", "venuePatch",
                    "reviewDecision", "reviewedBy", "reviewedAt", "proofType"})
MAX_PENDING = 4


def require(ok, message):
    if not ok:
        raise ValueError("Existing venue geo correction: " + message)


def valid_acceslibre_evidence(value):
    return (isinstance(value, dict) and set(value) == {"id", "osmStreet"}
            and all(isinstance(value[k], str) and value[k].strip()
                    and len(value[k]) <= maximum
                    and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value[k])
                    for k, maximum in (("id", 100), ("osmStreet", 160))))


def signed_proposal(proposal, today):
    """Convert a research result into a candidate for Publisher preflight.

    The caller must not persist it until an independent Publisher replay
    accepts the exact delta. This function itself grants no authority.
    """
    require(isinstance(proposal, dict)
            and proposal.get("schema") == evidence.SCHEMA
            and proposal.get("publicationAllowed") is False
            and proposal.get("publisherAuthorityGranted") is False,
            "invalid research proposal")
    standalone = proposal.get("eventId") is None and proposal.get("eventDate") is None
    supplemental = {}
    if "acceslibreEvidence" in proposal:
        require(standalone and valid_acceslibre_evidence(proposal["acceslibreEvidence"]),
                "invalid standalone Acceslibre evidence")
        supplemental["acceslibreEvidence"] = copy.deepcopy(proposal["acceslibreEvidence"])
    return {**supplemental, **{k: copy.deepcopy(proposal[k]) for k in (
        "venueId", "eventId", "eventDate", "officialUrl",
        "officialVenueSourceUrl", "originalVenue", "venuePatch")},
        "reviewDecision": "approved", "reviewedBy": "independent-official-verifier",
        "reviewedAt": today.isoformat(), "proofType": (
            ACCESLIBRE_PROOF if supplemental else STANDALONE_PROOF if standalone else PROOF)}


def plan(row, catalogue, today):
    require(isinstance(row, dict), "invalid correction signature")
    acceslibre = row.get("proofType") == ACCESLIBRE_PROOF
    require(set(row) == (FIELDS | {"acceslibreEvidence"} if acceslibre else FIELDS)
            and row["reviewDecision"] == "approved"
            and row["reviewedBy"] == "independent-official-verifier"
            and row["proofType"] in {PROOF, STANDALONE_PROOF, ACCESLIBRE_PROOF}
            and (not acceslibre or valid_acceslibre_evidence(row["acceslibreEvidence"])),
            "invalid correction signature")
    standalone = row["proofType"] in {STANDALONE_PROOF, ACCESLIBRE_PROOF}
    try:
        checked = dt.date.fromisoformat(row["reviewedAt"])
        event_day = None if standalone else dt.date.fromisoformat(row["eventDate"])
    except (ValueError, TypeError) as exc:
        raise ValueError("Existing venue geo correction: invalid date") from exc
    require(checked.isoformat() == row["reviewedAt"] and checked <= today
            and ((standalone and row["eventId"] is None and row["eventDate"] is None)
                 or (not standalone and event_day.isoformat() == row["eventDate"]
                     and checked <= event_day)),
            "invalid correction chronology")
    original, patch = row["originalVenue"], row["venuePatch"]
    require(isinstance(original, dict) and isinstance(patch, dict)
            and set(patch) == PATCH and PATCH <= set(original)
            and isinstance(row["venueId"], str) and row["venueId"]
            and original.get("id") == row["venueId"]
            and evidence.eligible(original), "only an exact coarse original may be patched")
    require(isinstance(patch["address"], str)
            and 6 <= len(patch["address"]) <= 160
            and isinstance(patch["postalCode"], str)
            and re.fullmatch(r"\d{5}", patch["postalCode"])
            and isinstance(patch["geoSource"], str)
            and re.fullmatch(r"https://www\.openstreetmap\.org/(node|way)/[1-9]\d*", patch["geoSource"])
            and patch["geoPrecision"] in {"named-site-point", "named-site-area"}
            and patch["geoPrecision"] == ("named-site-point" if "/node/" in patch["geoSource"]
                                         else "named-site-area")
            and all(type(patch[k]) in (int, float) and math.isfinite(patch[k])
                    for k in ("latitude", "longitude"))
            and -56 <= patch["latitude"] <= 52 and -180 <= patch["longitude"] <= 180,
            "invalid named geographic patch")
    target = dict(original, **patch)
    if acceslibre:
        house, street = evidence.geo._street_parts(patch["address"])
        require(bool(house and re.fullmatch(r"[0-9]{1,4}", house)
                     and street and evidence.geo.clean(row["acceslibreEvidence"]["osmStreet"])
                     and evidence.geo.clean(row["acceslibreEvidence"]["osmStreet"]) != street),
                "Acceslibre requires a numbered street discrepancy")
    require(evidence.address_source.eligible_address(target),
            "invalid corrected postal identity")
    a = evidence.intake.valid_https(row["officialUrl"])
    b = evidence.intake.valid_https(row["officialVenueSourceUrl"])
    require(bool(a and b) and a.removeprefix("www.") == b.removeprefix("www."),
            "invalid official source attribution")
    event = None
    if standalone:
        require(row["officialUrl"] == row["officialVenueSourceUrl"],
                "standalone source identity differs")
    else:
        events = [e for e in catalogue["events"] if e.get("id") == row["eventId"]]
        require(len(events) == 1, "published event anchor missing or duplicate")
        event = events[0]
        require(event.get("venueId") == row["venueId"]
                and event.get("date") == row["eventDate"]
                and event.get("officialUrl") == row["officialUrl"]
                and event.get("sourceType") == "salle", "published event anchor differs")
    venues = [v for v in catalogue["venues"] if v.get("id") == row["venueId"]]
    require(len(venues) == 1 and venues[0] in (original, target),
            "published venue is neither signed original nor exact correction")
    return {"original": original, "target": target, "event": event,
            "already": venues[0] == target, "checked": checked,
            "eventDay": event_day, "standalone": standalone, "acceslibre": acceslibre}


def prepare(catalogue, approvals, today, *, verify_one=None, verify_standalone=None,
            verify_acceslibre=None, defer_unavailable=False):
    """Return normalized original view and validated correction plans.

    The original view MUST pass the unchanged Publisher historical checks.
    A pending correction is re-fetched, not trusted from the signed proposal.
    """
    rows = approvals.get(KEY, [])
    require(isinstance(rows, list), "invalid correction ledger")
    latest = {}
    plans = {}
    for row in rows:
        candidate = plan(row, catalogue, today)
        vid = row["venueId"]
        prior = plans.get(vid)
        if prior is not None:
            # A renewal is an append-only re-attestation of exactly the same
            # geographic state, not a new permission to move an existing pin.
            require(candidate["checked"] > prior["checked"]
                    and candidate["original"] == prior["original"]
                    and candidate["target"] == prior["target"]
                    and (not (candidate["acceslibre"] or prior["acceslibre"])
                         or (candidate["acceslibre"] and prior["acceslibre"]
                             and row["acceslibreEvidence"] == latest[vid]["acceslibreEvidence"])),
                    "duplicate, non-monotonic or geographically different renewal")
        plans[vid] = candidate
        latest[vid] = row
    rows = list(latest.values())
    verify_one = evidence.verify if verify_one is None else verify_one
    verify_standalone = evidence.verify_venue_source if verify_standalone is None else verify_standalone
    pending = [row for row in rows if not plans[row["venueId"]]["already"]]
    # Expired anchors do not consume network budget; structural corruption
    # still fails closed. Rotate live candidates to avoid starvation.
    live = [row for row in pending
            if (plans[row["venueId"]]["standalone"] or
                (plans[row["venueId"]]["event"].get("status") == "confirmed"
                 and plans[row["venueId"]]["eventDay"] >= today))
            and (today - plans[row["venueId"]]["checked"]).days <= 7]
    if not defer_unavailable:
        require(len(pending) <= MAX_PENDING, "pending corrections exceed review budget")
    offset = (today.toordinal() * MAX_PENDING) % len(live) if live else 0
    rotated = live[offset:] + live[:offset]
    # The separate one-export budget must not starve one venue when the
    # ordinary four-slot rotation happens to divide the queue length.
    special = [row for row in live if row["proofType"] == ACCESLIBRE_PROOF]
    shift = today.toordinal() % len(special) if special else 0
    selected = {row["venueId"] for row in
                (special[shift:] + special[:shift])[:MAX_ACCESLIBRE_PENDING]}
    for row in rotated:
        if len(selected) >= MAX_PENDING:
            break
        if row["proofType"] != ACCESLIBRE_PROOF:
            selected.add(row["venueId"])
    for row in pending:
        p = plans[row["venueId"]]
        try:
            require(row["venueId"] in selected,
                    "first application needs fresh confirmed event proof or next review slot")
            if p["acceslibre"]:
                if verify_acceslibre is None:
                    from scripts.concert_acceslibre_fresh_geo import verify as verify_acceslibre
                fresh = verify_acceslibre(row["officialUrl"], p["original"], today)
            else:
                fresh = (verify_standalone(row["officialUrl"], p["original"])
                         if p["standalone"] else verify_one(p["event"], p["original"]))
            require(signed_proposal(fresh, p["checked"]) == row,
                    "fresh independent evidence disagrees with signed correction")
        except (ValueError, TypeError, KeyError, OSError, TimeoutError):
            if not defer_unavailable:
                raise
            p["deferred"] = True
    return restore_originals(catalogue, plans), plans


def restore_originals(catalogue, plans):
    """Normalize only exact signed states; no arbitrary fields are hidden."""
    if not plans:
        return catalogue
    result = copy.deepcopy(catalogue)
    seen = set()
    for i, venue in enumerate(result["venues"]):
        p = plans.get(venue["id"])
        if p is None:
            continue
        require(venue in (p["original"], p["target"]),
                "venue altered outside signed geographic patch")
        result["venues"][i] = copy.deepcopy(p["original"])
        seen.add(venue["id"])
    require(seen == set(plans), "signed venue missing")
    return result


def apply(catalogue, plans):
    """Apply validated plans AFTER original venue history validation."""
    if not plans:
        return 0
    seen = set()
    for i, venue in enumerate(catalogue["venues"]):
        p = plans.get(venue["id"])
        if p is None:
            continue
        require(venue == p["original"],
                "original conflicts with another signed venue change")
        if not p.get("deferred"):
            catalogue["venues"][i] = copy.deepcopy(p["target"])
        seen.add(venue["id"])
    require(seen == set(plans), "signed venue missing after original validation")
    return sum(not p["already"] and not p.get("deferred") for p in plans.values())
