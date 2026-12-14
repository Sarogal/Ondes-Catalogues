"""Bounded same-origin sitemap programme discovery, research only.

A sitemap URL is never evidence of edition identity or artist names.
No browser policy change, guessed programme paths, redirects or private leads.
"""
import hashlib
import math
import re
import ssl
from time import time
from urllib.parse import urlsplit
from xml.etree import ElementTree

from dns_pinned_https import DNSPinnedHTTPSConnection, safe_public_url
from ondes_robots_policy import excluded_source, parse_policy, PacedPolicy

MAX_XML = 350_000
MAX_ROBOTS = 32_768
RETRY_TTL_SECONDS = 86_400
RETRY_SCHEMA = "ondes.festival.declared-sitemap-retry.v1"
SITEMAP_AGENT = "GrossesOndesSitemapResearch/1.0"
HTML_AGENT = "GrossesOndesOrganizerDomainResearch/1.0"
MAX_LOCS = 1000
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
PROGRAMME = re.compile(
    r"/(?:lineup|line-up|programme|programmation|program|artists|artistes)/?$",
    re.I)


def sitemap_url(site):
    if not isinstance(site, str) or safe_public_url(site) != site or excluded_source(site):
        return None
    return "https://" + urlsplit(site).hostname + "/sitemap.xml"


def valid_xml_url(url):
    if not isinstance(url, str) or safe_public_url(url) != url or excluded_source(url):
        return False
    path = urlsplit(url).path
    return (len(path) <= 500 and "%" not in path
            and all(part not in (".", "..") for part in path.split("/"))
            and re.fullmatch(r"/[A-Za-z0-9_./-]+\.xml", path, re.I) is not None)


def robots_sitemap_urls(site, data):
    """Only bounded, explicitly declared same-host HTTPS XML endpoints."""
    if sitemap_url(site) is None or not isinstance(data, bytes) or not 0 < len(data) <= MAX_ROBOTS:
        return []
    try:
        body = data.decode("utf-8", errors="strict")
        if "\x00" in body:
            return []
        host = urlsplit(site).hostname
        selected = set()
        for line in body.splitlines():
            match = re.fullmatch(r"\s*Sitemap\s*:\s*(\S+)\s*(?:#.*)?", line, re.I)
            if match:
                url = match[1]
                if valid_xml_url(url) and urlsplit(url).hostname == host:
                    selected.add(url)
        return sorted(selected)
    except (ValueError, UnicodeError):
        return []


def read_sitemap(url):
    # Accept only XML endpoints or the fixed standard robots.txt endpoint.
    # The caller independently constrains the origin and nomination.
    robots = (safe_public_url(url) == url and isinstance(url, str)
              and urlsplit(url).path == "/robots.txt")
    if excluded_source(url) or (not robots and not valid_xml_url(url)):
        raise ValueError("Invalid sitemap URL")
    host = urlsplit(url).hostname
    cap = MAX_ROBOTS if robots else MAX_XML
    mime = ("text/plain",) if robots else ("application/xml", "text/xml")
    conn = DNSPinnedHTTPSConnection(host, port=443, timeout=8,
                                    context=ssl.create_default_context())
    try:
        conn.request("GET", urlsplit(url).path,
                     headers={"User-Agent": SITEMAP_AGENT,
                              "Accept": "text/plain" if robots else "application/xml,text/xml",
                              "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if (response.status != 200
                or response.getheader("Content-Encoding", "identity").lower() != "identity"
                or response.getheader("Content-Type", "").split(";", 1)[0].lower().strip()
                   not in mime):
            return None
        body = response.read(cap + 1)
        return body if len(body) <= cap else None
    finally:
        conn.close()


def xml_root(data):
    """Reject oversized or non-UTF-8 XML, entities and DTDs before parsing."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_XML:
        return None
    try:
        text = data.decode("utf-8", errors="strict")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.I) or "\x00" in text:
            return None
        root = ElementTree.fromstring(text)
        return root if len(root) <= MAX_LOCS else None
    except (ValueError, TypeError, UnicodeError, ElementTree.ParseError, RecursionError):
        return None


def programme_urls(site, data):
    """Direct sitemap URL set only; an index is not a programme page."""
    if sitemap_url(site) is None:
        return []
    try:
        root = xml_root(data)
        if root is None or root.tag != NS + "urlset":
            return []
        host = urlsplit(site).hostname
        selected = set()
        for entry in root:
            if entry.tag != NS + "url":
                continue
            locs = entry.findall(NS + "loc")
            if len(locs) != 1 or len(locs[0]) or not locs[0].text:
                continue
            url = locs[0].text.strip()
            if safe_public_url(url) != url:
                continue
            path = urlsplit(url).path
            if (urlsplit(url).hostname != host or url == site
                    or "%" in path or ".." in path.split("/")
                    or re.search(r"/(?:20[01]\d|202[0-6])(?:/|$)", path)
                    or not PROGRAMME.search(path)):
                continue
            selected.add(url)
        return sorted(selected)[:2]
    except (ValueError, TypeError, UnicodeError, ElementTree.ParseError, RecursionError):
        return []


def index_children(site, data):
    """Same-host XML files explicitly nominated by the root index."""
    if sitemap_url(site) is None:
        return []
    root = xml_root(data)
    if root is None or root.tag != NS + "sitemapindex":
        return []
    host = urlsplit(site).hostname
    selected = set()
    for entry in root:
        if entry.tag != NS + "sitemap":
            continue
        locs = entry.findall(NS + "loc")
        if len(locs) != 1 or len(locs[0]) or not locs[0].text:
            continue
        url = locs[0].text.strip()
        if (valid_xml_url(url) and urlsplit(url).hostname == host
                and url != sitemap_url(site)):
            selected.add(url)
    return sorted(selected)


def observe_robots(site, robots, selected=None, routes=()):
    """Observe the already-read policy; never add a fetch or alter discovery.

    Sitemap and raw HTML use distinct agents. Programme route verdicts are
    prospective for the raw HTML transport, not evidence of browser access.
    """
    report = {"mode": "shadow_only", "additionalNetworkRequests": 0,
              "policyOutcome": "ROBOTS_UNAVAILABLE",
              "selectedSitemapOutcome": None, "selectedSitemapIntervalSeconds": None,
              "rawProgrammeChecks": 0, "rawProgrammeOutcomes": {},
              "rawProgrammeMaxIntervalSeconds": 0}
    if robots is None:
        return report
    try:
        robot_url = "https://" + urlsplit(site).hostname + "/robots.txt"
        policy = parse_policy(robot_url, 200, robots)
        report["policyOutcome"] = policy.outcome
        if selected is not None:
            decision = policy.verdict(SITEMAP_AGENT, selected, pacing=True)
            report["selectedSitemapOutcome"] = decision["outcome"]
            report["selectedSitemapIntervalSeconds"] = decision.get(
                "minimum_interval_seconds", 0) if decision["allowed"] else None
        for route in routes:
            decision = policy.verdict(HTML_AGENT, route, pacing=True)
            outcome = decision["outcome"]
            counts = report["rawProgrammeOutcomes"]
            counts[outcome] = counts.get(outcome, 0) + 1
            report["rawProgrammeChecks"] += 1
            report["rawProgrammeMaxIntervalSeconds"] = max(
                report["rawProgrammeMaxIntervalSeconds"],
                decision.get("minimum_interval_seconds", 0))
        return report
    except Exception:
        return {"mode": "shadow_only", "additionalNetworkRequests": 0,
                "policyOutcome": "ROBOTS_OBSERVATION_UNAVAILABLE",
                "selectedSitemapOutcome": None, "selectedSitemapIntervalSeconds": None,
                "rawProgrammeChecks": 0, "rawProgrammeOutcomes": {},
                "rawProgrammeMaxIntervalSeconds": 0}


class DeclaredSitemapRetry:
    """One private serial retry checkpoint; no file IO or publication authority.

    Only a trusted, origin-specific previous checkpoint may be supplied. The
    record is intentionally separate from public diagnostics. A caller must
    persist it privately and revisit it fairly; not yet used by production.
    """
    def __init__(self, previous=None, *, wall_clock=time):
        self.wall_clock = wall_clock
        self.record = dict(previous) if isinstance(previous, dict) else None

    def clear(self):
        self.record = None

    def remember(self, site, robots, selected, fetched_epoch):
        try:
            body = robots.decode("utf-8", errors="strict")
            record = {"schema": RETRY_SCHEMA, "origin": sitemap_url(site),
                      "body": body, "selectedDigest": self.digest(selected),
                      "fetchedEpoch": fetched_epoch}
            self.record = record
            if self.validate(site) is None:
                self.clear()
        except (AttributeError, UnicodeError, ValueError, TypeError):
            self.clear()

    @staticmethod
    def digest(url):
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    def validate(self, site):
        record = self.record
        now = self.wall_clock()
        if (not isinstance(record, dict)
                or set(record) != {"schema", "origin", "body", "selectedDigest", "fetchedEpoch"}
                or record["schema"] != RETRY_SCHEMA
                or sitemap_url(site) is None or record["origin"] != sitemap_url(site)
                or not isinstance(record["body"], str) or len(record["body"]) > MAX_ROBOTS
                or not isinstance(record["selectedDigest"], str)
                or type(record["fetchedEpoch"]) not in (int, float)
                or type(now) not in (int, float)
                or not 0 < record["fetchedEpoch"] <= now <= 253402300799
                or not math.isfinite(now) or not math.isfinite(record["fetchedEpoch"])
                or now - record["fetchedEpoch"] >= RETRY_TTL_SECONDS):
            return None
        try:
            robots = record["body"].encode("utf-8")
            if len(robots) > MAX_ROBOTS:
                return None
            declared = robots_sitemap_urls(site, robots)
            selected = next((url for url in declared
                             if self.digest(url) == record["selectedDigest"]), None)
            if selected is None:
                return None
            policy = parse_policy("https://" + urlsplit(site).hostname + "/robots.txt",
                                  200, robots)
            verdict = policy.verdict(SITEMAP_AGENT, selected, pacing=True)
            if not verdict["allowed"] or not verdict.get("minimum_interval_seconds"):
                return None
            return robots, selected, policy, record["fetchedEpoch"]
        except (ValueError, TypeError, UnicodeError):
            return None

    def restore(self, site, pacing_factory):
        valid = self.validate(site)
        if valid is None:
            self.clear()
            return None
        robots, selected, policy, fetched_epoch = valid
        pacer = pacing_factory(policy)
        elapsed = max(0.0, self.wall_clock() - fetched_epoch)
        pacer.last_completed = pacer.clock() - elapsed
        return robots, selected, pacer, fetched_epoch

    def export(self, site):
        return dict(self.record) if self.validate(site) is not None else None


def discover_programme_urls(site, *, fetch=read_sitemap, tick=0, diagnostic=None,
                            robots_first=False, enforce_declared_policy=False,
                            pacing_factory=PacedPolicy, retry=None):
    """At most two XML reads: one fixed root, one rotating indexed child.

    Alternate mode: one fixed robots.txt read and one declared same-host
    XML read, also capped at two requests. An index in this mode is held
    rather than following a third URL. No guessed routes or redirects.
    Diagnostics expose only fixed outcomes and counts, never remote content.

    The opt-in declared-sitemap policy is for offline validation until a
    durable retry mechanism is connected. It does not cover subsequent HTML
    or browser reads, or the root-sitemap lane. No production caller opts in.
    """
    if diagnostic is None:
        diagnostic = {}
    diagnostic.update(outcome="INELIGIBLE", index_children=0, xml_reads=0)
    url = sitemap_url(site)
    if (url is None or type(tick) is not int or tick < 0
            or type(enforce_declared_policy) is not bool
            or (enforce_declared_policy and not robots_first)
            or (retry is not None and (not enforce_declared_policy
                                        or not isinstance(retry, DeclaredSitemapRetry)))):
        return []
    try:
        if robots_first:
            restored = retry.restore(site, pacing_factory) if retry is not None else None
            diagnostic.update(outcome="ROBOTS_UNAVAILABLE",
                              robots_reads=0 if restored else 1, declared_sitemaps=0)
            resumed_selected = None
            fetched_epoch = None
            if restored:
                robots, resumed_selected, pacer, fetched_epoch = restored
                diagnostic["declaredRetryRestored"] = True
            else:
                robots = fetch("https://" + urlsplit(site).hostname + "/robots.txt")
                pacer = None
                if enforce_declared_policy:
                    robot_url = "https://" + urlsplit(site).hostname + "/robots.txt"
                    fetched_epoch = retry.wall_clock() if retry is not None else None
                    pacer = pacing_factory(parse_policy(robot_url, 200, robots))
            diagnostic["robotsPolicyObservation"] = observe_robots(site, robots)
            if robots is None:
                return []
            declared = robots_sitemap_urls(site, robots)
            diagnostic.update(outcome="ROBOTS_NO_ELIGIBLE_SITEMAP",
                              declared_sitemaps=len(declared))
            if not declared:
                return []
            selected = resumed_selected or declared[tick % len(declared)]
            if pacer is not None:
                # Keep the existing rotation, preferring permitted alternatives
                # within the explicitly declared list rather than losing a site
                # because one sitemap is disallowed. No additional HTTP reads.
                start = tick % len(declared)
                ordered = declared[start:] + declared[:start]
                eligible = []
                for item in ordered:
                    verdict = pacer.policy.verdict(SITEMAP_AGENT, item, pacing=True)
                    if verdict["allowed"]:
                        eligible.append((verdict.get("minimum_interval_seconds", 0), item))
                if eligible and resumed_selected is None:
                    selected = min(eligible, key=lambda item: item[0])[1]
                decision = pacer.before_fetch(SITEMAP_AGENT, selected)
                diagnostic["declaredPolicyDecision"] = {
                    "outcome": decision["outcome"], "allowed": decision["allowed"]}
                if not decision["allowed"]:
                    if decision["outcome"] == "ROBOTS_DELAY_DEFERRED":
                        diagnostic["outcome"] = "DECLARED_SITEMAP_CADENCE_DEFERRED"
                        diagnostic["declaredPolicyDecision"]["retryAfterSeconds"] = decision[
                            "retry_after_seconds"]
                        if retry is not None:
                            retry.remember(site, robots, selected, fetched_epoch)
                    else:
                        diagnostic["outcome"] = "DECLARED_SITEMAP_POLICY_HELD"
                    diagnostic["robotsPolicyObservation"] = observe_robots(site, robots, selected)
                    return []
            if restored and retry.validate(site) is None:
                retry.clear()
                diagnostic["outcome"] = "DECLARED_SITEMAP_RETRY_EXPIRED"
                return []
            diagnostic.update(outcome="DECLARED_SITEMAP_UNAVAILABLE", xml_reads=1)
            diagnostic["robotsPolicyObservation"] = observe_robots(site, robots, selected)
            if retry is not None:
                retry.clear()
            try:
                raw = fetch(selected)
            finally:
                if pacer is not None:
                    pacer.completed()
            if raw is None:
                return []
            root = xml_root(raw)
            if root is None:
                diagnostic["outcome"] = "DECLARED_SITEMAP_XML_REJECTED"
                return []
            if root.tag != NS + "urlset":
                diagnostic["outcome"] = "DECLARED_SITEMAP_NOT_DIRECT"
                return []
            routes = programme_urls(site, raw)
            diagnostic["robotsPolicyObservation"] = observe_robots(site, robots, selected, routes)
            diagnostic["outcome"] = "DECLARED_ROUTES_FOUND" if routes else "DECLARED_NO_ROUTES"
            return routes
        diagnostic.update(outcome="ROOT_UNAVAILABLE", xml_reads=1)
        raw = fetch(url)
        if raw is None:
            return []
        root = xml_root(raw)
        if root is None:
            diagnostic["outcome"] = "ROOT_XML_REJECTED"
            return []
        if root.tag == NS + "urlset":
            direct = programme_urls(site, raw)
            diagnostic["outcome"] = "DIRECT_ROUTES_FOUND" if direct else "DIRECT_NO_ROUTES"
            return direct
        if root.tag != NS + "sitemapindex":
            diagnostic["outcome"] = "ROOT_UNSUPPORTED_TYPE"
            return []
        children = index_children(site, raw)
        diagnostic.update(outcome="INDEX_NO_ELIGIBLE_CHILD", index_children=len(children))
        if not children:
            return []
        diagnostic.update(outcome="CHILD_UNAVAILABLE", xml_reads=2)
        raw_child = fetch(children[tick % len(children)])
        if raw_child is None:
            return []
        child = xml_root(raw_child)
        if child is None or child.tag != NS + "urlset":
            diagnostic["outcome"] = "CHILD_XML_REJECTED"
            return []
        routes = programme_urls(site, raw_child)
        diagnostic["outcome"] = "INDEX_ROUTES_FOUND" if routes else "INDEX_NO_ROUTES"
        return routes
    except (OSError, TimeoutError, ValueError, TypeError, UnicodeError):
        return []
