#!/usr/bin/env python3
"""Read-only, safe HTTPS evidence probe of previously UNKNOWN Concert sources.

The private intake queue is NOT an authority manifest. This probe fetches a
small rotating sample to distinguish reachable first-party pages from broken
leads. It NEVER registers hosts, signs events or writes public catalogue data.

Security: resolve all A/AAAA records, reject any non-global address, pin the
connection to one validated IP, keep TLS hostname/SNI validation, follow ZERO
redirects, and check robots.txt on that same pinned connection.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
import tempfile
from time import time
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from ondes_robots_policy import (
    parse_policy, excluded_source, PacedPolicy, MAX_INTERVAL_SECONDS,
    MAX_INLINE_WAIT_SECONDS,
)
from zoneinfo import ZoneInfo

import discover
import source_admission_intake as intake
import tour_itinerary_evidence
import organizer_visible_itinerary as itinerary

SCHEMA = "grossesondes.concert.source-evidence-probe.v1"
MAX_BYTES = 400_000
REGISTERED_VENUE_HTML_BYTES = 1_200_000
AGENT = discover.AGENT
# Same restricted IPv6 transition policy as Festivals' dns_pinned_https:
# IPv6 addresses embedding an arbitrary IPv4 target must never enable SSRF.
EMBEDDED_IPV4_NETWORKS = tuple(ipaddress.ip_network(prefix) for prefix in (
    "64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32",
))


FETCH_HOLD_CODES = frozenset({
    "unsafe_origin", "unsafe_dns", "transport_unavailable", "robots_denied", "robots_delay_deferred",
    "http_redirect", "http_rate_limit", "http_access_denied", "http_other_status",
    "response_over_cap", "page_missing", "network_error", "unclassified_fetch_hold",
})


class FetchHeld(ValueError):
    """Fixed diagnostic code and bounded cadence hint; still fail-closed."""
    def __init__(self, code, message, *, retry_after_seconds=None):
        super().__init__(message)
        self.code = code if code in FETCH_HOLD_CODES else "unclassified_fetch_hold"
        self.retry_after_seconds = (
            retry_after_seconds if self.code == "robots_delay_deferred"
            and type(retry_after_seconds) is int
            and 1 <= retry_after_seconds <= MAX_INTERVAL_SECONDS else None
        )


def public_ip_addresses(host):
    """Fail closed for ALL DNS answers, including IPv4-mapped/NAT64 IPs."""
    if intake.valid_https("https://" + str(host) + "/") != host:
        raise FetchHeld("unsafe_dns", "Untrusted DNS hostname")
    infos = socket.getaddrinfo(
        host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    if not infos or len(infos) > 32:
        raise FetchHeld("unsafe_dns", "DNS origin has unsafe or missing address")
    ips = []
    for family, socktype, protocol, _canonical, address in infos:
        if family not in (socket.AF_INET, socket.AF_INET6) or socktype != socket.SOCK_STREAM:
            raise FetchHeld("unsafe_dns", "Unexpected DNS family")
        ip = ipaddress.ip_address(address[0])
        if (not ip.is_global or ip.is_reserved or ip.is_multicast
                or getattr(ip, "ipv4_mapped", None) is not None
                or (ip.version == 6 and any(
                    ip in prefix for prefix in EMBEDDED_IPV4_NETWORKS))):
            raise FetchHeld("unsafe_dns", "DNS origin has unsafe or missing address")
        exact = str(ip)
        if exact not in ips:
            ips.append(exact)
    # Hosted CI runners often have no routable IPv6. Both families have
    # already passed global-address validation; try IPv4 first while keeping
    # deterministic, DNS-pinned TLS checks for every request.
    return sorted(ips, key=lambda raw: (
        ipaddress.ip_address(raw).version != 4, raw))


class PinnedHTTPS(http.client.HTTPSConnection):
    """TLS name stays 'host' while TCP connects only to the audited address."""
    def __init__(self, host, ip, timeout=8):
        super().__init__(host, port=443, timeout=timeout,
                         context=ssl.create_default_context())
        self.pinned_ip = ip

    def connect(self):
        self.sock = socket.create_connection(
            (self.pinned_ip, 443), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


def checked_uri(url, host):
    if intake.valid_https(url) != host:
        raise FetchHeld("unsafe_origin", "Untrusted HTTPS host or URI")
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.username or parts.password or parts.port
            or parts.fragment or not parts.path.startswith("/")
            or "\r" in url or "\n" in url):
        raise FetchHeld("unsafe_origin", "Invalid first-party URI")
    return parts.path + (("?" + parts.query) if parts.query else "")


def request_pinned(url, host, ip, cap=MAX_BYTES):
    path = checked_uri(url, host)
    connection = PinnedHTTPS(host, ip, timeout=8)
    try:
        connection.request("GET", path, headers={
            "User-Agent": AGENT, "Accept": "text/html,application/ld+json,*/*",
            "Accept-Encoding": "identity", "Connection": "close",
        })
        response = connection.getresponse()
        # No redirects of any kind, including to apparently trusted hosts.
        if response.status not in (200, 404):
            code = ("http_redirect" if 300 <= response.status < 400 else
                    "http_rate_limit" if response.status == 429 else
                    "http_access_denied" if response.status in (401, 403) else
                    "http_other_status")
            raise FetchHeld(code, "Source returned non-success HTTP status")
        data = response.read(cap + 1)
        if len(data) > cap:
            raise FetchHeld("response_over_cap", "Source response over cap")
        return response.status, data.decode("utf-8", errors="replace")
    finally:
        connection.close()


ROBOTS_CACHE_TTL_SECONDS = 24 * 60 * 60
ROBOTS_CACHE_MAX_ORIGINS = 64
ROBOTS_RESPONSE_CAP = 120_000


class CadenceCache(dict):
    """Private, opt-in cache for the serialized unknown-source probe only.

    Persist robots text, not a grant or DNS result. Reparse on restoration,
    resolve every current DNS answer and require the original pinned IP to
    remain present. No other workflow is coordinated by this cache.
    """
    def __init__(self, previous=None, *, clock=time):
        super().__init__()
        self.clock = clock
        self.snapshots = {}
        self.restored = 0
        self.restored_hosts = set()
        if (isinstance(previous, dict) and previous.get("schema") == SCHEMA
                and previous.get("automaticTrustGranted") is False
                and previous.get("publicationAllowed") is False):
            records = previous.get("robotsCadenceCache", [])
            if isinstance(records, list) and len(records) <= ROBOTS_CACHE_MAX_ORIGINS:
                for record in records:
                    if self.valid_record(record):
                        self.snapshots[record["host"]] = {k: record[k] for k in (
                            "host", "ip", "agent", "body", "fetchedEpoch",
                            "lastCompletedEpoch")}

    def valid_record(self, record):
        if not isinstance(record, dict):
            return False
        host, ip, body, fetched, completed = (
            record.get(k) for k in (
                "host", "ip", "body", "fetchedEpoch", "lastCompletedEpoch"))
        now = self.clock()
        if (not isinstance(host, str)
                or intake.valid_https("https://" + host + "/") != host
                or excluded_source("https://" + host + "/")
                or record.get("agent") != AGENT
                or not isinstance(ip, str) or len(ip) > 45
                or not isinstance(body, str) or len(body) > ROBOTS_RESPONSE_CAP
                or type(fetched) not in (int, float)
                or type(completed) not in (int, float)
                or not 0 < fetched <= completed <= now
                or now - fetched >= ROBOTS_CACHE_TTL_SECONDS):
            return False
        try:
            if len(body.encode("utf-8")) > ROBOTS_RESPONSE_CAP:
                return False
            if str(ipaddress.ip_address(ip)) != ip:
                return False
        except (ValueError, UnicodeError):
            return False
        return True

    def restore(self, host, ips):
        record = self.snapshots.get(host)
        if (not self.valid_record(record) or record["ip"] not in ips
                or self.clock() - record["fetchedEpoch"] >=
                    ROBOTS_CACHE_TTL_SECONDS - MAX_INLINE_WAIT_SECONDS):
            self.snapshots.pop(host, None)
            return
        policy = parse_policy("https://" + host + "/robots.txt", 200, record["body"])
        if policy.outcome != "ROBOTS_PARSED":
            self.snapshots.pop(host, None)
            return
        paced = PacedPolicy(policy)
        elapsed = max(0.0, self.clock() - record["lastCompletedEpoch"])
        paced.last_completed = paced.clock() - elapsed
        self[host] = (record["ip"], paced)
        self.restored += 1
        self.restored_hosts.add(host)

    def remember(self, host, ip, status, content, policy, url):
        self.restored_hosts.discard(host)
        self.snapshots.pop(host, None)
        decision = policy.verdict(AGENT, url, pacing=True)
        if (status != 200 or not decision.get("minimum_interval_seconds")):
            return
        now = self.clock()
        record = {"host": host, "ip": ip, "agent": AGENT, "body": content,
                  "fetchedEpoch": now, "lastCompletedEpoch": now}
        if self.valid_record(record):
            self.snapshots[host] = record

    def expired_restored(self, host):
        return host in self.restored_hosts and not self.valid_record(
            self.snapshots.get(host))

    def forget(self, host):
        self.pop(host, None)
        self.snapshots.pop(host, None)
        self.restored_hosts.discard(host)

    def completed(self, host):
        if host in self.snapshots:
            self.snapshots[host]["lastCompletedEpoch"] = self.clock()

    def export(self):
        records = [record for record in self.snapshots.values()
                   if self.valid_record(record)]
        return sorted(records, key=lambda r: (-r["lastCompletedEpoch"], r["host"]))[
            :ROBOTS_CACHE_MAX_ORIGINS]


def safe_fetch(url, cache, *, page_cap=MAX_BYTES):
    """For each host, pin a verified IP and obey robots on that very IP.

    The sole opt-in larger bound is for independently registered venue HTML;
    callers must authenticate that origin before selecting it.
    """
    if type(page_cap) is not int or page_cap not in (MAX_BYTES, REGISTERED_VENUE_HTML_BYTES):
        raise ValueError("Unsupported bounded source page cap")
    host = intake.valid_https(url)
    if host is None:
        raise FetchHeld("unsafe_origin", "Untrusted HTTPS origin")
    if excluded_source(url):
        raise FetchHeld("robots_denied", "Source excluded by Ondes editorial collection policy")
    if host not in cache:
        ips = public_ip_addresses(host)
        if isinstance(cache, CadenceCache):
            cache.restore(host, ips)
    if host not in cache:
        # A DNS answer may have an unreachable transport on the public
        # GitHub runner. Fail closed unless ONE already-audited public IP
        # passes TLS/SNI and the same pinned-origin robots policy.
        # A transient failure on OpenAgenda's fixed official source must
        # not discard a real concert on the first failed TLS connection.
        # One extra attempt is allowed ONLY on the same DNS-audited IP.
        # All other hosts retain their original single-try budget.
        attempts = 2 if host == "openagenda.com" else 1
        for ip in ips:
            for _ in range(attempts):
                try:
                    status, content = request_pinned(
                        "https://" + host + "/robots.txt", host, ip,
                        cap=ROBOTS_RESPONSE_CAP)
                except (OSError, TimeoutError, ssl.SSLError):
                    continue
                # A cached decision is scoped to the exact origin; each
                # candidate path still receives its own rule evaluation.
                policy = parse_policy("https://" + host + "/robots.txt", status, content)
                robots = PacedPolicy(policy)
                cache[host] = (ip, robots)
                if isinstance(cache, CadenceCache):
                    cache.remember(host, ip, status, content, policy, url)
                break
            if host in cache:
                break
        else:
            raise FetchHeld("transport_unavailable", "All independently verified public IP transports unavailable")
    ip, robots = cache[host]
    if not isinstance(robots, PacedPolicy):
        raise FetchHeld("robots_denied", "robots.txt policy unavailable")
    decision = robots.before_fetch(AGENT, url)
    if not decision["allowed"]:
        if decision["outcome"] == "ROBOTS_DELAY_DEFERRED":
            raise FetchHeld("robots_delay_deferred",
                            "robots.txt cadence exceeds remaining cycle wait budget",
                            retry_after_seconds=decision["retry_after_seconds"])
        raise FetchHeld("robots_denied", "robots.txt holds the candidate page")
    if isinstance(cache, CadenceCache) and cache.expired_restored(host):
        # Never begin an HTML request using an expired restored policy.
        cache.forget(host)
        return safe_fetch(url, cache, page_cap=page_cap)
    try:
        status, content = (request_pinned(url, host, ip) if page_cap == MAX_BYTES
                           else request_pinned(url, host, ip, cap=page_cap))
    finally:
        robots.completed()
        if isinstance(cache, CadenceCache):
            cache.completed(host)
    if status != 200:
        raise FetchHeld("page_missing", "First-party page missing")
    return content


class _Metadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.in_title = False
        self.ld = []
        self.in_ld = False
        self.ld_parts = []
        self.canonicals = []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if tag == "title":
            self.in_title = True
        elif tag == "script" and props.get("type", "").lower() == "application/ld+json":
            self.in_ld = True
            self.ld_parts = []
        elif tag == "link" and isinstance(props.get("rel"), str) and (
                props["rel"].casefold() == "canonical"):
            self.canonicals.append(props.get("href"))

    def handle_data(self, value):
        if self.in_title:
            self.title.append(value)
        if self.in_ld:
            self.ld_parts.append(value)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "script" and self.in_ld:
            self.ld.append("".join(self.ld_parts))
            self.in_ld = False


def event_indicators(html, url, date):
    """Only checks the claimed event identity, NOT true event provenance."""
    if not isinstance(html, str) or len(html) > MAX_BYTES:
        return False
    parser = _Metadata()
    parser.feed(html)
    seen = False
    for source in parser.ld[:24]:
        if len(source) > 150_000:
            continue
        try:
            data = json.loads(source)
        except (ValueError, TypeError):
            continue
        # Reuse the repository's established JSON-LD graph traversal:
        # @graph, itemListElement and schema.org type URLs are common on
        # genuine event pages. This is only a private diagnostic signal.
        try:
            for index, node in enumerate(discover.flatten_ld(data)):
                if index >= 100:
                    break
                if (not isinstance(node.get("name"), str)
                        or not isinstance(node.get("startDate"), str)
                        or node["startDate"][:10] != date):
                    continue
                source_url = node.get("url")
                if source_url is not None and source_url != url:
                    continue
                status = node.get("eventStatus")
                if isinstance(status, dict):
                    status = status.get("@id") or status.get("name")
                if isinstance(status, str) and re.search(
                        r"cancel|postpon|reschedul|report|annul", status, re.I):
                    continue
                seen = True
        except (RecursionError, TypeError, ValueError):
            continue
    return seen


def eligible_examples(entry):
    examples = entry.get("examples", [])
    if not isinstance(examples, list):
        return []
    return [
        example for example in examples
        if isinstance(example, dict)
        and intake.valid_https(example.get("sourcePage")) == entry["host"]
        and intake.valid_https(example.get("eventUrl")) == entry["host"]
        and isinstance(example.get("date"), str)
        and (example.get("sourceLabel") != itinerary.LABEL
             or example.get("stableOnDistinctDays") is True)
    ]


def rotating_example(entry, today, slot):
    """Sample every first-party example without increasing the host budget."""
    examples = eligible_examples(entry)
    if not examples:
        raise StopIteration("No same-host dated event example")
    examples.sort(key=lambda x: (
        str(x.get("eventUrl")), str(x.get("date")),
        str(x.get("sourcePage"))))
    return examples[(today.toordinal() + slot) % len(examples)]


def choose(rows, today, slot, limit):
    if (not isinstance(today, dt.date) or isinstance(today, dt.datetime)
            or type(slot) is not int or slot not in (0, 1, 2)
            or type(limit) is not int or not 1 <= limit <= 6):
        raise ValueError("Invalid private source probe budget")
    rows = sorted(rows, key=lambda x: (
        -x.get("stableOnDistinctDays", 0), -x.get("sameHostEventLeads", 0),
        x["host"]))
    if not rows:
        return []
    window = min(len(rows), 3 * limit)
    offset = ((today - dt.date(2026, 11, 21)).days * window) % len(rows)
    begin, end = slot * window // 3, (slot + 1) * window // 3
    return [rows[(offset + i) % len(rows)] for i in range(begin, end)]


def reviewed_itinerary_source(example):
    """Match only the exact committed P2 organizer listing, not a private URL."""
    url = example.get("sourcePage")
    if url != example.get("eventUrl"):
        return None
    try:
        sources = json.loads(Path(__file__).with_name("sources.json").read_text(
            encoding="utf-8"))["venues"]
        matches = [s for s in sources if s.get("url") == url
                   and s.get("adapter") == itinerary.PROFILE
                   and s.get("priority") == "P2"
                   and s.get("publish_automatically") is False]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    return matches[0] if len(matches) == 1 else None


def replay_organizer_itinerary(html, example, source, today):
    """Fresh exact date/room/department/bill/ticket LINK, never city or GPS proof."""
    if not source or example.get("sourceLabel") != itinerary.LABEL:
        return None
    claims = example.get("artistNamesToVerify")
    if (not isinstance(claims, list) or not claims
            or not all(isinstance(n, str) and n.strip() for n in claims)
            or example.get("venueCityHintOnly") is not True):
        return None
    try:
        rows = itinerary.scan(html, source["url"], source, today)
    except (ValueError, TypeError, RecursionError):
        return None
    exact = [r for r in rows if all(
        r.get(k) == example.get(k) for k in
        ("candidateId", "date", "venue", "department", "ticketUrl",
         "artistNamesToVerify"))]
    if len(exact) != 1:
        return None
    return {
        "candidateId": exact[0]["candidateId"],
        "date": exact[0]["date"], "venue": exact[0]["venue"],
        "department": exact[0]["department"],
        "artistNames": exact[0]["artistNamesToVerify"],
        "genreLabels": exact[0]["classification"],
        "organizerPage": source["url"], "ticketUrl": exact[0]["ticketUrl"],
        "ticketPageFetched": False, "cityVerified": False,
        "venueAddressVerified": False, "independentEventVerified": False,
        "publicationAllowed": False,
    }


def example_key(example):
    """Match only the same current intake example; persist no URL or HTML."""
    identity = [example.get(k) for k in (
        "sourcePage", "eventUrl", "date", "city", "venue", "candidateId")]
    if example.get("sourceLabel") == itinerary.LABEL:
        identity.extend(example.get(k) for k in (
            "sourceLabel", "department", "ticketUrl", "artistNamesToVerify",
            "venueCityHintOnly"))
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True,
                                     sort_keys=True).encode("utf-8")).hexdigest()


def recover_queue(previous, eligible, now):
    """Only still-eligible, exact current examples may be resumed."""
    if (not isinstance(previous, dict) or previous.get("schema") != SCHEMA
            or previous.get("automaticTrustGranted") is not False
            or previous.get("publicationAllowed") is not False):
        return {}, 0
    queue = previous.get("cadenceQueue", [])
    if not isinstance(queue, list):
        return {}, 1
    by_host = {entry["host"]: entry for entry in eligible}
    pending, invalidated = {}, 0
    for item in queue:
        if not isinstance(item, dict):
            invalidated += 1
            continue
        host, key, stage, due = (item.get(k) for k in (
            "host", "exampleKey", "stage", "notBeforeEpoch"))
        if (not isinstance(host, str) or host not in by_host or host in pending
                or not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key)
                or stage not in ("source_page", "event_detail")
                or type(due) is not int or not 0 < due <= math.ceil(now) + MAX_INTERVAL_SECONDS
                or not any(example_key(ex) == key for ex in eligible_examples(by_host[host]))):
            invalidated += 1
            continue
        pending[host] = {"host": host, "exampleKey": key, "stage": stage,
                         "notBeforeEpoch": due}
    return pending, invalidated


def build(intake_report, today, *, slot=0, limit=3, fetch=safe_fetch,
          previous_report=None, clock=time):
    if (not isinstance(intake_report, dict)
            or intake_report.get("schema") != intake.SCHEMA
            or not isinstance(intake_report.get("reviewQueue"), list)
            or intake_report.get("automaticTrustGranted") is not False
            or intake_report.get("publicationAllowed") is not False):
        raise ValueError("Untrusted source discovery queue")
    eligible = [x for x in intake_report["reviewQueue"]
                if isinstance(x, dict)
                and x.get("alreadyReviewedAuthority") is False
                and type(x.get("stableOnDistinctDays")) is int
                and x["stableOnDistinctDays"] > 0
                and type(x.get("sameHostEventLeads")) is int
                and x["sameHostEventLeads"] > 0
                and intake.valid_https("https://" + str(x.get("host")) + "/")
                    == x.get("host")]
    # Validate the ordinary budget even when all selections come from the queue.
    choose([], today, slot, limit)
    pending, invalidated = recover_queue(previous_report, eligible, clock())
    normal = choose([entry for entry in eligible if entry["host"] not in pending],
                    today, slot, limit)
    by_host = {entry["host"]: entry for entry in eligible}
    due = sorted((item for item in pending.values()
                  if item["notBeforeEpoch"] <= clock()),
                 key=lambda item: (item["notBeforeEpoch"], item["host"]))
    # Keep one ordinary rotation slot whenever the normal budget permits it.
    reserve = 1 if normal and limit > 1 else 0
    resumes = due[:limit - reserve]
    selected = [by_host[item["host"]] for item in resumes]
    selected.extend(normal[:limit - len(selected)])
    counts, rows, cache = Counter(), [], CadenceCache(previous_report, clock=clock)
    resumed_count = 0
    for entry in selected:
        resumed = pending.pop(entry["host"], None)
        stage = resumed["stage"] if resumed else "source_page"
        example = None
        result = {"host": entry["host"], "status": "held",
                  "firstPartyPageFetched": False,
                  "exactEventDetailFetched": False,
                  "matchingStructuredDate": False,
                  "matchingVisibleTourDatePlace": False,
                  "independentCorroborationVerified": False,
                  "automaticTrustGranted": False,
                  "publicationAllowed": False}
        try:
            if resumed:
                resumed_count += 1
                example = next(ex for ex in eligible_examples(entry)
                               if example_key(ex) == resumed["exampleKey"])
                result["cadenceResumed"] = True
            else:
                example = rotating_example(entry, today, slot)
            if example.get("sourceLabel") == itinerary.LABEL:
                # One fresh listing read within the existing host budget.
                # The ticket link is re-observed, NOT followed or claimed as
                # an independent source. No underlying city/venue admission.
                source = reviewed_itinerary_source(example)
                result["matchingVisibleOrganizerItinerary"] = False
                if source is None:
                    raise ValueError("Unreviewed itinerary listing")
                listing = fetch(example["sourcePage"], cache)
                result["firstPartyPageFetched"] = True
                proof = replay_organizer_itinerary(listing, example, source, today)
                result["matchingVisibleOrganizerItinerary"] = proof is not None
                if proof:
                    result["organizerItineraryObservation"] = proof
                result["status"] = ("needs_independent_official_corroboration"
                                    if proof else "needs_individual_event_evidence")
                counts[result["status"]] += 1
                rows.append(result)
                continue
            if stage == "source_page":
                listing = fetch(example["sourcePage"], cache)
                if not isinstance(listing, str) or not listing:
                    raise ValueError("First-party page empty")
                result["firstPartyPageFetched"] = True
            else:
                # Earlier listing success is a research hint, not fresh evidence.
                # The detail request still goes through the full safe transport.
                result["firstPartyPagePreviouslyFetched"] = True
            stage = "event_detail"
            detail = fetch(example["eventUrl"], cache)
            result["exactEventDetailFetched"] = True
            result["matchingStructuredDate"] = event_indicators(
                detail, example["eventUrl"], example["date"])
            # One organizer may publish a single 30-show calendar without
            # per-stop JSON-LD: require a multi-stop cohort and an EXACT
            # visible date + named city + named venue on the first-party
            # page. Both are research hints ONLY, never automatic authority.
            if (entry.get("sameHostEventLeads", 0) >= 2
                    and entry.get("eventLeads", 0) >= 2):
                result["matchingVisibleTourDatePlace"] = (
                    tour_itinerary_evidence.matching_tour_stop(
                        detail, example["date"], example.get("city"),
                        example.get("venue")))
            result["status"] = ("needs_independent_official_corroboration"
                                if (result["matchingStructuredDate"]
                                    or result["matchingVisibleTourDatePlace"])
                                else "needs_individual_event_evidence")
        except (ValueError, TypeError, StopIteration, OSError,
                TimeoutError, ssl.SSLError) as exc:
            # No automatic trust for missing pages, DNS errors, robots
            # denials or pages with ambiguous / non-structured event content.
            result["status"] = "held_unverifiable_source"
            result["failureClass"] = type(exc).__name__
            if isinstance(exc, FetchHeld):
                result["fetchHoldCode"] = exc.code
                if exc.code == "robots_delay_deferred" and exc.retry_after_seconds is not None:
                    result["status"] = "deferred_source_cadence"
                    result["retryAfterSeconds"] = exc.retry_after_seconds
                    result["deferredFetchStage"] = stage
                    if example is not None:
                        pending[entry["host"]] = {
                            "host": entry["host"], "exampleKey": example_key(example),
                            "stage": stage,
                            "notBeforeEpoch": math.ceil(clock() + exc.retry_after_seconds),
                        }
        counts[result["status"]] += 1
        rows.append(result)
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "eligibleUnknownHosts": len(eligible), "checkedHosts": len(rows),
            "scanSlot": slot, "statusCounts": dict(sorted(counts.items())),
            "cadenceResumedCount": resumed_count,
            "robotsCadenceCacheRestored": cache.restored,
            "robotsCadenceCache": cache.export(),
            "cadenceQueueInvalidated": invalidated,
            "cadenceQueue": sorted(pending.values(),
                                   key=lambda item: (item["notBeforeEpoch"], item["host"])),
            "independentCorroborationVerified": False,
            "automaticTrustGranted": False, "publicationAllowed": False,
            "sourceChecks": rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intake", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scan-slot", type=int, choices=(0, 1, 2), default=0)
    parser.add_argument("--max-hosts", type=int, default=3)
    parser.add_argument("--resume-cadence", action="store_true",
                        help="Resume cadence queue from previous private output")
    args = parser.parse_args()
    previous = None
    if args.resume_cadence and args.output.exists():
        try:
            previous = json.loads(args.output.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print("Previous private cadence state unreadable; restarting rotation.")
    day = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    result = build(json.loads(args.intake.read_text(encoding="utf-8")),
                   day, slot=args.scan_slot, limit=args.max_hosts,
                   previous_report=previous)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Report and queue are one atomic replacement on the private checkout.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=args.output.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        temp_path.replace(args.output)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    print("Private unknown source HTTPS evidence probe completed; "
          "no authority or concert approved.")


if __name__ == "__main__":
    main()
