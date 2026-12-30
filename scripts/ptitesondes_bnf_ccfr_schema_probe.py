"""Read-only schema audit of the official BnF CCFr library export.

No record content, names, addresses, contact details or GPS are emitted.
A schema signal is not a publication proof.
"""
from collections import Counter
from io import BytesIO
import json
import re
from urllib.request import Request, build_opener
from xml.etree.ElementTree import iterparse

from ptitesondes_national_cultural_directory_probe import NoRedirect

URL = "https://transfert.bnf.fr/link/33f33821-b90a-48fb-8736-3e4a191700ee"
MAX_BYTES = 40_000_000
MAX_NODES = 600_000
MAX_DEPTH = 40
MAX_PATHS = 2000
TAG = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,79}")


def fetch_export(opener=None):
    reader = opener or build_opener(NoRedirect()).open
    request = Request(URL, headers={"User-Agent": "PtitesOndesCCFrSchema/1.0",
                                    "Accept": "application/xml,text/xml,application/octet-stream,application/force-download"})
    with reader(request, timeout=60) as response:
        if response.status != 200 or response.geturl() != URL:
            raise ValueError("unexpected_export_response")
        raw = response.read(MAX_BYTES + 1)
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid_export_size")
    return raw


def inspect_schema(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid_export_size")
    # Reject DTD/entity declarations before parsing and refuse alternate
    # encodings with embedded NULs. No XInclude, external parser or resolver.
    if b"\x00" in raw or re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
        raise ValueError("unsafe_xml")
    header = re.match(br'\s*(?:\xef\xbb\xbf)?\s*<\?xml\b[^?]{0,200}\?>', raw)
    if header:
        encoding = re.search(br'encoding\s*=\s*["\']([^"\']+)["\']', header.group(), re.I)
        if encoding and encoding.group(1).lower() not in (b"utf-8", b"utf8", b"iso-8859-1", b"us-ascii", b"windows-1252"):
            raise ValueError("unsupported_xml_encoding")
    stack, paths, nodes = [], Counter(), 0
    for event, elem in iterparse(BytesIO(raw), events=("start", "end")):
        if event == "start":
            name = elem.tag.rsplit("}", 1)[-1]
            if not TAG.fullmatch(name):
                raise ValueError("invalid_schema_tag")
            stack.append(name)
            nodes += 1
            if len(stack) > MAX_DEPTH or nodes > MAX_NODES:
                raise ValueError("xml_budget_exceeded")
            paths["/".join(stack)] += 1
            if len(paths) > MAX_PATHS:
                raise ValueError("schema_budget_exceeded")
        else:
            stack.pop()
            elem.clear()
    return {"bytes": len(raw), "nodes": nodes, "distinct_paths": len(paths),
            "schema_paths": dict(paths.most_common(80)),
            "publication_ready": False, "public_writes": 0}


def library_index(raw):
    """Index exact named library/address identities, retaining ambiguity.

    Reuse the bounded schema validation before the second parsing pass.
    No approximation, inferred RCR, or publication permission.
    """
    from ptitesondes_family_national_source_preflight import norm_text
    from ptitesondes_cultural_directory_geo_probe import point
    inspect_schema(raw)
    index = {}
    for _, elem in iterparse(BytesIO(raw), events=("end",)):
        if elem.tag != "INSTITUTION":
            continue
        fields = elem.findall("XML_FIELD")
        if len(fields) != 1:
            elem.clear()
            continue
        field = fields[0]
        dids = field.findall("DID_SEL")
        if len(dids) != 1:
            elem.clear()
            continue
        did = dids[0]
        names = {norm_text(n.text) for key in ("NOMETABLISSEMENT", "NOMCOURT1", "NOMCOURT2", "NOMETABAFF")
                 for n in did.findall(key) if isinstance(n.text, str) and len(n.text) <= 180} - {""}
        ids = did.findall("CODERCR")
        rcr = ids[0].text.strip() if len(ids) == 1 and isinstance(ids[0].text, str) else ""
        for address in field.findall("ADRESSES_SEL/ADRESSE_SET"):
            def single(key):
                entries = address.findall(key)
                return entries[0].text.strip() if len(entries) == 1 and isinstance(entries[0].text, str) else ""
            town, postcode = norm_text(single("ADRES_COMMUNE")), single("ADRES_CODEPOSTAL")
            if not town or not re.fullmatch(r"\d{5}", postcode):
                continue
            country = norm_text(single("ADRES_PAYS"))
            loc = point(single("ADRES_LATITUDE"), single("ADRES_LONGITUDE"))
            street = norm_text(single("ADRES_NOMRUE"))
            valid = bool(re.fullmatch(r"\d{9}", rcr) and country in ("fr", "france") and loc and street)
            hit = (rcr, street, loc) if valid else None
            for name in names:
                key = town, postcode, name
                bucket = index.setdefault(key, [])
                if len(bucket) < 2:
                    bucket.append(hit)
        elem.clear()
    return index


def library_metadata(raw):
    """Bounded public directory service and website hints, keyed by unique RCR."""
    from ptitesondes_national_cultural_directory_probe import directory_website_hints
    from ptitesondes_open_world_permanent_place_draft import ACTIVITIES, ACCESS, RESTRICTED
    from ptitesondes_family_national_source_preflight import norm_text
    inspect_schema(raw)
    result = {}
    for _, elem in iterparse(BytesIO(raw), events=("end",)):
        if elem.tag != "INSTITUTION":
            continue
        fields = elem.findall("XML_FIELD")
        if len(fields) != 1:
            elem.clear()
            continue
        field = fields[0]
        ids = field.findall("DID_SEL/CODERCR")
        rcr = ids[0].text.strip() if len(ids) == 1 and isinstance(ids[0].text, str) else ""
        if not re.fullmatch(r"\d{9}", rcr):
            elem.clear()
            continue
        links = [n.text for n in field.findall("CONTACT_SEL/ACCESWEB") if isinstance(n.text, str)]
        websites = directory_website_hints({"site_internet_et_autres_liens": links}, try_https_upgrade=True)
        services = [norm_text(n.text) for key in ("TYPESERVICE", "SERVICE_SPECIF", "SERVICE_RENS", "SERVICE_CONDUTIL")
                    for n in field.findall("SERVICES_SEL/SERVICE_SET/" + key)
                    if isinstance(n.text, str) and len(n.text) <= 4000]
        access = [norm_text(n.text) for key in ("CONDITIONACCES", "NOTECONDACCESS")
                  for n in field.findall("ACCES_SEL/" + key)
                  if isinstance(n.text, str) and len(n.text) <= 4000]
        restricted = any(RESTRICTED.search(s) for s in services + access)
        youth = any(re.search(pattern, s) for pattern, _ in ACTIVITIES for s in services)
        public = any(re.search(pattern, s) for pattern, _ in ACCESS for s in access)
        # Only URLs attached to the very service carrying an explicit youth
        # signal are useful here; catalogue links and unrelated services are not.
        service_links = []
        for service in field.findall("SERVICES_SEL/SERVICE_SET"):
            texts = [norm_text(n.text) for key in ("TYPESERVICE", "SERVICE_SPECIF", "SERVICE_RENS", "SERVICE_CONDUTIL")
                     for n in service.findall(key) if isinstance(n.text, str) and len(n.text) <= 4000]
            if (any(re.search(pattern, text) for pattern, _ in ACTIVITIES for text in texts)
                    and not any(RESTRICTED.search(text) for text in texts)):
                service_links.extend(n.text for n in service.findall("SERVICE_URL") if isinstance(n.text, str))
        youth_sites = directory_website_hints({"site_internet_et_autres_liens": service_links}, try_https_upgrade=True)
        result[rcr] = None if rcr in result else {
            "websites": websites, "youth_hint": youth and not restricted,
            **({"youth_service_websites": youth_sites} if youth_sites and not restricted else {}),
            "public_hint": public and not restricted, "restricted_hint": restricted}
        elem.clear()
    return result


def compare_cultural(leads, index):
    """Exact name, commune, postcode, single RCR and point; counts only."""
    from ptitesondes_family_national_source_preflight import norm_text
    from ptitesondes_cultural_directory_geo_probe import classify, point, distance
    from ptitesondes_cultural_directory_identity import address_format, directory_identity
    counts, numberless = Counter(), Counter()
    for lead in leads:
        names = {norm_text(lead.get(k)) for k in ("nom_du_lieu", "nom_usuel_du_lieu")} - {""}
        town, postcode = norm_text(lead.get("commune")), lead.get("code_postal")
        hits = set()
        ambiguous = False
        for name in names:
            bucket = index.get((town, postcode, name), [])
            if len(bucket) > 1:
                ambiguous = True
            hits.update(bucket)
        if ambiguous or len(hits) > 1:
            reason = "ambiguous_library"
        elif not hits:
            reason = "no_exact_library"
        elif None in hits:
            reason = "invalid_library_record"
        elif classify(lead) != "distinct_directory_point_unverified":
            reason = "culture_point_unverified"
        else:
            _, street, loc = next(iter(hits))
            culture = point(lead.get("latitude"), lead.get("longitude"))
            if distance(culture, loc) > 65:
                reason = "point_conflict"
            elif street != norm_text(lead.get("numero_et_libelle_voie")):
                reason = "point_concordant_address_unconfirmed"
            elif not address_format(lead.get("adresse_complete"), street, postcode, lead["commune"]):
                reason = "point_concordant_directory_address_unconfirmed"
            else:
                reason = "point_and_street_concordant_hint"
        counts[reason] += 1
        diagnostics = Counter()
        directory_identity(lead.get("commune"), lead.get("nom_du_lieu") or lead.get("nom_usuel_du_lieu"), lead, diagnostics)
        if diagnostics.get("numbered_street_missing"):
            numberless[reason] += 1
    return {"leads": len(leads), "counts": dict(counts), "numberless_counts": dict(numberless),
            "publication_ready": False, "public_writes": 0}


def compare_acceslibre(index, rows, *, inspect=None, metadata=None, review_offset=0, review_limit=None):
    """National exact join, counting distinct RCRs, never publishing GPS."""
    from ptitesondes_family_national_source_preflight import norm_text
    from ptitesondes_cultural_directory_geo_probe import distance
    from ptitesondes_acceslibre_geo_hints import _row
    buckets = {}
    scanned = 0
    for row in rows:
        scanned += 1
        key = (norm_text(row.get("commune")), row.get("postal_code"), norm_text(row.get("name")))
        if key not in index:
            continue
        bucket = buckets.setdefault(key, {})
        rid = row.get("id")
        parsed = _row(row) if isinstance(rid, str) and rid and len(rid) <= 100 else None
        rid = rid if parsed else None
        if rid in bucket and bucket[rid] != parsed:
            bucket[None] = None
        elif len(bucket) < 2:
            bucket[rid] = parsed
    outcomes = {}
    review_candidates = {}
    ambiguous_keys = 0
    for key, bucket in buckets.items():
        libraries = index[key]
        if len(libraries) != 1 or libraries[0] is None:
            ambiguous_keys += 1
            continue
        rcr, street, loc = libraries[0]
        if len(bucket) != 1 or None in bucket:
            reason = "acceslibre_ambiguous_or_invalid"
        else:
            hit = next(iter(bucket.values()))
            street2 = norm_text((hit["number"] + " " + hit["street"]).strip())
            if distance(loc, (hit["lat_hint"], hit["lng_hint"])) > 65:
                reason = "point_conflict"
            elif street != street2:
                reason = "point_concordant_address_unconfirmed"
            else:
                reason = "point_and_street_concordant_hint"
                review_candidates.setdefault(rcr, []).append((hit, loc, street))
        outcomes.setdefault(rcr, set()).add(reason)
    counts = Counter(next(iter(reasons)) if len(reasons) == 1 else "alias_outcome_conflict"
                     for reasons in outcomes.values())
    official = Counter()
    inspected = 0
    if type(review_offset) is not int or not 0 <= review_offset <= 5182:
        raise ValueError("invalid_review_offset")
    if review_limit is not None and (type(review_limit) is not int or not 1 <= review_limit <= 20):
        raise ValueError("invalid_review_limit")
    limit = review_limit if review_limit is not None else (5 if review_offset == 12 else 4)
    eligible = []
    for rcr in sorted(review_candidates):
        records = review_candidates[rcr]
        if outcomes[rcr] != {"point_and_street_concordant_hint"}:
            continue
        hit, loc, street = records[0]
        if any(other != (hit, loc, street) for other in records):
            if inspect is not None:
                official["review_alias_identity_ambiguous"] += 1
            continue
        eligible.append((rcr, hit, loc, street))
    if inspect is not None:
        for rcr, hit, loc, street in eligible[review_offset:review_offset + limit]:
            inspected += 1
            try:
                if metadata is None:
                    official.update(inspect(hit, loc, street))
                else:
                    official.update(inspect(hit, loc, street, metadata=metadata.get(rcr)))
            except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
                official["review_unavailable"] += 1
    return {"official_inspected": inspected, "official_counts": dict(official),
            "review_offset": review_offset, "review_limit": limit, "review_eligible": len(eligible),
            "rows_scanned": scanned, "matched_exact_keys": len(buckets),
            "ambiguous_bnf_keys": ambiguous_keys, "matched_rcrs": len(outcomes),
            "counts": dict(counts), "publication_ready": False, "public_writes": 0}


def corroborate_numbered_address(hit, loc, street, *, ban_fetch=None):
    """Third geographic source for exact numbered addresses; never a street centroid."""
    from ptitesondes_generic_venue_ign_corroboration import HOUSE, fetch_ign
    from ptitesondes_open_world_permanent_place_ban import exact_ban_point
    from ptitesondes_cultural_directory_geo_probe import distance
    from ptitesondes_family_national_source_preflight import norm_text
    match = re.fullmatch(r"([0-9]{1,4}(?: (?:bis|ter|quater|[a-z]))?) (.{3,120})", street)
    if not match or not HOUSE.fullmatch(match[1]):
        return "ban_numberless_not_applicable"
    number, road = match.groups()
    if norm_text(hit.get("number")) != number or norm_text(hit.get("street")) != road:
        return "ban_address_components_unconfirmed"
    facts = {"insee": hit["code_insee"], "city": hit["city"], "postcode": hit["postcode"],
             "housenumber": number, "street": road,
             "address_query": f"{number} {road} {hit['postcode']} {hit['city']}"}
    try:
        result = exact_ban_point(facts, (ban_fetch or fetch_ign)(facts))
        if result is None:
            return "ban_exact_address_unconfirmed"
        if max(distance(result, loc), distance(result, (hit["lat_hint"], hit["lng_hint"]))) > 65:
            return "ban_point_conflict"
        return "ban_third_point_concordant"
    except (OSError, ValueError, TypeError, KeyError, OverflowError, UnicodeError):
        return "ban_unavailable"


def review_geography(hit, loc, street, *, metadata=None, admin_fetch=None, ban_fetch=None):
    """Read-only geographic audit, including precise administrative failure stages."""
    from ptitesondes_open_world_permanent_place_draft import fetch_admin, administrative_identity
    from ptitesondes_family_national_source_preflight import norm_text
    counts = Counter()
    admin_fetch = admin_fetch or fetch_admin
    points = (("bnf", loc), ("acceslibre", (hit["lat_hint"], hit["lng_hint"])))
    confirmed = True
    for source, candidate in points:
        try:
            doc = admin_fetch(*candidate)
        except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
            detail = "unavailable"
        else:
            if not isinstance(doc, list) or any(not isinstance(item, dict) for item in doc):
                detail = "invalid_response"
            elif len(doc) != 1:
                detail = "no_commune" if not doc else "ambiguous_commune"
            elif doc[0].get("code") != hit["code_insee"]:
                detail = "insee_mismatch"
            elif norm_text(doc[0].get("nom")) != norm_text(hit["city"]):
                detail = "commune_name_mismatch"
            elif not isinstance(doc[0].get("codesPostaux"), list) or hit["postcode"] not in doc[0]["codesPostaux"]:
                detail = "postcode_mismatch"
            elif not administrative_identity(doc, hit["city"], hit["postcode"]):
                detail = "administrative_fields_unconfirmed"
            else:
                detail = "confirmed"
        counts[source + "_admin_" + detail] += 1
        confirmed &= detail == "confirmed"
    counts["review_admin_concordant" if confirmed else "review_admin_unconfirmed"] += 1
    if confirmed:
        counts[corroborate_numbered_address(hit, loc, street, ban_fetch=ban_fetch)] += 1
    return counts


def inspect_concordant_library(hit, loc, street, *, metadata=None, admin_fetch=None, municipal_inspect=None, directory_inspect=None, address_inspect=None):
    """Fresh administrative check plus DILA-authenticated first-party page.
    A concordant directory pair is still not a building-point proof.
    """
    from ptitesondes_open_world_permanent_place_draft import fetch_admin, administrative_identity
    from ptitesondes_cultural_acceslibre_probe import inspect_municipal
    admin_fetch = admin_fetch or fetch_admin
    municipal_inspect = municipal_inspect or inspect_municipal
    counts = Counter()
    for candidate in (loc, (hit["lat_hint"], hit["lng_hint"])):
        doc = admin_fetch(*candidate)
        if (not administrative_identity(doc, hit["city"], hit["postcode"])
                or doc[0]["code"] != hit["code_insee"]):
            counts["review_admin_unconfirmed"] += 1
            return counts
    counts["review_admin_concordant"] += 1
    if address_inspect is not None:
        counts[address_inspect(hit, loc, street)] += 1
    lead = {"nom_du_lieu": hit["name"], "commune": hit["city"],
            "code_commune": hit["code_insee"], "code_postal": hit["postcode"],
            "numero_et_libelle_voie": street, "adresse_complete": street}
    if metadata is not None:
        for key in ("youth_hint", "public_hint", "restricted_hint"):
            if metadata.get(key) is True:
                counts["bnf_" + key] += 1
        links = metadata.get("websites", [])
        if links:
            counts["bnf_website_hint_present"] += 1
            # These are hints only. inspect_municipal still authenticates
            # every candidate against the current DILA domain.
            lead["site_internet_et_autres_liens"] = links
    counts.update(municipal_inspect(lead, hit=hit))
    if (metadata is not None and not metadata.get("restricted_hint")
            and not counts.get("municipal_page_content_concordant_unverified")
            and not counts.get("municipal_listed_page_content_concordant_unverified")):
        from ptitesondes_unlisted_source_safe_recheck import same_cultural_authority
        from ptitesondes_cultural_acceslibre_probe import inspect_official
        hint = hit.get("website_hint")
        links = sorted({url for url in metadata.get("websites", [])
                        if hint and same_cultural_authority(url, hint)})
        if 1 <= len(links) <= 4:
            counts["bnf_dual_directory_authority_attempted"] += 1
            try:
                detail = (directory_inspect or inspect_official)(
                    dict(lead, site_internet_et_autres_liens=links), hit)
                counts.update({"bnf_dual_" + k: v for k, v in detail.items()})
            except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
                counts["bnf_dual_directory_unavailable"] += 1
        else:
            counts["bnf_dual_directory_authority_unconfirmed"] += 1
    return counts


def review_triple_editorial(hit, loc, street, *, metadata=None, geo_review=None, official_inspect=None):
    """Fresh triple concordance gates direct research of BnF-listed public sites.

    A unique institutional record may suggest its own website. The resulting
    content is a research signal only, not an authority or admission decision.
    """
    from ptitesondes_cultural_acceslibre_probe import inspect_official
    counts = Counter((geo_review or review_geography)(hit, loc, street, metadata=metadata))
    if counts.get("ban_third_point_concordant") != 1:
        return counts
    if not metadata or metadata.get("restricted_hint"):
        counts["triple_editorial_metadata_missing_or_restricted"] += 1
        return counts
    links = metadata.get("websites", [])
    if not 1 <= len(links) <= 4:
        counts["triple_editorial_website_missing_or_ambiguous"] += 1
        return counts
    lead = {"nom_du_lieu": hit["name"], "commune": hit["city"],
            "code_commune": hit["code_insee"], "code_postal": hit["postcode"],
            "numero_et_libelle_voie": street, "adresse_complete": street,
            "site_internet_et_autres_liens": links}
    counts["triple_editorial_attempted"] += 1
    detail = (official_inspect or inspect_official)(lead, hit)
    counts.update({"triple_editorial_" + k: v for k, v in detail.items()})
    if (detail.get("page_content_concordant_unverified") == 1
            and not any(detail.get(key) for key in ("page_access_restricted", "page_address_unconfirmed",
                        "directory_address_conflict", "page_family_service_unconfirmed",
                        "page_public_access_unconfirmed", "page_unavailable"))
            and len(links) == 1):
        counts["triple_editorial_complete_research_hint"] += 1
    return counts


def live_acceslibre(index, metadata, *, review_offset=0, geo_only=False, triple_editorial=False):
    import csv
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from ptitesondes_acceslibre_geo_hints import download, MAX_FIELD, COLUMNS
    from ptitesondes_cultural_acceslibre_probe import run_stage
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "national.csv"
        run_stage("acceslibre_download", lambda: download(path), retry=True,
                  reset=lambda: path.unlink(missing_ok=True))
        csv.field_size_limit(MAX_FIELD)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            header = stream.readline()
            stream.seek(0)
            reader = csv.DictReader(stream, delimiter=";" if ";" in header else ",", strict=True)
            fields = reader.fieldnames or []
            if not COLUMNS.issubset(fields) or len(fields) != len(set(fields)):
                raise ValueError("invalid_export_schema")
            if geo_only or triple_editorial:
                return compare_acceslibre(index, reader, inspect=review_triple_editorial if triple_editorial else review_geography, metadata=metadata,
                                           review_offset=review_offset, review_limit=20)
            return compare_acceslibre(index, reader, inspect=lambda hit, loc, street, **kw: inspect_concordant_library(
                hit, loc, street, address_inspect=corroborate_numbered_address, **kw),
                metadata=metadata, review_offset=review_offset)


def youth_directory_review(index, metadata, *, inspect=None, offset=0, numberless=False):
    """Start with explicit youth hints, not overlap with another directory."""
    if type(offset) is not int or not 0 <= offset <= 100000:
        raise ValueError("invalid_review_offset")
    groups, ambiguous = {}, set()
    for (city, postcode, name), bucket in index.items():
        if len(bucket) != 1 or bucket[0] is None:
            ambiguous.update(record[0] for record in bucket if record is not None)
            continue
        rcr, street, loc = bucket[0]
        group = groups.setdefault(rcr, {})
        group.setdefault((city, postcode, street, loc), set()).add(name)
    counts = Counter()
    eligible = []
    for rcr, group in sorted(groups.items()):
        meta = metadata.get(rcr)
        if not meta or meta.get("restricted_hint") or rcr in ambiguous or len(group) != 1:
            continue
        (city, postcode, street, loc), names = next(iter(group.items()))
        youth_names = {name for name in names if re.search(
            r"\b(?:bibliotheque|mediatheque|ludotheque)\b", name)
            and re.search(r"\b(?:jeunesse|enfants|jeune public)\b", name)}
        if not meta.get("youth_hint") and not youth_names:
            continue
        counts["explicit_youth_hint"] += 1
        if meta.get("public_hint"):
            counts["public_access_hint"] += 1
        websites = list(meta.get("websites", []))
        service_sites = meta.get("youth_service_websites", [])
        if service_sites:
            counts["youth_service_website_hint"] += 1
            # Prioritize exact service pages; preserve all existing distinct links.
            combined = list(dict.fromkeys(service_sites + websites))
            if len(combined) <= 4:
                websites = combined
                counts["youth_service_website_route"] += 1
            else:
                counts["youth_service_website_budget_exceeded"] += 1
        if len(websites) > 4:
            counts["website_missing_or_ambiguous"] += 1
            continue
        if not websites:
            counts["website_missing_municipal_route"] += 1
        library_names = {name for name in names if re.search(
            r"\b(?:bibliotheque|mediatheque|ludotheque)\b", name)}
        if not library_names:
            counts["library_identity_unconfirmed"] += 1
            continue
        numbered = bool(re.fullmatch(r"([0-9]{1,4}(?: (?:bis|ter|quater|[a-z]))?) (.{3,120})", street))
        if not numbered:
            counts["numberless_separate_route_required"] += 1
        if numbered == numberless:
            continue
        # Deterministic choice of two exact recorded aliases, never invented names.
        names_sorted = sorted(library_names, key=lambda n: (n not in youth_names, -len(n), n))
        lead = {"nom_du_lieu": names_sorted[0], "commune": city, "code_postal": postcode,
                "numero_et_libelle_voie": street, "adresse_complete": street,
                "site_internet_et_autres_liens": websites}
        if len(names_sorted) > 1:
            lead["nom_usuel_du_lieu"] = names_sorted[1]
        eligible.append((lead, loc))
    checked = 0
    if inspect is not None:
        for lead, loc in eligible[offset:offset + 4]:
            checked += 1
            try:
                counts.update(inspect(lead, loc))
            except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
                counts["review_unavailable"] += 1
    return {"unique_library_groups": len(groups), "eligible": len(eligible),
            "inspected": checked, "review_offset": offset, "counts": dict(counts),
            "publication_ready": False, "public_writes": 0}


def research_postcode_conflict(lead, loc, doc, *, ban_fetch=None, editorial_inspect=None):
    """Measure alternative official postcodes without rewriting the BnF record."""
    from ptitesondes_open_world_permanent_place_draft import administrative_identity
    if not isinstance(doc, list) or len(doc) != 1 or not isinstance(doc[0], dict):
        return {"postcode_research_admin_invalid": 1}
    codes = doc[0].get("codesPostaux")
    if (not isinstance(codes, list) or not 1 <= len(codes) <= 8
            or any(not isinstance(p, str) or not re.fullmatch(r"[0-9]{5}", p) for p in codes)
            or lead["code_postal"] in codes):
        return {"postcode_research_admin_invalid": 1}
    if not all(administrative_identity(doc, lead["commune"], p) for p in codes):
        return {"postcode_research_commune_unconfirmed": 1}
    street = lead["numero_et_libelle_voie"]
    match = re.fullmatch(r"([0-9]{1,4}(?: (?:bis|ter|quater|[a-z]))?) (.{3,120})", street)
    if not match:
        return {"postcode_research_numberless": 1}
    counts = Counter()
    matches = []
    for postcode in sorted(set(codes)):
        hit = {"city": lead["commune"], "postcode": postcode, "code_insee": doc[0]["code"],
               "number": match[1], "street": match[2], "lat_hint": loc[0], "lng_hint": loc[1]}
        reason = corroborate_numbered_address(hit, loc, street, ban_fetch=ban_fetch)
        counts["postcode_research_" + reason] += 1
        if reason == "ban_third_point_concordant":
            matches.append(hit)
    if len(matches) == 1 and not any(counts.get("postcode_research_" + reason)
            for reason in ("ban_unavailable", "ban_point_conflict")):
        counts["postcode_research_unique_address_hint"] += 1
        if editorial_inspect is not None:
            hit = dict(matches[0], name=lead["nom_du_lieu"])
            bound = dict(lead, code_postal=hit["postcode"], code_commune=hit["code_insee"],
                         adresse_complete=street)
            counts["postcode_research_editorial_attempted"] += 1
            try:
                detail = editorial_inspect(bound, hit)
                counts.update({"postcode_research_editorial_" + key: val for key, val in detail.items()})
            except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError):
                counts["postcode_research_editorial_unavailable"] += 1
    elif len(matches) > 1:
        counts["postcode_research_ambiguous"] += 1
    return counts


def inspect_youth_directory(lead, loc, *, admin_fetch=None, ban_fetch=None, official_inspect=None, municipal_inspect=None, postcode_editorial=False):
    from ptitesondes_open_world_permanent_place_draft import fetch_admin, administrative_identity
    from ptitesondes_cultural_acceslibre_probe import inspect_official
    counts = Counter()
    admin_fetch = admin_fetch or fetch_admin
    doc = admin_fetch(*loc)
    if not administrative_identity(doc, lead["commune"], lead["code_postal"]):
        counts["youth_admin_unconfirmed"] += 1
        if not isinstance(doc, list) or any(not isinstance(row, dict) for row in doc):
            reason = "invalid_response"
        elif len(doc) != 1:
            reason = "ambiguous_commune" if doc else "no_commune"
        elif not isinstance(doc[0].get("codesPostaux"), list) or lead["code_postal"] not in doc[0]["codesPostaux"]:
            reason = "postcode_mismatch"
        else:
            from ptitesondes_family_national_source_preflight import norm_text
            reason = ("commune_name_mismatch" if norm_text(doc[0].get("nom")) != norm_text(lead["commune"])
                      else "administrative_fields_unconfirmed")
        counts["youth_admin_" + reason] += 1
        if reason == "postcode_mismatch":
            def review(bound, hit):
                from ptitesondes_cultural_acceslibre_probe import inspect_municipal
                result = Counter((official_inspect or inspect_official)(bound, hit)
                                 if bound.get("site_internet_et_autres_liens") else {"website_missing": 1})
                if not result.get("page_content_concordant_unverified") and not result.get("page_access_restricted"):
                    municipal = (municipal_inspect or inspect_municipal)(bound, hit=hit)
                    result.update({"municipal_" + key: val for key, val in municipal.items()})
                return result
            counts.update(research_postcode_conflict(lead, loc, doc, ban_fetch=ban_fetch,
                          editorial_inspect=review if postcode_editorial else None))
        return counts
    code = doc[0]["code"]
    street = lead["numero_et_libelle_voie"]
    match = re.fullmatch(r"([0-9]{1,4}(?: (?:bis|ter|quater|[a-z]))?) (.{3,120})", street)
    if match is None:
        counts["numberless_separate_route_required"] += 1
        return counts
    hit = {"name": lead["nom_du_lieu"], "city": lead["commune"], "postcode": lead["code_postal"],
           "code_insee": code, "lat_hint": loc[0], "lng_hint": loc[1],
           "number": match[1], "street": match[2]}
    reason = corroborate_numbered_address(hit, loc, street, ban_fetch=ban_fetch)
    # Two sources here, not three: the duplicated argument is only a comparator.
    counts["youth_bnf_ban_concordant" if reason == "ban_third_point_concordant" else "youth_" + reason] += 1
    if reason != "ban_third_point_concordant":
        return counts
    bound_lead = dict(lead, code_commune=code)
    if bound_lead.get("site_internet_et_autres_liens"):
        detail = (official_inspect or inspect_official)(bound_lead, hit)
    else:
        detail = {"website_missing": 1}
    counts.update({"youth_editorial_" + k: v for k, v in detail.items()})
    if (not detail.get("page_content_concordant_unverified")
            and not detail.get("page_access_restricted")):
        from ptitesondes_cultural_acceslibre_probe import inspect_municipal
        result = (municipal_inspect or inspect_municipal)(bound_lead, hit=hit)
        counts.update({"youth_municipal_" + k: v for k, v in result.items()})
    return counts


def inspect_numberless_youth(lead, loc, *, admin_fetch=None, official_inspect=None, municipal_inspect=None):
    """Independent editorial research only; no street centroid or GPS approval."""
    from ptitesondes_open_world_permanent_place_draft import fetch_admin, administrative_identity
    from ptitesondes_cultural_acceslibre_probe import inspect_official, inspect_municipal
    counts = Counter()
    street = lead["numero_et_libelle_voie"]
    if re.match(r"^[0-9]", street) or not street.strip():
        return {"numberless_address_invalid": 1}
    doc = (admin_fetch or fetch_admin)(*loc)
    if not administrative_identity(doc, lead["commune"], lead["code_postal"]):
        return {"numberless_admin_unconfirmed": 1}
    counts["numberless_admin_concordant"] += 1
    bound = dict(lead, code_commune=doc[0]["code"])
    hit = {"name": lead["nom_du_lieu"], "city": lead["commune"], "postcode": lead["code_postal"],
           "code_insee": doc[0]["code"], "number": "", "street": street,
           "lat_hint": loc[0], "lng_hint": loc[1]}
    detail = ((official_inspect or inspect_official)(bound, hit)
              if bound.get("site_internet_et_autres_liens") else {"website_missing": 1})
    counts.update({"numberless_editorial_" + k: v for k, v in detail.items()})
    if not detail.get("page_content_concordant_unverified") and not detail.get("page_access_restricted"):
        result = (municipal_inspect or inspect_municipal)(bound, hit=hit)
        counts.update({"numberless_municipal_" + k: v for k, v in result.items()})
    return counts


def live_comparison(raw, *, review_offset=0, geo_only=False, triple_editorial=False):
    from ptitesondes_cultural_acceslibre_probe import candidates, collect_research_sample
    index = library_index(raw)
    samples = []
    for start in (() if geo_only or triple_editorial else (1, 37)):
        leads, sample = collect_research_sample(
            collect=lambda **kwargs: candidates(start_page=start, **kwargs))
        samples.append({"sample_start_page": start, **sample, **compare_cultural(leads, index)})
    return {"samples": samples, "acceslibre": live_acceslibre(index, library_metadata(raw), review_offset=review_offset, geo_only=geo_only, triple_editorial=triple_editorial),
            "publication_ready": False, "public_writes": 0}


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--review-offset', type=int, default=0)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--geo-only', action='store_true')
    modes.add_argument('--triple-editorial', action='store_true')
    modes.add_argument('--youth-directory', action='store_true')
    modes.add_argument('--numberless-youth', action='store_true')
    args = parser.parse_args(argv)
    raw = fetch_export()
    print(json.dumps(inspect_schema(raw), sort_keys=True))
    if args.youth_directory or args.numberless_youth:
        print(json.dumps(youth_directory_review(library_index(raw), library_metadata(raw),
              inspect=inspect_numberless_youth if args.numberless_youth else
                      lambda lead, loc: inspect_youth_directory(lead, loc, postcode_editorial=True),
              offset=args.review_offset, numberless=args.numberless_youth), sort_keys=True))
        return
    print(json.dumps(live_comparison(raw, review_offset=args.review_offset,
                                     geo_only=args.geo_only,
                                     triple_editorial=args.triple_editorial), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, SyntaxError, OverflowError, UnicodeError):
        print("::error::CCFr official export or XML schema unavailable")
        raise SystemExit(1) from None
