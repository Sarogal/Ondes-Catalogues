"""Reuse a checked-in Concerts venue point only after current festival address proof.

The repository catalogue is the source of the point, not of the event location.
This contract deliberately does not claim an entrance or a stage position.
"""
from datetime import date
import json
from math import isfinite
from pathlib import Path
import re
from urllib.parse import urlsplit

from grossesondes_admin_marker import valid_commune_marker_identity
from grossesondes_official_html_edition import fold
from grossesondes_reviewed_venue_city import reviewed_venue_route

REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "grossesondes" / "concerts.json"
PROOF_MODE = "current-edition-shared-concert-venue.v1"
FIELDS = frozenset({"venue", "lat", "lon", "geoPrecision", "geoSource",
                    "geoVerification", "futureVenueConfirmed"})
MAX_BYTES = 2_000_000


def load_venues():
    try:
        if REFERENCE.stat().st_size > MAX_BYTES:
            return []
        rows = json.loads(REFERENCE.read_text(encoding="utf-8"))["venues"]
        return rows if isinstance(rows, list) and len(rows) <= 2000 else []
    except (OSError, ValueError, UnicodeError, KeyError, TypeError):
        return []


def resolve_venue(name, city, street, postal, rows):
    """Require one exact named street address; never choose a nearby venue."""
    if not all(isinstance(x, str) and x.strip() for x in (name, city, street, postal)):
        return None
    if not re.fullmatch(r"\d{5}", postal) or not re.match(r"\d+[a-z]?\s", street, re.I):
        return None
    matches = [r for r in rows if isinstance(r, dict)
               and all(fold(r.get(k, "")) == fold(v) for k,v in (
                   ("name", name), ("city", city), ("address", street),
                   ("postalCode", postal)))]
    if len(matches) != 1:
        return None
    v = matches[0]
    lat, lon = v.get("latitude"), v.get("longitude")
    source, precision = v.get("geoSource"), v.get("geoPrecision")
    if (v.get("department") != postal[:2]
            or not isinstance(v.get("id"), str) or not v["id"]
            or not all(type(x) in (int,float) and isfinite(x) for x in (lat,lon))
            or not 41 <= lat <= 52 or not -6 <= lon <= 10
            or not isinstance(source,str) or not isinstance(precision,str)):
        return None
    # Admit explicitly named OSM objects, not a town-centre, inferred pin
    # or unreviewed address. Mapcarta is a documented OSM mirror here.
    parsed = urlsplit(source)
    if (parsed.scheme != "https" or parsed.query or parsed.fragment
            or parsed.username or parsed.password or parsed.port is not None):
        return None
    if parsed.hostname in ("mapcarta.com", "www.mapcarta.com"):
        if (not re.fullmatch(r"/(?:fr/)?W\d+", parsed.path)
                or "centre indicatif du batiment" not in fold(precision)
                or "openstreetmap" not in fold(precision)):
            return None
        meaning = "centre_indicatif_du_batiment"
    elif parsed.hostname == "www.openstreetmap.org":
        if (not re.fullmatch(r"/node/\d+", parsed.path)
                or precision != "named-site-point"):
            return None
        meaning = "point_indicatif_du_lieu"
    else:
        return None
    return {"venue":v["name"], "lat":lat, "lon":lon, "geoPrecision":"lieu",
            "geoSource":source, "futureVenueConfirmed":True,
            "venueId":v["id"], "markerMeaning":meaning}


def shared_venue_fields(old, claim, today, rows=None):
    """Pure field plan; caller must independently obtain the live claim."""
    route = reviewed_venue_route(old)
    if (not route or not isinstance(claim,dict) or not route.get("locationUrl")
            or old.get("venue") is not None or old.get("geoPrecision") != "commune"
            or old.get("showOnMap") is not True
            or old.get("futureVenueConfirmed") is True
            or not valid_commune_marker_identity(old)
            or old["geoVerification"].get("proofMode") != "current-edition-commune-direct-official.v1"
            or old.get("cancelled") is True or old.get("status") in ("Annulé","Reporté")
            or claim.get("slug") != old.get("slug")
            or claim.get("source") != old.get("officialSite")
            or claim.get("venue_source") != route["locationUrl"]
            or claim.get("venue_name") != route["venueLabel"]
            or fold(claim.get("city","")) != fold(old.get("city",""))
            or old.get("city") != old.get("geoCity")):
        return None
    try:
        if date.fromisoformat(today) > date.fromisoformat(old["startDate"]):
            return None
        postal, street = claim.get("access_postcode"), claim.get("street_address")
        if (not isinstance(postal,str) or not isinstance(old.get("geoInsee"),str)
                or not old["geoInsee"].startswith(postal[:2])
                or old.get("department") not in (None,"",postal[:2])):
            return None
        pin = resolve_venue(claim["venue_name"], claim["city"], street, postal,
                            load_venues() if rows is None else rows)
        if not pin:
            return None
        venue_id, meaning = pin.pop("venueId"), pin.pop("markerMeaning")
        pin["geoVerification"] = {
            "proofMode":PROOF_MODE, "firstObserved":today, "verifiedAt":today,
            "officialSite":old["officialSite"], "locationSource":route["locationUrl"],
            "venueId":venue_id, "streetAddress":street, "postalCode":postal,
            "markerMeaning":meaning,
        }
        return pin
    except (ValueError, KeyError, TypeError):
        return None


def valid_shared_venue_delta(old, new):
    """Replay the deterministic field plan; live proof is still required upstream."""
    proof = new.get("geoVerification")
    if not isinstance(proof,dict) or proof.get("proofMode") != PROOF_MODE:
        return False
    claim = {"slug":old.get("slug"),"source":old.get("officialSite"),
             "city":old.get("city"),"venue_name":new.get("venue"),
             "venue_source":proof.get("locationSource"),
             "street_address":proof.get("streetAddress"),
             "access_postcode":proof.get("postalCode")}
    expected = shared_venue_fields(old,claim,proof.get("verifiedAt"))
    return (expected is not None and all(new.get(k)==v for k,v in expected.items())
            and all(old.get(k)==new.get(k) for k in (
                "city","geoCity","geoInsee","showOnMap"))
            and isinstance(new.get("auditSources"),list)
            and proof.get("locationSource") in new["auditSources"])
