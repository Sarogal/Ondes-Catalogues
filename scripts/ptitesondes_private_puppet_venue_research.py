"""Private independent venue research from puppet start/qualification memories.

No OpenAgenda UID, source-centre or pre-registered venue is required. A
same-page venue claim is only a search key. DILA + a municipal place page +
exact IGN/BAN address can independently locate the *place*, not the show.
The caller explicitly chooses whether to run network research; no publication.
"""
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from time import monotonic

from proof import norm
from ptitesondes_private_puppet_memory import _previous_index, MAX_CLAIMS
from ptitesondes_private_puppet_qualification_memory import (
    _index, qualification_hold_reason, STRUCTURED,
)
from ptitesondes_immersive_period_memory import _day, REF
from ptitesondes_dila_municipal_domains import approved_municipal_page_host, municipal_site_hosts
from ptitesondes_dynamic_municipal_source_links import _safe_url
from ptitesondes_shared_venue_location_evidence import (
    mint_private_location_proof, location_from_proof,
)

SCHEMA = "ptitesondes.private_puppet_venue_research.v1"
MAX_BATCH = 3
MAX_TIME = 180
MAX_OSM_ELEMENTS = 100
FLAGS = {"event_location_verified": False, "organizer_verified": False,
         "schedule_verified": False, "rights_reviewed": False,
         "publication_ready": False, "publisher_connected": False, "public_writes": 0}


def _group_key(city, venue):
    return sha256(json.dumps([norm(city), norm(venue)], ensure_ascii=False).encode()).hexdigest()


def _named_pair(obs):
    city, venue = obs["city_claim"], obs["venue_claim"]
    if (obs["status"] != STRUCTURED
            or any(type(s) is not str or not 2 <= len(s) <= 180 or not norm(s)
                   for s in (city, venue))
            or norm(city) == norm(venue)):
        return None
    return city, venue


def build_venue_plan(start_memory, qualification_memory, today):
    """Validate both memories; do not generate tasks from holds or split evidence."""
    if type(today) is not date:
        raise ValueError("invalid_private_puppet_venue_day")
    starts = _previous_index(start_memory, today)
    qualifications = _index(qualification_memory, today)
    groups, held = {}, Counter()
    for ident, start in sorted(starts.items()):
        if _day(start["start"]["date"]) < today:
            held["expired"] += 1
            continue
        row = qualifications.get(ident)
        if row is None:
            held["qualification_missing"] += 1
            continue
        reason = qualification_hold_reason(row)
        if reason is not None:
            held[reason] += 1
            continue
        complete = [(obs, pair) for obs in row["observations"]
                    if (pair := _named_pair(obs)) is not None]
        if not complete:
            held["named_venue_and_city_not_observed_together"] += 1
            continue
        # The validated identity key binds source, title and exact start.
        # The hold check above has already rejected contradiction across
        # structured variants; never borrow a missing field from another row.
        city, venue = complete[0][1]
        key = _group_key(city, venue)
        group = groups.setdefault(key, {"id": key, "city": city, "venue": venue,
                                        "claim_ids": [], "municipal_urls": []})
        group["claim_ids"].append(ident)
        for obs, _ in complete:
            url = obs["municipal_url"]
            if url is not None and url != row["source_url"] and url not in group["municipal_urls"]:
                group["municipal_urls"].append(url)
    # A hold-only observation has no matching positive start; record it
    # without creating a geographic candidate.
    for ident, row in qualifications.items():
        if ident not in starts and _day(row["start"]["date"]) >= today:
            held[qualification_hold_reason(row) or "positive_start_missing"] += 1
    result = []
    for key in sorted(groups):
        group = groups[key]
        group["municipal_urls"].sort()
        group["claim_ids"].sort()
        result.append(group)
    return result, {"puppet_venue_research_groups": len(result),
                    "puppet_venue_research_start_claims": sum(len(g["claim_ids"]) for g in result),
                    "puppet_venue_research_held": dict(sorted(held.items()))}


def _osm_municipal_url(osm, group, directory):
    """Use only the website link of a unique exact named map object as a lead."""
    if (type(osm) is not dict or osm.get("remark") or type(osm.get("elements")) is not list
            or len(osm["elements"]) >= MAX_OSM_ELEMENTS):
        return None, "map_unavailable_or_incomplete"
    matches = []
    for obj in osm["elements"]:
        if type(obj) is not dict or type(obj.get("tags")) is not dict:
            continue
        tags = obj["tags"]
        if type(tags.get("name")) is str and norm(tags["name"]) == norm(group["venue"]):
            town = norm(tags["addr:city"]) if type(tags.get("addr:city")) is str else ""
            if not town or town == norm(group["city"]):
                matches.append(obj)
    if len(matches) != 1:
        return None, "map_identity_missing_or_ambiguous"
    obj = matches[0]
    tags = obj["tags"]
    if (obj.get("type") not in ("node", "way", "relation")
            or type(obj.get("id")) is not int or obj["id"] <= 0
            or norm(tags.get("addr:city")) != norm(group["city"])
            or tags.get("disused") == "yes" or tags.get("abandoned") == "yes"):
        return None, "map_identity_missing_or_ambiguous"
    urls = {v for k in ("website", "contact:website")
            if type(v := tags.get(k)) is str and _safe_url(v)
            and approved_municipal_page_host(v, group["city"], directory)}
    if len(urls) != 1:
        return None, "municipal_venue_page_not_uniquely_linked"
    return next(iter(urls)), None


def _inspect(group, today, directory_fetch, municipal_read, ign_fetch, osm_fetch):
    city, venue = group["city"], group["venue"]
    try:
        directory = directory_fetch(city)
        if not municipal_site_hosts(city, directory):
            return "municipal_authority_missing_or_ambiguous", None
        candidates = [url for url in group["municipal_urls"] if _safe_url(url)
                      and approved_municipal_page_host(url, city, directory)]
        # Never choose arbitrarily between several potentially different pages.
        sources = candidates if len(candidates) == 1 else []
        proofs = []
        attempted = set()

        def read_proof(url):
            if url in attempted:
                return
            attempted.add(url)
            final, html = municipal_read(url, city, directory)
            if (not _safe_url(final)
                    or not approved_municipal_page_host(final, city, directory)):
                return
            proof = mint_private_location_proof(
                {"city": city, "venue": venue}, directory, final, html, ign_fetch, today)
            if proof is not None:
                evidence = location_from_proof(proof, city, venue, today)
                if evidence is not None:
                    proofs.append(evidence)

        for url in sources:
            read_proof(url)
        # No successful municipal proof: discover an independently listed named
        # OSM object and use its municipal website link only as a new lead.
        # Its coordinates are NEVER used for event geo.
        if not proofs:
            url, status = _osm_municipal_url(osm_fetch(city, venue), group, directory)
            if url is None:
                return status, None
            read_proof(url)
        if not proofs:
            return "municipal_address_or_ban_unconfirmed", None
        return "independent_named_venue_address_located", proofs[0]
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        return "provider_unavailable_or_invalid", None


def research_batch(start_memory, qualification_memory, previous, today, *,
                   directory_fetch, municipal_read, ign_fetch, osm_fetch,
                   limit=2, time_budget=120, clock=monotonic, deferred_group_ids=()):
    """Bounded, opt-in private research using the existing authenticated readers.

    Rebuild the plan from memories on every invocation, not a stale queue.
    Results are diagnostic only and never grant event admission. The caller
    owns private persistence; no network calls are made for held claims.
    """
    if (type(limit) is not int or not 1 <= limit <= MAX_BATCH
            or type(time_budget) is not int or not 1 <= time_budget <= MAX_TIME
            or not all(callable(f) for f in (directory_fetch, municipal_read, ign_fetch, osm_fetch, clock))):
        raise ValueError("invalid_private_puppet_venue_batch")
    groups, counts = build_venue_plan(start_memory, qualification_memory, today)
    if previous is None:
        previous = {"schema": SCHEMA, "sequence": 0, "attempts": {}}
    if (type(previous) is not dict or set(previous) != {"schema", "sequence", "attempts"}
            or previous["schema"] != SCHEMA or type(previous["sequence"]) is not int
            or previous["sequence"] < 0 or type(previous["attempts"]) is not dict
            or len(previous["attempts"]) > MAX_CLAIMS
            or any(type(k) is not str or not REF.fullmatch(k) or type(v) is not int
                   or not 1 <= v <= previous["sequence"] for k, v in previous["attempts"].items())):
        raise ValueError("invalid_private_puppet_venue_cursor")
    indexed = {group["id"]: group for group in groups}
    if (type(deferred_group_ids) not in (tuple, list, set, frozenset)
            or any(type(key) is not str or key not in indexed for key in deferred_group_ids)):
        raise ValueError("invalid_private_puppet_venue_deferred_groups")
    deferred = set(deferred_group_ids)
    attempts = {k: v for k, v in previous["attempts"].items() if k in indexed}
    new = sorted(set(indexed) - set(attempts) - deferred)
    retry = sorted(set(attempts) - deferred, key=lambda k: (attempts[k], k))
    selected = []
    for i in range(limit):
        first, second = ((retry, new) if (previous["sequence"] + i) % 2 == 0 else (new, retry))
        if not (first or second):
            break
        selected.append((first or second).pop(0))
    seq, started, outage = previous["sequence"], clock(), 0
    results, statuses = [], Counter()
    stop = "batch_complete"
    for key in selected:
        if clock() - started >= time_budget:
            stop = "time_budget"
            break
        if outage >= 2:
            stop = "provider_outage"
            break
        group = indexed[key]
        status, evidence = _inspect(group, today, directory_fetch, municipal_read, ign_fetch, osm_fetch)
        outage = outage + 1 if status in ("provider_unavailable_or_invalid",
                                        "map_unavailable_or_incomplete") else 0
        seq += 1
        attempts[key] = seq
        statuses[status] += 1
        results.append({"group_id": key, "city": group["city"], "venue": group["venue"],
                        "claim_ids": list(group["claim_ids"]), "day": today.isoformat(),
                        "status": status, "private_named_venue_evidence": evidence, **FLAGS})
    return {"schema": SCHEMA, "sequence": seq, "attempts": attempts}, {
        "schema": SCHEMA, "private_results": results,
        "summary": {**counts, "puppet_venue_groups_attempted": len(results),
                    "statuses": dict(sorted(statuses.items())), "stop_reason": stop,
                    "puppet_venue_groups_deferred": len(deferred), **FLAGS}, **FLAGS}


def run_live_private_batch(start_memory, qualification_memory, previous, today, **kwargs):
    """Explicit live adapter, not a scheduled workflow or publisher."""
    from ptitesondes_dila_municipal_domains import fetch_dila
    from ptitesondes_unlisted_source_safe_recheck import read_municipal_https
    from ptitesondes_generic_venue_ign_corroboration import fetch_ign
    from ptitesondes_open_world_permanent_place_research import fetch_named
    return research_batch(start_memory, qualification_memory, previous, today,
                          directory_fetch=fetch_dila, municipal_read=read_municipal_https,
                          ign_fetch=fetch_ign, osm_fetch=fetch_named, **kwargs)
