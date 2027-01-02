"""Bounded private farm research from validated DATAtourisme memory.

No automatic scheduling or persistence here. A caller owns the private cursor
and may use the existing safe network adapters via run_live_private_batch.
No public output is written, even on a successful qualification.
"""
from collections import Counter
from datetime import date
import re
from time import monotonic

from ptitesondes_datatourisme_family_place_discovery import FLAGS
from ptitesondes_datatourisme_place_research_handoff import preview_handoff, _identity
from ptitesondes_delegated_source_authority import _same_host, _url_host
from ptitesondes_family_national_source_preflight import norm_text
from ptitesondes_independent_venue_site_proof import _osm_website_host
from ptitesondes_open_world_permanent_place_evidence import (
    private_teaching_farm_location, _mapped_farm_visit_hint,
)
from ptitesondes_private_teaching_farm_evidence import qualify_private_teaching_farm

SCHEMA = "ptitesondes.private_teaching_farm_rotation.v1"
MAX_BATCH = 6
MAX_RECORDS = 4000
MAX_TIME = 300
OUTAGE_LIMIT = 2


def _inspect(row, source, today, osm_fetch, page_read, admin_fetch):
    city, name = row["city"], row["venue"]
    try:
        osm = osm_fetch(city, name)
        if (not isinstance(osm, dict) or osm.get("remark")
                or not isinstance(osm.get("elements"), list)
                or len(osm["elements"]) >= 120):
            return "map_unavailable", None
        matches = [obj for obj in osm["elements"] if isinstance(obj, dict)
                   and isinstance(obj.get("tags"), dict)
                   and norm_text(obj["tags"].get("name")) == norm_text(name)
                   and norm_text(obj["tags"].get("addr:city")) in ("", norm_text(city))]
        if len(matches) != 1:
            return "map_identity_missing_or_ambiguous", None
        obj = matches[0]
        tags = obj["tags"]
        if (obj.get("type") != "node" or not _mapped_farm_visit_hint(tags)
                or norm_text(tags.get("addr:city")) != norm_text(city)):
            return "map_requires_other_proof", None
        postcode = tags.get("addr:postcode")
        if not isinstance(postcode, str) or not re.fullmatch(r"[0-9]{5}", postcode):
            return "map_postcode_missing", None
        if row["historical_address_unverified"]["postal_code"] not in (None, postcode):
            return "postal_evidence_conflict", None
        sites = [tags[k] for k in ("website", "contact:website") if k in tags]
        hosts = [_osm_website_host(s) for s in sites]
        if not hosts or any(h is None or not _same_host(h, hosts[0]) for h in hosts):
            return "map_website_missing_or_conflicting", None
        urls = list(dict.fromkeys(u for u in sites if isinstance(u, str)
                                  and _url_host(u) and _same_host(_url_host(u), hosts[0])))
        if not urls:
            return "official_page_missing", None
        unavailable = False
        for url in urls[:2]:
            try:
                html = page_read(url)
                location = private_teaching_farm_location(city, name, postcode, url, html, osm)
                if location is None:
                    continue
                admin = admin_fetch(location["lat"], location["lng"])
                proof = qualify_private_teaching_farm(
                    city, name, postcode, source["insee_hint"], url, html, osm, admin, today)
                if proof is not None:
                    return "private_evidence_found", proof
            except (OSError, ValueError, TypeError, UnicodeError):
                unavailable = True
        return ("provider_unavailable" if unavailable else "claims_unconfirmed"), None
    except (OSError, ValueError, TypeError, KeyError, OverflowError, UnicodeError):
        return "provider_unavailable", None


def research_batch(memory, public_places, previous, today, *, osm_fetch, page_read,
                   admin_fetch, limit=3, time_budget=180, clock=monotonic):
    """Run a bounded batch with explicit provider interfaces; never mutate inputs."""
    if (type(today) is not date or type(limit) is not int or not 1 <= limit <= MAX_BATCH
            or type(time_budget) is not int or not 1 <= time_budget <= MAX_TIME
            or not all(callable(f) for f in (osm_fetch, page_read, admin_fetch, clock))):
        raise ValueError("invalid_private_farm_batch")
    if previous is None:
        previous = {"schema": SCHEMA, "sequence": 0, "attempts": {}}
    if (not isinstance(previous, dict) or set(previous) != {"schema", "sequence", "attempts"}
            or previous["schema"] != SCHEMA or type(previous["sequence"]) is not int
            or previous["sequence"] < 0 or not isinstance(previous["attempts"], dict)
            or len(previous["attempts"]) > MAX_RECORDS
            or any(not isinstance(k, str) or not re.fullmatch(r"[0-9a-f]{64}", k)
                   or type(v) is not int or not 1 <= v <= previous["sequence"]
                   for k, v in previous["attempts"].items())):
        raise ValueError("invalid_private_farm_cursor")
    handoff = preview_handoff(memory, public_places)
    candidates = {}
    for row in handoff["research_input_preview"]["records"]:
        key = _identity(row["city"], row["venue"])
        source = handoff["source_provenance"][key]
        fingerprint = source["source_fingerprint"]
        if fingerprint in candidates:
            raise ValueError("duplicate_private_farm_fingerprint")
        candidates[fingerprint] = (row, source)
    attempts = {k: v for k, v in previous["attempts"].items() if k in candidates}
    # Alternate old and new work so a continuing influx cannot starve retries.
    fresh = sorted(set(candidates) - set(attempts))
    retry = sorted(attempts, key=lambda k: (attempts[k], k))
    selected = []
    for i in range(limit):
        first, second = ((retry, fresh) if (previous["sequence"] + i) % 2 == 0
                         else (fresh, retry))
        if not (first or second):
            break
        selected.append((first or second).pop(0))
    started, seq, outage = clock(), previous["sequence"], 0
    results, counts = [], Counter()
    reason = "batch_complete"
    for fingerprint in selected:
        if clock() - started >= time_budget:
            reason = "time_budget"
            break
        if outage >= OUTAGE_LIMIT:
            reason = "provider_outage"
            break
        row, provenance = candidates[fingerprint]
        status, evidence = _inspect(row, provenance, today, osm_fetch, page_read, admin_fetch)
        outage = outage + 1 if status in ("provider_unavailable", "map_unavailable") else 0
        seq += 1
        attempts[fingerprint] = seq
        counts[status] += 1
        results.append({"city": row["city"], "venue": row["venue"],
                        "source_provenance": provenance, "observed_at": today.isoformat(),
                        "status": status, "evidence": evidence, **FLAGS})
    return {"schema": SCHEMA, "sequence": seq, "attempts": attempts}, {
        "schema": SCHEMA, "results": results,
        "summary": {"eligible_candidates": len(candidates), "attempted": len(results),
                    "statuses": dict(sorted(counts.items())), "stop_reason": reason, **FLAGS},
        **FLAGS}


def run_live_private_batch(memory, public_places, previous, today, **kwargs):
    """Explicit adapter only: no production schedule or implicit execution."""
    from ptitesondes_open_world_permanent_place_research import fetch_named
    from ptitesondes_unlisted_source_safe_recheck import read_unknown_https
    from ptitesondes_open_world_permanent_place_draft import fetch_admin
    return research_batch(memory, public_places, previous, today,
                          osm_fetch=fetch_named, page_read=read_unknown_https,
                          admin_fetch=fetch_admin, **kwargs)
