"""Derive festival discovery indexes from the checked-in Concerts venue registry.

No private state, remote registry, ticketing adapter or guessed URL grants
permission. A shared venue index is a research source, not publication proof.
"""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from dns_pinned_https import safe_public_url
from official_watch import permitted_url
from official_ticket_links import provider_for_host

REGISTRY = Path(__file__).resolve().parents[1] / "automation" / "concerts" / "sources.json"
MAX_REGISTRY_BYTES = 500_000
MAX_VENUES = 500
REGIONS = {
    "Auvergne-Rhône-Alpes": "01 03 07 15 26 38 42 43 63 69 73 74",
    "Bourgogne-Franche-Comté": "21 25 39 58 70 71 89 90",
    "Bretagne": "22 29 35 56",
    "Centre-Val de Loire": "18 28 36 37 41 45",
    "Corse": "2A 2B",
    "Grand Est": "08 10 51 52 54 55 57 67 68 88",
    "Hauts-de-France": "02 59 60 62 80",
    "Île-de-France": "75 77 78 91 92 93 94 95",
    "Normandie": "14 27 50 61 76",
    "Nouvelle-Aquitaine": "16 17 19 23 24 33 40 47 64 79 86 87",
    "Occitanie": "09 11 12 30 31 32 34 46 48 65 66 81 82",
    "Pays de la Loire": "44 49 53 72 85",
    "Provence-Alpes-Côte d'Azur": "04 05 06 13 83 84",
    "Guadeloupe": "971",
    "Martinique": "972",
    "Guyane": "973",
    "La Réunion": "974",
    "Mayotte": "976",
    "Polynésie française": "987",
    "Nouvelle-Calédonie": "988",
}
DEPARTMENT_REGION = {dep: region for region, deps in REGIONS.items()
                     for dep in deps.split()}
VERIFIED = frozenset({
    "official_calendar_discovery_review_only",
    "official_event_detail_adapter_read_only",
    "official_spip_review_only", "official_spip_read_only",
    "official_detail_adapter_read_only",
    "official_dated_venue_detail_review_only",
    "official_dated_single_event_details_review_only",
    "first_party_event_details_read_only",
    "official_ticket_facts_full_date_review_only",
    "official_year_uncertain_detail_review_only",
    "official_wordpress_individual_detail_review_only",
    "first_party_concert_detail_review_only",
    "verified_official_home_or_agenda_2026-11-01",
    "official_paged_firstparty_detail_review_only",
    "official_venue_page_verified_not_collector",
    "official_event_detail_review_only",
    "official_listing_review_only",
    "official_individual_detail_collector_review_only",
    "official_first_party_programme_review_only",
    "official_individual_event_pages_review_only",
    "official_first_party_homepage_detail_review_only",
})
# No individual event slug, ticket purchase page, dated path or query.
LISTING_SEGMENTS = frozenset({
    "agenda", "-agenda-.html", "agenda-concerts", "agenda-2",
    "programme", "programmation", "concert", "concerts", "evenement",
    "evenements", "events", "details", "liste", "rendez-vous",
})
PATH_SEGMENTS = LISTING_SEGMENTS | {"fr", "en", "la-laiterie", "-", "portfolio-category"}
ROOT_VERIFIED = frozenset({
    "official_spip_read_only", "verified_official_home_or_agenda_2026-11-01",
    "official_first_party_homepage_detail_review_only",
    "official_event_detail_review_only",
})
# Already scanned in the dedicated co-presenter lane.
DEDICATED = frozenset({"https://www.6mic-aix.fr/agenda/"})


def derive_venue_indexes(document, existing=()):
    if (not isinstance(document, dict) or not isinstance(document.get("venues"), list)
            or len(document["venues"]) > MAX_VENUES):
        raise ValueError("Invalid shared venue registry")
    seen_urls = set(existing) | set(DEDICATED)
    seen_ids = set()
    result = []
    for row in document["venues"]:
        if (not isinstance(row, dict)
                or row.get("kind") != "official_venue_agenda_candidate"
                or row.get("publish_automatically") is not False
                or not isinstance(row.get("status"), str)
                or row.get("status") not in VERIFIED
                or row.get("priority") not in ("P1", "P2")):
            continue
        key, dep, url = row.get("id"), row.get("department"), row.get("url")
        if (not isinstance(key, str) or not re.fullmatch(r"[a-z0-9-]{3,48}", key)
                or not isinstance(dep, str) or dep not in DEPARTMENT_REGION
                or safe_public_url(url) != url or url is None
                or not permitted_url(url) or url in seen_urls or key in seen_ids):
            continue
        parsed = urlsplit(url)
        if provider_for_host(parsed.hostname):
            continue
        segments = [part.casefold() for part in parsed.path.split("/") if part]
        if not segments:
            if row["status"] not in ROOT_VERIFIED:
                continue
        elif (not any(part in LISTING_SEGMENTS for part in segments)
              or any(part not in PATH_SEGMENTS for part in segments)):
            continue
        seen_urls.add(url)
        seen_ids.add(key)
        result.append({"id": "shared-" + key, "region": DEPARTMENT_REGION[dep], "url": url})
    return result


def shared_venue_indexes(existing=()):
    # Both intake and Publisher independently derive the same fixed sources
    # from their own checkout. Missing optional registry leaves legacy sources.
    try:
        if REGISTRY.stat().st_size > MAX_REGISTRY_BYTES:
            return []
        return derive_venue_indexes(json.loads(REGISTRY.read_text(encoding="utf-8")), existing)
    except (OSError, ValueError, UnicodeError):
        return []
