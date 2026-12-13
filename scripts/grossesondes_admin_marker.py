"""Shape validation for independently published indicative commune markers."""
import re
from urllib.parse import urlencode

COG_URL = "https://www.insee.fr/fr/statistiques/fichier/8740222/v_mvt_commune_2026.csv"
PROOF_KEYS = {"proofMode", "firstObserved", "verifiedAt", "officialSite", "markerMeaning"}
HISTORICAL_KEYS = {"historicalInsee", "historicalSource"}


def historical_proof(resolved):
    return {k: resolved[k] for k in HISTORICAL_KEYS if k in resolved}


def valid_commune_marker_identity(row):
    proof = row.get("geoVerification")
    if not isinstance(proof, dict):
        return False
    source = row.get("geoSource")
    city, parent = row.get("city"), row.get("geoCity")
    if not isinstance(source, str) or not isinstance(city, str) or not isinstance(parent, str):
        return False
    if proof.get("proofMode") == "current-edition-commune-billetweb-calendar.v1":
        from dns_pinned_https import safe_public_url
        from official_admin_communes import search_url
        from structured_evidence import normalize
        from urllib.parse import urlsplit
        from datetime import date
        ticket, site = proof.get("ticketSource"), proof.get("officialSite")
        code = row.get("geoInsee")
        try:
            begin = date.fromisoformat(row["startDate"])
            end = date.fromisoformat(row["endDate"])
            name = row["name"]
            if (set(proof) != PROOF_KEYS | {"ticketSource"}
                    or not isinstance(ticket, str) or safe_public_url(ticket) != ticket
                    or not isinstance(site, str) or safe_public_url(site) != site
                    or row.get("officialSite") != site
                    or urlsplit(site).hostname in ("www.billetweb.fr", "billetweb.fr")
                    or urlsplit(ticket).hostname not in ("www.billetweb.fr", "billetweb.fr")
                    or not re.fullmatch(r"/[a-zA-Z0-9-]+", urlsplit(ticket).path)
                    or not isinstance(name, str) or not name.endswith(" " + str(begin.year))
                    or not begin <= end or begin.year != end.year
                    or date.fromisoformat(proof["verifiedAt"]) > begin
                    or proof["firstObserved"] != proof["verifiedAt"]
                    or row.get("cancelled") is True or row.get("status") in ("Annulé", "Reporté")
                    or not re.fullmatch(re.escape(normalize(name)) + r"(?: [1-9]\d{0,2})?",
                                        normalize(urlsplit(ticket).path[1:]))
                    or not isinstance(code, str)
                    or re.fullmatch(r"(?:0[1-9]|[1-8]\d|9[0-5])\d{3}", code) is None
                    or code.startswith("20") or row.get("department") not in (None, "", code[:2])):
                return False
            return city == parent and source == search_url(city)
        except (ValueError, TypeError, KeyError, UnicodeError):
            return False
    if proof.get("proofMode") == "current-edition-commune-linked-ticket.v1":
        from dns_pinned_https import safe_public_url
        from official_ticket_links import provider_for_host
        from urllib.parse import urlsplit
        ticket = proof.get("ticketSource")
        postal = proof.get("ticketPostalCode")
        if (set(proof) != PROOF_KEYS | {"ticketSource", "ticketPostalCode"}
                or not isinstance(ticket, str) or safe_public_url(ticket) != ticket
                or not provider_for_host(urlsplit(ticket).hostname)
                or not isinstance(postal, str) or re.fullmatch(r"[0-9]{5}", postal) is None
                or postal[:2] in ("00", "20", "97", "98", "99")
                or not isinstance(row.get("geoInsee"), str)
                or not row["geoInsee"].startswith(postal[:2])
                or row.get("department") not in (None, "", postal[:2])):
            return False
        return city == parent and source.startswith((
            "https://geo.api.gouv.fr/communes?",
            "https://geo.api.gouv.fr/communes_associees_deleguees?"))
    if set(proof) == PROOF_KEYS:
        return city == parent and source.startswith((
            "https://geo.api.gouv.fr/communes?",
            "https://geo.api.gouv.fr/communes_associees_deleguees?"))
    if (set(proof) != PROOF_KEYS | HISTORICAL_KEYS
            or proof.get("historicalSource") != COG_URL
            or not isinstance(proof.get("historicalInsee"), str)
            or re.fullmatch(r"[0-9AB]{5}", proof["historicalInsee"]) is None
            or city == parent or not 2 <= len(parent) <= 80
            or not re.fullmatch(r"[\wÀ-ÿ .'()\-]+", parent, re.U)):
        return False
    expected = "https://geo.api.gouv.fr/communes?" + urlencode({
        "nom": parent, "fields": "nom,code,codeDepartement,departement,centre",
        "format": "geojson", "geometry": "centre", "zone": "metro,drom,com",
    })
    return source == expected
