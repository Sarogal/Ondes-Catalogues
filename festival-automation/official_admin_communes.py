"""Independent administrative centre for an already proven 2027 commune.

No candidate URL can ever be fetched: hostname, HTTPS, path, query keys and
HTTP transport are fixed by code. DNS pins the resolved public IP, TLS verifies
geo.api.gouv.fr, proxies and redirects are not used. Ambiguous names fail closed.
Returned WGS84 point is a *commune centre*, NEVER a festival site.
"""
from __future__ import annotations
import json
from math import isfinite
import re
import ssl
from pathlib import Path
import sys
from urllib.parse import urlencode

SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
from dns_pinned_https import DNSPinnedHTTPSConnection
from grossesondes_official_html_edition import fold
from official_historical_communes import COG_URL, historical_parent, read_movements

HOST = "geo.api.gouv.fr"
MAX_BYTES = 160_000
MAX_RESULTS = 50
INSEE = re.compile(r"^[0-9A-B]{5}$")
DEPT = re.compile(r"^[0-9A-B]{2,3}$")


def normalize(value):
    return "".join(re.findall(r"[a-z0-9]+", fold(value)))


def search_url(city, *, delegated=False):
    if (not isinstance(city, str) or not 2 <= len(city.strip()) <= 80
            or not re.fullmatch(r"[\wÀ-ÿ .'()\-]+", city, re.U)
            or any(x in city for x in ("?", "&", "#", "/", "\\", "\r", "\n"))):
        raise ValueError("Invalid administrative commune search")
    fields = {
        "nom": city.strip(),
        "fields": "nom,code,codeDepartement,departement,centre",
        "format": "geojson",
        "geometry": "centre",
    }
    if delegated:
        fields["fields"] += ",type,chefLieu"
        path = "/communes_associees_deleguees"
    else:
        fields["zone"] = "metro,drom,com"
        path = "/communes"
    return f"https://{HOST}{path}?{urlencode(fields)}"


def fetch_admin_communes(url):
    """Only this one exact API may be requested; never follow redirects."""
    if (not isinstance(url, str) or url != search_url_from_existing(url)):
        raise ValueError("Unexpected administrative API request")
    conn = DNSPinnedHTTPSConnection(HOST, port=443, timeout=10,
                                    context=ssl.create_default_context())
    try:
        conn.request("GET", url.split(HOST, 1)[1],
                     headers={"User-Agent": "GrossesOndesFranceCommune/1.0",
                              "Accept": "application/geo+json,application/json",
                              "Accept-Encoding": "identity"})
        response = conn.getresponse()
        data = response.read(MAX_BYTES + 1)
        if (response.status != 200 or len(data) > MAX_BYTES
                or response.getheader("Content-Encoding", "identity").lower() != "identity"
                or response.getheader("Content-Type", "").split(";", 1)[0].lower()
                   not in ("application/json", "application/geo+json")):
            raise ValueError("Untrusted administrative response")
        return json.loads(data.decode("utf-8"))
    finally:
        conn.close()


def search_url_from_existing(url):
    """Canonical path/query reconstructed from one validated name field."""
    from urllib.parse import parse_qs, urlsplit
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.hostname != HOST
                or parts.netloc != HOST or parts.path not in (
                    "/communes", "/communes_associees_deleguees")
                or parts.fragment or parts.username is not None):
            raise ValueError("Invalid api origin")
        fields = parse_qs(parts.query, strict_parsing=True, keep_blank_values=True)
        delegated = parts.path == "/communes_associees_deleguees"
        allowed = {"nom", "fields", "format", "geometry"}
        if not delegated:
            allowed.add("zone")
        if set(fields) != allowed:
            raise ValueError("Unapproved API query")
        if any(len(values) != 1 for values in fields.values()):
            raise ValueError("Duplicate query")
        return search_url(fields["nom"][0], delegated=delegated)
    except (TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Unapproved API query") from exc


def verified_commune(city, known_department=None, reader=fetch_admin_communes,
                     *, department_label=None, delegated_reader=None, historical_reader=None):
    """Return a UNIQUE exact administrative commune centre or None.

    Department codes in signed rows disambiguate same-name communes. A
    department LABEL is never silently converted into an INSEE code.
    """
    try:
        url = search_url(city)
        source = reader(url)
        if not isinstance(source, dict) or source.get("type") != "FeatureCollection":
            return None
        features = source.get("features")
        if not isinstance(features, list) or len(features) > MAX_RESULTS:
            return None
        expected = normalize(city)
        if department_label is not None and (
                not isinstance(department_label, str)
                or not re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’\- ]{1,79}",
                                    department_label)
                or len(normalize(department_label)) < 3):
            return None
        if known_department not in (None, ""):
            if (not isinstance(known_department, str)
                    or DEPT.fullmatch(known_department.strip().upper()) is None):
                return None  # A département label requires its own government proof.
            dept_code = known_department.strip().upper()
        else:
            dept_code = None
        # Only a well-formed ordinary response without ANY exact-name
        # match may trigger the delegated/associated commune fallback.
        # Ambiguity or an invalid exact match is not permission to guess.
        exact = [f for f in features if isinstance(f, dict)
                 and isinstance(f.get("properties"), dict)
                 and isinstance(f["properties"].get("nom"), str)
                 and normalize(f["properties"]["nom"]) == expected]
        delegated = False
        if not exact:
            url = search_url(city, delegated=True)
            source = (delegated_reader or reader)(url)
            if not isinstance(source, dict) or source.get("type") != "FeatureCollection":
                return None
            features = source.get("features")
            if not isinstance(features, list) or len(features) > MAX_RESULTS:
                return None
            delegated = True
            # Do not fall back from an exact but invalid or ambiguous record.
            # Historical names are only considered after two valid searches
            # have returned no exact name at all.
            if not any(isinstance(f, dict)
                       and isinstance(f.get("properties"), dict)
                       and isinstance(f["properties"].get("nom"), str)
                       and normalize(f["properties"]["nom"]) == expected
                       for f in features):
                history = historical_reader
                if history is None and reader is fetch_admin_communes and delegated_reader is None:
                    history = read_movements
                if history is None:
                    return None
                parent = historical_parent(city, dept_code, history())
                if parent is None:
                    return None
                historical_code, parent_name, parent_code = parent
                current = verified_commune(
                    parent_name, dept_code, reader,
                    department_label=department_label,
                    delegated_reader=delegated_reader,
                    historical_reader=lambda: "")
                if (current is None or current["codeInsee"] != parent_code
                        or current["geoSource"] != search_url(parent_name)):
                    return None
                return dict(current, city=city.strip(), geoCity=current["city"],
                            historicalInsee=historical_code, historicalSource=COG_URL)
        matches = []
        for feature in features:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                continue
            props, geometry = feature.get("properties"), feature.get("geometry")
            if not isinstance(props, dict) or not isinstance(geometry, dict):
                continue
            nom, code, dep = (props.get("nom"), props.get("code"),
                              props.get("codeDepartement"))
            if delegated and (
                    props.get("type") not in ("commune-deleguee", "commune-associee")
                    or not isinstance(props.get("chefLieu"), str)
                    or INSEE.fullmatch(props["chefLieu"]) is None):
                continue
            coords = geometry.get("coordinates")
            department = props.get("departement")
            if department_label is not None and (
                    not isinstance(department, dict)
                    or not isinstance(department.get("nom"), str)
                    or department.get("code") != dep
                    or normalize(department["nom"]) != normalize(department_label)):
                continue
            if (not isinstance(nom, str) or normalize(nom) != expected
                    or not isinstance(code, str) or INSEE.fullmatch(code) is None
                    or not isinstance(dep, str) or DEPT.fullmatch(dep) is None
                    or (dept_code is not None and dept_code != dep.upper())
                    or geometry.get("type") != "Point"
                    or not isinstance(coords, list) or len(coords) != 2
                    or not all(type(c) in (int, float) and isfinite(c) for c in coords)
                    or not (-180 <= coords[0] <= 180 and -90 <= coords[1] <= 90)
                    or (coords[0] == 0 and coords[1] == 0)):
                continue
            matches.append((code, nom, float(coords[1]), float(coords[0])))
        if len(matches) != 1:
            return None
        code, nom, lat, lon = matches[0]
        return {"city": nom, "codeInsee": code, "lat": lat, "lon": lon,
                "geoPrecision": "commune", "geoSource": url,
                "markerMeaning": "centre_indicatif_de_commune"}
    except (OSError, TimeoutError, ValueError, TypeError, UnicodeError):
        return None


def verified_unique_current_commune(city, known_department=None, reader=fetch_admin_communes):
    """Review a city-only claim with one ordinary national administrative read.

    Unlike the legacy resolver, this lane requires a unique exact name among
    all returned current communes, even if a signed department is available.
    No postal address, historical/delegated fallback, or publication authority.
    Reject a malformed exact homonym rather than silently dropping it.
    """
    try:
        url = search_url(city)
        if known_department not in (None, "") and (
                not isinstance(known_department, str)
                or DEPT.fullmatch(known_department) is None):
            return None
        payload = reader(url)
        if (not isinstance(payload, dict) or payload.get("type") != "FeatureCollection"
                or not isinstance(payload.get("features"), list)
                or len(payload["features"]) > MAX_RESULTS):
            return None
        exact = []
        expected = normalize(city)
        for item in payload["features"]:
            if (not isinstance(item, dict) or item.get("type") != "Feature"
                    or not isinstance(item.get("properties"), dict)
                    or not isinstance(item["properties"].get("nom"), str)):
                return None
            if normalize(item["properties"]["nom"]) == expected:
                exact.append(item)
        if len(exact) != 1:
            return None
        props = exact[0]["properties"]
        code, dep = props.get("code"), props.get("codeDepartement")
        # Ordinary mainland municipalities only for this initial lane.
        if (not isinstance(dep, str) or re.fullmatch(r"(?:0[1-9]|[1-8]\d|9[0-5])", dep) is None
                or dep == "20"
                or not isinstance(code, str) or re.fullmatch(r"\d{5}", code) is None
                or not code.startswith(dep)
                or known_department not in (None, "", dep)
                or any(k in props for k in ("chefLieu", "type"))):
            return None
        department = props.get("departement")
        if (not isinstance(department, dict) or department.get("code") != dep
                or not isinstance(department.get("nom"), str)
                or not department["nom"].strip()):
            return None

        def same_read(requested):
            if requested != url:
                raise ValueError("No secondary administrative lookup")
            return payload

        result = verified_commune(city, dep, same_read)
        if (not result or result["geoSource"] != url
                or result["codeInsee"] != code
                or "historicalInsee" in result or "geoCity" in result):
            return None
        return dict(result, publication_authorized=False)
    except (OSError, TimeoutError, ValueError, TypeError, UnicodeError, KeyError):
        return None
