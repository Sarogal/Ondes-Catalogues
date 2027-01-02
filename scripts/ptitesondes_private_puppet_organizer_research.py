"""Private second-source corroboration of explicitly advertised organizer roles.

A municipal link is a research lead, not authorization or proof of the
organizer's legal identity. No admission, scheduled requests or public writes.
"""
from collections import Counter
from datetime import date
from time import monotonic
from urllib.parse import urlsplit

from proof import norm
from ptitesondes_private_puppet_memory import _previous_index, MAX_CLAIMS
from ptitesondes_private_puppet_qualification_memory import (
    _index, qualification_hold_reason, STRUCTURED, IDENTITY_FIELDS,
)
from ptitesondes_immersive_period_memory import _day, REF
from ptitesondes_dynamic_municipal_source_links import _safe_url, _VisiblePageLinks
from ptitesondes_dila_municipal_domains import (
    approved_municipal_page_host, municipal_site_hosts,
)
from ptitesondes_private_puppet_sessions import _structured_programme_screen

SCHEMA = "ptitesondes.private_puppet_organizer_research.v1"
FLAGS = {"organizer_verified": False, "location_verified": False,
         "schedule_verified": False, "rights_reviewed": False,
         "publication_ready": False, "publisher_connected": False, "public_writes": 0}
MAX_BATCH = 3
MAX_TIME = 180


def _separate_hosts(a, b):
    a, b = (urlsplit(u).hostname.removeprefix("www.") for u in (a, b))
    return not (a == b or a.endswith("." + b) or b.endswith("." + a))


def build_organizer_plan(start_memory, qualification_memory, today):
    if type(today) is not date:
        raise ValueError("invalid_private_puppet_organizer_day")
    starts = _previous_index(start_memory, today)
    qualifications = _index(qualification_memory, today)
    candidates, held = [], Counter()
    for ident, start in sorted(starts.items()):
        if _day(start["start"]["date"]) < today:
            held["expired"] += 1
            continue
        row = qualifications.get(ident)
        reason = qualification_hold_reason(row) if row else "qualification_missing"
        if reason:
            held[reason] += 1
            continue
        complete = [obs for obs in row["observations"] if obs["status"] == STRUCTURED
                    and all(type(obs[k]) is str and norm(obs[k]) for k in IDENTITY_FIELDS)]
        if not complete:
            held["organizer_venue_city_not_observed_together"] += 1
            continue
        source = row["source_url"]
        linked = [obs for obs in complete if _safe_url(source)
                  and _safe_url(obs["municipal_url"])
                  and _separate_hosts(source, obs["municipal_url"])]
        urls = {obs["municipal_url"] for obs in linked}
        if len(urls) != 1:
            held["independent_municipal_reference_missing_or_ambiguous"] += 1
            continue
        obs = linked[0]
        candidates.append({"id": ident, "source_url": source,
                           "municipal_url": obs["municipal_url"],
                           "title_hint": row["title_hint"], "start": row["start"],
                           **{key: obs[key] for key in IDENTITY_FIELDS}})
    for ident, row in qualifications.items():
        if ident not in starts and _day(row["start"]["date"]) >= today:
            held[qualification_hold_reason(row) or "positive_start_missing"] += 1
    return candidates, {"puppet_organizer_research_candidates": len(candidates),
                        "puppet_organizer_research_held": dict(sorted(held.items()))}


def _inspect(candidate, directory_fetch, municipal_read, cache):
    city, url, source = (candidate[k] for k in ("city_claim", "municipal_url", "source_url"))
    try:
        if city not in cache["directory"]:
            cache["directory"][city] = directory_fetch(city)
        directory = cache["directory"][city]
        if (not municipal_site_hosts(city, directory)
                or not approved_municipal_page_host(url, city, directory)):
            return "municipal_authority_missing_or_ambiguous", None
        if approved_municipal_page_host(source, city, directory):
            return "same_municipal_source", None
        key = (city, url)
        if key not in cache["pages"]:
            cache["pages"][key] = municipal_read(url, city, directory)
        final, html = cache["pages"][key]
        if (not _safe_url(final) or not approved_municipal_page_host(final, city, directory)
                or not _separate_hosts(source, final)):
            return "municipal_redirect_untrusted_or_not_separate", None
        links = _VisiblePageLinks()
        links.feed(html)
        links.close()
        if not any(_safe_url(link, base=final) == source for link in links.links):
            return "original_source_link_missing", None
        kept, screen = _structured_programme_screen(
            html, candidate["title_hint"], [candidate["start"]])
        if not kept:
            return "municipal_adverse_status_requires_review", None
        match = screen["private_session_claims"][0]
        if match["status"] == "same_page_structured_identity_ambiguous":
            return "municipal_exact_session_identity_conflict", None
        if match["status"] != STRUCTURED:
            return "municipal_exact_session_missing_or_ambiguous", None
        if any(type(match[k]) is str and norm(match[k]) != norm(candidate[k])
               for k in IDENTITY_FIELDS):
            return "municipal_explicit_identity_conflict", None
        if not all(type(match[k]) is str for k in IDENTITY_FIELDS):
            return "municipal_explicit_role_or_identity_not_matched", None
        return "municipal_organizer_claim_corroborated_private", {
            "municipal_url": final, "source_url": source,
            "title_hint": candidate["title_hint"], "start": candidate["start"],
            **{k: match[k] for k in IDENTITY_FIELDS},
        }
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        return "provider_unavailable_or_invalid", None


def research_batch(start_memory, qualification_memory, previous, today, *,
                   directory_fetch, municipal_read, limit=2, time_budget=120, clock=monotonic, deferred_claim_ids=()):
    """Bounded private caller-controlled research; rotate old and new claims."""
    if (type(limit) is not int or not 1 <= limit <= MAX_BATCH
            or type(time_budget) is not int or not 1 <= time_budget <= MAX_TIME
            or not all(callable(f) for f in (directory_fetch, municipal_read, clock))):
        raise ValueError("invalid_private_puppet_organizer_batch")
    candidates, counts = build_organizer_plan(start_memory, qualification_memory, today)
    if previous is None:
        previous = {"schema": SCHEMA, "sequence": 0, "attempts": {}}
    if (type(previous) is not dict or set(previous) != {"schema", "sequence", "attempts"}
            or previous["schema"] != SCHEMA or type(previous["sequence"]) is not int
            or previous["sequence"] < 0 or type(previous["attempts"]) is not dict
            or len(previous["attempts"]) > MAX_CLAIMS
            or any(type(k) is not str or not REF.fullmatch(k) or type(v) is not int
                   or not 1 <= v <= previous["sequence"] for k, v in previous["attempts"].items())):
        raise ValueError("invalid_private_puppet_organizer_cursor")
    indexed = {row["id"]: row for row in candidates}
    if (type(deferred_claim_ids) not in (tuple, list, set, frozenset)
            or any(type(k) is not str or k not in indexed for k in deferred_claim_ids)):
        raise ValueError("invalid_private_puppet_organizer_deferred_claims")
    deferred = set(deferred_claim_ids)
    attempts = {k: v for k, v in previous["attempts"].items() if k in indexed}
    new = sorted(set(indexed) - set(attempts) - deferred)
    retry = sorted(set(attempts) - deferred, key=lambda k: (attempts[k], k))
    seq, started, outage = previous["sequence"], clock(), 0
    results, statuses = [], Counter()
    cache = {"directory": {}, "pages": {}}
    stop = "batch_complete"
    for i in range(limit):
        if not (new or retry):
            break
        if clock() - started >= time_budget:
            stop = "time_budget"
            break
        if outage >= 2:
            stop = "provider_outage"
            break
        first, second = (retry, new) if seq % 2 == 0 else (new, retry)
        ident = (first or second).pop(0)
        status, evidence = _inspect(indexed[ident], directory_fetch, municipal_read, cache)
        outage = outage + 1 if status == "provider_unavailable_or_invalid" else 0
        seq += 1
        attempts[ident] = seq
        statuses[status] += 1
        results.append({"claim_id": ident, "day": today.isoformat(), "status": status,
                        "private_organizer_corroboration": evidence, **FLAGS})
    return {"schema": SCHEMA, "sequence": seq, "attempts": attempts}, {
        "schema": SCHEMA, "private_results": results,
        "summary": {**counts, "puppet_organizer_claims_attempted": len(results),
                    "statuses": dict(sorted(statuses.items())), "stop_reason": stop, **FLAGS},
        **FLAGS}


def run_live_private_batch(start_memory, qualification_memory, previous, today, **kwargs):
    from ptitesondes_dila_municipal_domains import fetch_dila
    from ptitesondes_unlisted_source_safe_recheck import read_municipal_https
    return research_batch(start_memory, qualification_memory, previous, today,
                          directory_fetch=fetch_dila, municipal_read=read_municipal_https, **kwargs)
