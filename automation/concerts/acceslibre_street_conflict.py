"""Private Acceslibre corroboration of a numbered venue street discrepancy.

Input: independently fetched official address, exact BAN house-number point,
one named OSM feature, and rows from the national Acceslibre export. This is
a research candidate, NOT a street alias, event approval, or Publisher proof.
No network or catalogue mutation. Callers must establish input provenance.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import independent_named_site_geo as geo

MAX_CORROBORATION_METERS = 35


def _point(value):
    return (isinstance(value, (tuple, list)) and len(value) == 2
            and geo._geo((value[1], value[0]))
            and tuple(value) != (0, 0))


def _near(left, right):
    return (_point(left) and _point(right)
            and geo._distance_meters(*left, *right) <= MAX_CORROBORATION_METERS)


def _passive_directory_host(value):
    """Compare legacy HTTP metadata only; never fetch or upgrade this URL."""
    if not isinstance(value, str) or value != value.strip() or any(
            ord(ch) < 33 or ch == "\\" for ch in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme == "https":
            return geo._website_host(value)
        if (parts.scheme != "http" or not parts.hostname
                or parts.username is not None or parts.password is not None
                or parts.port not in (None, 80) or parts.query or parts.fragment):
            return None
        return parts.hostname.casefold().removeprefix("www.")
    except ValueError:
        return None


def corroborate(site, osm_tags, osm_position, ban_center, website, rows):
    """Return one private diagnostic, preserving conflicting streets verbatim.

    Never match a venue merely by name, address text similarity or proximity.
    All three locations must agree within a bounded distance, and the OSM
    and Acceslibre URLs must match the supplied official HTTPS host. Legacy
    HTTP directory metadata is compared passively; no HTTP fetch is allowed. Even
    then, an actual street renaming is not established by this function.
    """
    if not isinstance(site, dict) or not isinstance(osm_tags, dict):
        return None
    if not all(isinstance(site.get(k), str) and site[k].strip()
               for k in ("name", "city", "address", "postalCode")):
        return None
    postcode = site["postalCode"]
    house, street = geo._street_parts(site["address"])
    old_street = osm_tags.get("addr:street")
    host = geo._website_host(website)
    links = [osm_tags[k] for k in ("website", "contact:website") if osm_tags.get(k)]
    if (not host or not links or any(geo._website_host(u) != host for u in links)
            or not re.fullmatch(r"[0-9]{5}", postcode)
            or not house or not re.fullmatch(r"[0-9]{1,4}", house)
            or not street or not isinstance(old_street, str)
            or not geo.clean(old_street) or geo.clean(old_street) == street
            or geo.clean(osm_tags.get("name")) != geo.clean(site["name"])
            or geo.clean(osm_tags.get("addr:city")) != geo.clean(site["city"])
            or osm_tags.get("addr:postcode") != postcode
            or osm_tags.get("addr:country", "FR") != "FR"
            or geo.clean(osm_tags.get("addr:housenumber")) != house
            or not _near(ban_center, osm_position)):
        return None
    # Keep competing records even if incomplete or conflicting. Never choose
    # a convenient match among several same-name establishments in the postcode.
    matches = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if (geo.clean(row.get("name")) != geo.clean(site["name"])
                or geo.clean(row.get("commune")) != geo.clean(site["city"])
                or row.get("postal_code") != postcode):
            continue
        rid = row.get("id")
        if not isinstance(rid, str) or not rid.strip() or len(rid) > 100:
            return None
        record = tuple(row.get(k) for k in (
            "numero", "voie", "site_internet", "latitude", "longitude"))
        if rid in matches and matches[rid] != record:
            return None
        matches[rid] = record
        if len(matches) > 1:
            return None
    if len(matches) != 1:
        return None
    rid, (number, road, url, latitude, longitude) = next(iter(matches.items()))
    if (geo.clean(number) != house or geo.clean(road) != street
            or _passive_directory_host(url) != host):
        return None
    try:
        if isinstance(latitude, bool) or isinstance(longitude, bool):
            return None
        pos = (float(latitude), float(longitude))
    except (TypeError, ValueError, OverflowError):
        return None
    if not _near(pos, ban_center) or not _near(pos, osm_position):
        return None
    return {
        "schema": "grossesondes.concert.acceslibre-street-conflict-research.v1",
        "acceslibreId": rid,
        "officialAddress": site["address"],
        "osmStreet": old_street,
        "namedVenueAndAddressCorroborated": True,
        "streetRenameProved": False,
        "publicationAllowed": False,
        "approvalsProposed": 0,
    }
