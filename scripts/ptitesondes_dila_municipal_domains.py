#!/usr/bin/env python3
"""Independently verify municipality website domains using the DILA directory.

No city/venue allowlist: the first-party municipality site is taken ONLY from
the official public administration directory, never OpenAgenda or OSM fields.
This authenticates a municipal WEB DOMAIN, not a venue, event, rights, or GPS.
"""
import ipaddress
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from proof import norm

DILA_RECORDS = ("https://api-lannuaire.service-public.gouv.fr/api/explore/"
                "v2.1/catalog/datasets/api-lannuaire-administration/records")
SCHEMA = "ptitesondes.dila_municipal_domain_proof.v1"
MAX_RECORDS = 30
MAX_BYTES = 240_000
MAX_SOURCE_SITES = 5
BLOCKED_SHARED = frozenset((
    "facebook.com", "instagram.com", "wordpress.com", "blogspot.com",
    "wixsite.com", "sites.google.com", "google.com", "linktr.ee",
    "youtube.com", "x.com", "twitter.com", "github.io", "netlify.app",
    "webflow.io", "canva.site",
))
NAME = re.compile(r"[\w\u00C0-\u024F .\-'’]{1,120}\Z", re.UNICODE)
DNS_NAME = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\Z")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _host(url):
    if not isinstance(url, str) or len(url) > 600:
        return None
    try:
        p = urlsplit(url)
        if (p.scheme != "https" or not p.hostname or p.username
                or p.password or p.port not in (None, 443)
                or p.fragment or not DNS_NAME.fullmatch(p.hostname)
                or p.hostname.endswith((".local", ".localhost", ".internal"))
                or p.hostname in ("localhost",)):
            return None
        try:
            ipaddress.ip_address(p.hostname)
            return None
        except ValueError:
            pass
        host = p.hostname
        if any(host == blocked or host.endswith("." + blocked)
               for blocked in BLOCKED_SHARED):
            return None
        return host
    except ValueError:
        return None


def _structured(value, max_items=50):
    if isinstance(value, str):
        if len(value) > 50000:
            return None
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return None
    return value if isinstance(value, list) and len(value) <= max_items else None


def dila_query(city, *, insee=None):
    """Restrict user-derived query to a documented ODS search expression."""
    if (not isinstance(city, str) or not NAME.fullmatch(city)
            or any(c in city for c in ('"', "\\", "\n", "\r"))
            or not norm(city)):
        raise ValueError("invalid_municipality")
    # Exact ODSQL equality avoids matching every neighboring city with
    # a similar name (e.g. Montpellier vs Murviel-lès-Montpellier).
    condition = 'nom = "Mairie - ' + city + '"'
    if insee is not None:
        if not isinstance(insee, str) or not re.fullmatch(r"(?:[0-9]{5}|2[AB][0-9]{3})", insee):
            raise ValueError("invalid_municipality_code")
        # Search by administrative identifier, then recheck exact name and
        # mairie pivot against the complete returned record set.
        condition = ('code_insee_commune = "' + insee + '" AND categorie = "SL"'
                     ' AND startswith(nom, "Mairie - ")')
    return DILA_RECORDS + "?" + urlencode({
        "where": condition, "limit": MAX_RECORDS,
        "select": ("nom,pivot,code_insee_commune,adresse,categorie,"
                   "statut_de_diffusion,version_type,site_internet,url_service_public,copyright"),
    })


def fetch_dila(city, opener=None, *, insee=None):
    url = dila_query(city, insee=insee)
    fetch = opener or build_opener(NoRedirect()).open
    with fetch(Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "PtitesOndesDILAMunicipalSource/1.0 (read-only)",
    }), timeout=18) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("dila_redirect_or_bad_status")
        raw = response.read(MAX_BYTES + 1)
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("dila_response_oversized")
    return json.loads(raw)


def municipal_site_hosts(city, response, *, expected_insee=None, diagnostics=None):
    """Return exactly identified mairie site domains; empty = fail closed.

    A self-described OpenAgenda 'official=1', claimed OA location website or
    OSM website tag can NEVER create this evidence.
    """
    def note(reason):
        if diagnostics is not None:
            diagnostics[reason] += 1

    if (not isinstance(city, str) or not norm(city)
            or (expected_insee is not None and (not isinstance(expected_insee, str)
                or not re.fullmatch(r"(?:[0-9]{5}|2[AB][0-9]{3})", expected_insee)))):
        note("dila_invalid_identity")
        return frozenset()
    if (not isinstance(response, dict)
            or not isinstance(response.get("results"), list)
            or type(response.get("total_count")) is not int
            or not 0 <= response["total_count"] <= MAX_RECORDS
            or len(response["results"]) != response["total_count"]):
        note("dila_incomplete_response")
        return frozenset()
    if not response["results"]:
        note("dila_empty_response")
        return frozenset()
    matching = []
    for row in response["results"]:
        if not isinstance(row, dict):
            continue
        url = row.get("url_service_public")
        try:
            parsed = urlsplit(url)
            canonical = (parsed.scheme == "https"
                         and parsed.hostname == "lannuaire.service-public.gouv.fr"
                         and not parsed.username and not parsed.password
                         and parsed.port in (None, 443))
        except (TypeError, ValueError):
            canonical = False
        if not canonical:
            note("dila_record_canonical_url_invalid")
            continue
        if norm(row.get("nom")) != norm("Mairie - " + city):
            note("dila_record_name_mismatch")
            continue
        if (row.get("categorie") != "SL"
                or str(row.get("statut_de_diffusion")).lower() != "true"
                or row.get("version_type") != "Publiable"
                or row.get("copyright") !=
                    "Direction de l'information légale et administrative (Premier ministre)"):
            note("dila_record_provenance_invalid")
            continue
        pivots = _structured(row.get("pivot"))
        addresses = _structured(row.get("adresse"))
        if pivots is None or addresses is None:
            note("dila_record_structure_invalid")
            continue
        code = str(row.get("code_insee_commune") or "")
        # Corsica has official 2A/2B commune codes, not five digits.
        if (not re.fullmatch(r"(?:[0-9]{5}|2[AB][0-9]{3})", code)
                or (expected_insee is not None and code != expected_insee)):
            note("dila_code_unmatched")
            continue
        if not any(
                isinstance(item, dict)
                and item.get("type_service_local") == "mairie"
                and isinstance(item.get("code_insee_commune"), list)
                and code in item["code_insee_commune"]
                for item in pivots):
            note("dila_record_pivot_mismatch")
            continue
        if not any(
                isinstance(item, dict)
                and norm(item.get("nom_commune")) == norm(city)
                and item.get("pays") == "France"
                for item in addresses):
            note("dila_record_address_mismatch")
            continue
        matching.append(row)
    # A homonymous municipality, multiple mairie records, or partial API
    # results must not cause us to silently pick an arbitrary site.
    if len(matching) != 1:
        note("dila_mairie_unmatched" if not matching else "dila_mairie_ambiguous")
        return frozenset()
    sites = _structured(matching[0].get("site_internet"),
                        max_items=MAX_SOURCE_SITES)
    if sites is None:
        note("dila_site_field_missing_or_invalid")
        return frozenset()
    result = set()
    for site in sites:
        if not isinstance(site, dict):
            return frozenset()
        # DILA can list multiple labelled deep links alongside its
        # unlabelled official home page. Never grant authority to all the
        # unrelated domains referenced by those service links.
        if site.get("libelle") not in (None, ""):
            note("dila_site_labelled")
            continue
        value = site.get("valeur")
        try:
            parsed_site = urlsplit(value)
        except (ValueError, TypeError):
            note("dila_site_url_invalid")
            continue
        if parsed_site.path not in ("", "/") or parsed_site.query:
            note("dila_site_not_homepage")
            continue
        host = _host(value)
        if host is None and parsed_site.scheme == "http":
            # DILA independently identifies the homepage domain. Try the
            # same DNS hostname on HTTPS only, without sending HTTP traffic.
            # The page reader still validates public DNS and pinned TLS.
            note("dila_site_http_only")
            try:
                if (parsed_site.hostname and not parsed_site.username
                        and not parsed_site.password and "@" not in parsed_site.netloc
                        and parsed_site.port in (None, 80)
                        and not parsed_site.fragment
                        and value == value.strip()
                        and not any(ord(ch) < 33 or ord(ch) == 127 for ch in value)):
                    host = _host("https://" + parsed_site.hostname + "/")
            except (TypeError, ValueError):
                host = None
            if host is not None:
                note("dila_site_https_upgrade_candidate")
        if host is None:
            note("dila_site_url_invalid")
            continue
        result.add(host)
    if not 1 <= len(result) <= MAX_SOURCE_SITES:
        note("dila_no_eligible_homepage")
        return frozenset()
    note("dila_homepage_found")
    return frozenset(result)


def approved_municipal_page_host(page_url, city, directory_response):
    """Return the page host only if it falls under an independently listed site.

    Prefix 'www.' is normalized only for subdomain checks; domain is never
    inferred by removing arbitrary public suffixes or project keywords.
    """
    p = _host(page_url)
    if p is None:
        return None
    sites = municipal_site_hosts(city, directory_response)
    for site in sites:
        root = site[4:] if site.startswith("www.") else site
        # Never treat a bare top-level domain, government/public suffix,
        # or generic infrastructure namespace as a municipal site scope.
        # Without a public-suffix library, fail closed on these cases.
        if (root.count(".") < 1 or root in (
                "gouv.fr", "gov.fr", "edu.fr", "ac.fr",
                "service-public.gouv.fr", "data.gouv.fr")):
            continue
        if p in (site, root) or p.endswith("." + root):
            return p
    return None


def redacted_directory_status(city, directory_response, page_url):
    host = approved_municipal_page_host(page_url, city, directory_response)
    return {
        "schema": SCHEMA, "mode": "independent_municipal_host_only",
        "directory_municipality_matched": bool(municipal_site_hosts(city, directory_response)),
        "candidate_page_host_correlated": host is not None,
        "official_venue_verified": False,
        "event_sessions_verified": False,
        "publication_ready": False,
        "public_writes": 0,
    }


def oa_location_identity_matches(group, event):
    """Check an immutable OA UID and French place, even without a website.

    Missing `location.website` cannot become an automatic exclusion:
    the separate DILA mairie directory may supply an official homepage
    with a direct, exact-name venue link. This does not attest a session.
    """
    if not isinstance(group, dict) or not isinstance(event, dict):
        return False
    uids = group.get("uids")
    loc = event.get("location")
    return bool(
        isinstance(uids, list) and uids
        and isinstance(loc, dict)
        and str(event.get("uid")) in uids
        and type(event.get("state")) is int and event["state"] == 2
        and type(event.get("status")) is int and event["status"] == 1
        and event.get("removed") is not True
        and event.get("attendanceMode") in (1, 3)
        and loc.get("countryCode") in ("FR", "GP", "MQ", "GF", "RE", "YT")
        and norm(loc.get("name")) and norm(loc.get("adminLevel4"))
        and norm(loc.get("name")) == norm(group.get("venue"))
        and norm(loc.get("adminLevel4")) == norm(group.get("city"))
    )


def verified_oa_location_website(group, event, directory_response):
    """Use a DIRECT OA v2 location website only as a candidate page URL.

    OpenAgenda location.website is self-declared. It cannot serve as a
    source-ownership proof unless a *separate* DILA mairie record confirms
    the exact municipality domain. An official page must still contain
    the venue's exact identity/address before publication can be discussed.
    """
    if not oa_location_identity_matches(group, event):
        return None
    link = event["location"].get("website")
    host = approved_municipal_page_host(link, group.get("city"),
                                        directory_response)
    return link if host is not None else None
