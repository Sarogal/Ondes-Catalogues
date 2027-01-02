"""Private, bounded DATAtourisme TeachingFarm discovery (issue #1811).

API documentation: https://api.datatourisme.fr/v1/docs
Ontology: https://www.datatourisme.fr/ontology/core#TeachingFarm
No schedule, publication, geocoding or visits to candidate websites.
The caller must commit complete batch + cursor together. A live compatibility
pilot with a configured API key is required before connecting to production.
"""
from datetime import date, datetime
import json
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import UUID

API = "https://api.datatourisme.fr/v1/catalog"
PAGE_SIZE = 20
MAX_PAGES = 3
MAX_PAGE = 10_000 // PAGE_SIZE
MAX_BYTES = 500_000
MAX_SECONDS = 30
SCHEMA = "ptitesondes.datatourisme_teaching_farm_private_batch.v1"
FIELDS = (
    "uuid,label,type,isObsolete,lastUpdate,hasBeenCreatedBy.legalName,"
    "isLocatedAt.address.addressLocality,isLocatedAt.address.postalCode,"
    "isLocatedAt.address.hasAddressCity.insee"
)
FARM = "TeachingFarm"
FLAGS = {"public_eligible": False, "publication_ready": False,
         "gps_verified": False, "official_site_verified": False,
         "public_access_verified": False, "public_writes": 0}


def request_url(page):
    if type(page) is not int or not 1 <= page <= MAX_PAGE:
        raise ValueError("invalid_datatourisme_page")
    return API + "?" + urlencode({
        "filters": "type[eq]=TeachingFarm", "fields": FIELDS, "lang": "fr",
        "page": page, "page_size": PAGE_SIZE, "sort": "uuid[asc]",
    })


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_page(page, api_key):
    """Fixed HTTPS host and header-only credential; never follow next URLs."""
    if (not isinstance(api_key, str) or not 1 <= len(api_key) <= 512
            or not api_key.isascii() or any(not 33 <= ord(c) <= 126 for c in api_key)):
        raise ValueError("datatourisme_key_missing_or_invalid")
    req = Request(request_url(page), headers={"X-API-Key": api_key,
                  "Accept": "application/json", "User-Agent": "PtitesOndes-research/1"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=8) as response:
            payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ValueError("datatourisme_response_too_large")
        return json.loads(payload)
    except (OSError, ValueError, UnicodeError, RecursionError):
        # Do not expose upstream URL, response body or authentication headers.
        raise ValueError("datatourisme_source_unavailable") from None


def _text(value, limit=180):
    if isinstance(value, dict):  # French language maps only; no fallback guessing.
        value = value.get("fr")
    if (isinstance(value, str) and 1 <= len(value.strip()) <= limit
            and not any(ord(c) < 32 or ord(c) == 127 for c in value)):
        return value.strip()
    return None


def _objects(value):
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if (isinstance(value, list) and len(value) <= 30
            and all(isinstance(item, dict) for item in value)):
        return value
    raise ValueError("invalid_datatourisme_object_list")


def _farm_type(value):
    # API filters use short ontology keys; tolerate explicit full ontology IRI
    # or the controlled key object. Never infer from free-text farm names.
    types = value if isinstance(value, list) else [value]
    if not 1 <= len(types) <= 40:
        return False
    return any((t.get("key") if isinstance(t, dict) else t) in
               (FARM, "https://www.datatourisme.fr/ontology/core#TeachingFarm")
               for t in types)


def _identity(poi):
    raw = poi.get("uuid")
    if not isinstance(raw, str) or len(raw) != 36:
        raise ValueError("invalid_datatourisme_uuid")
    try:
        return str(UUID(raw))
    except ValueError:
        raise ValueError("invalid_datatourisme_uuid") from None


def _source_day(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value).isoformat()
        if re.match(r"^\d{4}-\d{2}-\d{2}T", value):
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if stamp.tzinfo is not None:
                return stamp.date().isoformat()
    except ValueError:
        pass
    return None


def parse_poi(poi):
    if not isinstance(poi, dict) or not _farm_type(poi.get("type")):
        raise ValueError("datatourisme_type_filter_mismatch")
    uuid = _identity(poi)
    if "isObsolete" in poi and type(poi["isObsolete"]) is not bool:
        raise ValueError("invalid_datatourisme_obsolete_flag")
    name = _text(poi.get("label"))
    if not name:
        raise ValueError("invalid_datatourisme_label")
    places = set()
    for location in _objects(poi.get("isLocatedAt")):
        for address in _objects(location.get("address")):
            city = _text(address.get("addressLocality"))
            postcode = _text(address.get("postalCode"), 5)
            if not postcode or not re.fullmatch(r"\d{5}", postcode):
                postcode = None
            admin = address.get("hasAddressCity")
            insee = _text(admin.get("insee"), 5) if isinstance(admin, dict) else None
            if not insee or not re.fullmatch(r"(?:\d{5}|2[AB]\d{3})", insee):
                insee = None
            if city and insee:
                places.add((city, postcode or "", insee))
    # Conflicting addresses do not become a city centroid or guessed identity.
    city, postcode, insee = next(iter(places)) if len(places) == 1 else (None, None, None)
    creators = sorted({creator for x in _objects(poi.get("hasBeenCreatedBy"))
                       if (creator := _text(x.get("legalName"))) is not None})
    return {"source_uuid": uuid, "name_hint": name, "city_hint": city,
            "postal_code_hint": postcode or None, "insee_hint": insee,
            "source_creator_names": creators,
            "source_last_update": _source_day(poi.get("lastUpdate")),
            "source_obsolete": poi.get("isObsolete"),
            "category_hint_only": "ferme-pedagogique", "kind": "permanent_place",
            **FLAGS}


def parse_page(doc, page):
    request_url(page)  # Validate the local cursor, never use provider next URLs.
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict):
        raise ValueError("invalid_datatourisme_page")
    meta, objects = doc["meta"], doc.get("objects")
    total = meta.get("total")
    if type(total) is not int or not 0 <= total <= MAX_PAGE * PAGE_SIZE:
        raise ValueError("datatourisme_pagination_requires_review")
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    if (type(meta.get("page")) is not int or meta["page"] != page
            or type(meta.get("page_size")) is not int or meta["page_size"] != PAGE_SIZE
            or type(meta.get("total_pages")) is not int
            or meta["total_pages"] not in ({0, 1} if total == 0 else {pages})
            or page > pages or not isinstance(objects, list)
            or len(objects) != min(PAGE_SIZE, max(0, total - (page - 1) * PAGE_SIZE))):
        raise ValueError("incomplete_datatourisme_page")
    rows = [parse_poi(poi) for poi in objects]
    ids = [r["source_uuid"] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate_datatourisme_uuid")
    if ids != sorted(ids):
        raise ValueError("datatourisme_sort_mismatch")
    return rows, total, pages


def scan(start_page=1, *, fetch, budget=MAX_PAGES, clock=monotonic):
    """Resume within request budget; recover only on proven catalogue shrink.

    A failed first cursor page is not evidence that the page disappeared.
    A fresh, fully valid first page must prove the old index is out of range.
    The probe counts against the same budget; one-request runs fail closed.
    """
    request_url(start_page)
    if type(budget) is not int or not 1 <= budget <= MAX_PAGES:
        raise ValueError("invalid_datatourisme_budget")
    page, total, records, seen = start_page, None, [], set()
    actual_start = start_page
    pages_examined = requests_used = 0
    recovered = False
    deadline = clock() + MAX_SECONDS
    while requests_used < budget:
        if requests_used and clock() >= deadline:
            break
        requests_used += 1
        try:
            rows, n, pages = parse_page(fetch(page), page)
        except (OSError, ValueError):
            if (pages_examined or page == 1 or requests_used >= budget
                    or clock() >= deadline):
                raise
            # One safe recovery probe; never trust an error or out-of-range
            # response itself, and never retry in-range pages as a reset.
            requests_used += 1
            rows, n, pages = parse_page(fetch(1), 1)
            if start_page <= pages:
                raise ValueError("datatourisme_cursor_page_still_exists") from None
            page = actual_start = 1
            recovered = True
        if total is not None and total != n:
            raise ValueError("datatourisme_catalogue_changed")
        total = n
        pages_examined += 1
        for row in rows:
            key = row["source_uuid"]
            if key in seen:
                raise ValueError("duplicate_datatourisme_uuid_across_pages")
            if records and key <= records[-1]["source_uuid"]:
                raise ValueError("datatourisme_sort_mismatch_across_pages")
            seen.add(key)
            records.append(row)
        if page == pages:
            page = 1
            break
        page += 1
    return {"schema": SCHEMA, "requested_start_page": start_page,
            "start_page": actual_start, "recovered_from_shrink": recovered,
            "requests_used": requests_used, "pages_examined": pages_examined,
            "next_page": page, "total": total,
            "rows_examined": len(records), "records": records, **FLAGS}
