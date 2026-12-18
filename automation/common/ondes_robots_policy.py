"""Common Ondes crawl-policy decisions; no network or publication authority.

Keep the caller's HTTPS/DNS/robots transport, size/time/rate limits and
identity. A decision is bound to the exact origin and evaluated per URL.
An unknown or malformed response is held, not treated as an absent file.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import math
from time import monotonic, sleep
from urllib.parse import urlsplit

MAX_BYTES = 512_000
MAX_RECORDS = 8192
MAX_RULE = 2048
MAX_INTERVAL_SECONDS = 86_400
MAX_INLINE_WAIT_SECONDS = 10
# A retired domain is no longer an authorized organizer endpoint; publication
# also removes its links, unlike a source merely excluded from crawling.
RETIRED_DOMAINS = frozenset({"kiosqnrock.fr"})
EXCLUDED_DOMAINS = frozenset({"sueurdemetal.com"}) | RETIRED_DOMAINS
UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")
FIELD = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)\s*:\s*(.*)")
PERCENT = re.compile(r"%[0-9A-Fa-f]{2}")


def origin(url):
    """Policy identity is scheme, host and effective port, never a path."""
    try:
        p = urlsplit(url)
        if (not isinstance(url, str) or not p.hostname or p.scheme not in ("http", "https")
                or p.username is not None or p.password is not None
                or any(ord(c) < 33 or ord(c) == 127 for c in url)
                or "\\" in url):
            return None
        return p.scheme, p.hostname.lower().rstrip("."), p.port or (443 if p.scheme == "https" else 80)
    except (ValueError, TypeError, AttributeError):
        return None


def _matches_domain(url, domains):
    o = origin(url)
    return o is not None and any(o[1] == d or o[1].endswith("." + d)
                                 for d in domains)


def excluded_source(url):
    return _matches_domain(url, EXCLUDED_DOMAINS)


def retired_source(url):
    """Match the retired host or an actual subdomain, never a lookalike."""
    return isinstance(url, str) and _matches_domain(url, RETIRED_DOMAINS)


def retire_catalogue_links(document):
    """Remove retired URL values, preserving event identity and other evidence.

    No replacement URL is inferred; a scalar retired link becomes null and
    a list of links loses only those retired entries. This operates on a copy
    after the Publisher's ordinary proof validation, not on the archive.
    """
    def clean(value):
        if retired_source(value):
            return None
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value if not retired_source(v)]
        return value

    out = clean(document)
    changes = []
    for before, after in zip(document["festivals"], out["festivals"]):
        fields = sorted(k for k in before if before[k] != after[k])
        if fields:
            changes.append({"slug": before["slug"], "fields": fields})
    return out, changes


def normalize_path(value):
    """Normalize encoded unreserved octets, preserve encoded reserved octets.

    Literal non-ASCII UTF-8 bytes are percent-encoded. Wildcard operators
    remain literal characters here, and are interpreted only in rules.
    """
    if not isinstance(value, str) or len(value) > MAX_RULE * 4:
        raise ValueError("Invalid path")
    out, i = [], 0
    while i < len(value):
        c = value[i]
        if c == "%":
            m = PERCENT.match(value, i)
            if not m:
                raise ValueError("Malformed percent escape")
            octet = int(m[0][1:], 16)
            out.append(chr(octet) if chr(octet) in UNRESERVED else "%%%02X" % octet)
            i += 3
            continue
        if ord(c) < 33 or ord(c) == 127:
            raise ValueError("Invalid control or space")
        if ord(c) > 127:
            out.extend("%%%02X" % b for b in c.encode("utf-8"))
        else:
            out.append(c)
        i += 1
    return "".join(out)


def matches(pattern, value):
    """Anchored prefix glob with optional terminal $, without regex backtracking."""
    anchored_end = pattern.endswith("$")
    if anchored_end:
        pattern = pattern[:-1]
    chunks = pattern.split("*")
    if not value.startswith(chunks[0]):
        return False
    if len(chunks) == 1:
        return not anchored_end or value == chunks[0]
    pos = len(chunks[0])
    tail = chunks[-1]
    if anchored_end:
        if not value.endswith(tail):
            return False
        end = len(value) - len(tail)
        if end < pos:
            return False
        middle = chunks[1:-1]
    else:
        end = len(value)
        middle = chunks[1:]
    for chunk in middle:
        if not chunk:
            continue
        found = value.find(chunk, pos, end)
        if found < 0:
            return False
        pos = found + len(chunk)
    return True


@dataclass(frozen=True)
class Policy:
    source_origin: tuple | None
    outcome: str
    groups: tuple = ()
    http_status: int | None = None

    def verdict(self, agent, url, *, pacing=False):
        out = {"outcome": self.outcome, "allowed": False}
        if self.http_status is not None:
            out["http_status"] = self.http_status
        if excluded_source(url):
            return {"outcome": "SOURCE_EDITORIALLY_EXCLUDED", "allowed": False}
        if self.source_origin is None or origin(url) != self.source_origin:
            return {"outcome": "ROBOTS_ORIGIN_MISMATCH", "allowed": False}
        if self.outcome in ("ROBOTS_ABSENT_ALLOWED", "ROBOTS_EMPTY_ALLOWED",
                            "ROBOTS_SITEMAP_ONLY_ALLOWED"):
            out["allowed"] = True
            return out
        if self.outcome != "ROBOTS_PARSED":
            return out
        try:
            token = agent.split("/", 1)[0].split()[0].casefold()
            if not TOKEN.fullmatch(token):
                raise ValueError("Invalid product token")
            # Exact product token, with conservative prefix support for
            # legacy sub-agent names. Merge all matching specific groups.
            specific = [g for g in self.groups if any(
                n != "*" and (token == n or token.startswith(n + "-"))
                for n in g[0])]
            selected = specific or [g for g in self.groups if "*" in g[0]]
            p = urlsplit(url)
            path = normalize_path((p.path or "/") + ("?" + p.query if p.query else ""))
            matched = [(len(PERCENT.sub("x", rule)), allow)
                       for _, rules, _ in selected for rule, allow in rules
                       if matches(rule, path)]
            if matched:
                longest = max(n for n, _ in matched)
                allowed = any(a for n, a in matched if n == longest)
            else:
                allowed = True
            if not allowed:
                return {"outcome": "ROBOTS_DISALLOWED", "allowed": False}
            intervals = [interval for _, _, interval in selected]
            if any(interval is None for interval in intervals):
                return {"outcome": "ROBOTS_CRAWL_DELAY_HELD", "allowed": False}
            interval = max(intervals, default=0)
            if interval:
                if not pacing:
                    return {"outcome": "ROBOTS_CRAWL_DELAY_HELD", "allowed": False}
                return {"outcome": "ROBOTS_ALLOWED_WITH_DELAY", "allowed": True,
                        "minimum_interval_seconds": interval}
            return {"outcome": "ROBOTS_ALLOWED", "allowed": True}
        except (ValueError, TypeError, IndexError, AttributeError, UnicodeError):
            return {"outcome": "ROBOTS_INVALID", "allowed": False}

    def can_fetch(self, agent, url):
        return self.verdict(agent, url)["allowed"]



def interval_seconds(field, value):
    """Conservative spacing for an applicable nonstandard cadence directive.

    For request-rate N/S use at least ceil(S/N) seconds between requests.
    Invalid/unsupported intervals stay held; do not ignore the directive.
    """
    if field == "crawl-delay" and re.fullmatch(r"\d{1,5}(?:\.\d{1,3})?", value):
        seconds = math.ceil(float(value))
    elif field == "request-rate" and re.fullmatch(r"[1-9]\d{0,5}/[1-9]\d{0,5}", value):
        count, period = map(int, value.split("/"))
        seconds = (period + count - 1) // count
    else:
        return None
    return seconds if 0 <= seconds <= MAX_INTERVAL_SECONDS else None


class PacedPolicy:
    """Per-origin, serial, in-process cadence; never shares DNS or authority.

    Construct after the robots response completes. Call before every HTML
    request and completed() in a finally block after each attempted request.
    A long delay is a temporary hold, not an instruction to retry immediately.
    No cross-process or cross-workflow coordination is implied.
    """

    def __init__(self, policy, *, clock=monotonic, sleeper=sleep):
        self.policy = policy
        self.clock = clock
        self.sleeper = sleeper
        self.last_completed = clock()
        self.waited_seconds = 0.0

    def before_fetch(self, agent, url):
        decision = self.policy.verdict(agent, url, pacing=True)
        if not decision["allowed"]:
            return decision
        interval = decision.get("minimum_interval_seconds", 0)
        if not interval:
            return decision
        remaining = max(0.0, self.last_completed + interval - self.clock())
        if remaining > MAX_INLINE_WAIT_SECONDS - self.waited_seconds:
            return {"outcome": "ROBOTS_DELAY_DEFERRED", "allowed": False,
                    "retry_after_seconds": math.ceil(remaining)}
        if remaining:
            started = self.clock()
            self.sleeper(remaining)
            elapsed = max(0.0, self.clock() - started)
            self.waited_seconds += max(remaining, elapsed)
            remaining = max(0.0, self.last_completed + interval - self.clock())
            if remaining > 0:
                return {"outcome": "ROBOTS_DELAY_DEFERRED", "allowed": False,
                        "retry_after_seconds": math.ceil(remaining)}
        return decision

    def completed(self):
        self.last_completed = self.clock()



def parse_policy(url, status, body):
    """Parse a transport-validated robots response. Only HTTP 404 is absent.

    HTTP 401/403/429, redirects, 5xx, invalid documents and transport errors
    remain holds. No sitemap is fetched and no navigation is authorized here.
    """
    o = origin(url)
    def policy(outcome, groups=(), http_status=None):
        return Policy(o, outcome, groups, http_status)
    if o is None:
        return policy("ROBOTS_INVALID")
    if excluded_source(url):
        return policy("SOURCE_EDITORIALLY_EXCLUDED")
    if status == 404:
        return policy("ROBOTS_ABSENT_ALLOWED", http_status=404)
    if status != 200:
        return policy("ROBOTS_HTTP_STATUS" if type(status) is int else "ROBOTS_UNAVAILABLE",
                      http_status=status if type(status) is int and 100 <= status <= 599 else None)
    try:
        if isinstance(body, bytes):
            if len(body) > MAX_BYTES:
                return policy("ROBOTS_SIZE_REJECTED")
            text = body.decode("utf-8-sig", errors="strict")
        elif isinstance(body, str):
            if len(body.encode("utf-8")) > MAX_BYTES:
                return policy("ROBOTS_SIZE_REJECTED")
            text = body.removeprefix("\ufeff")
        else:
            return policy("ROBOTS_UNAVAILABLE")
        if any(ord(c) < 32 and c not in "\t\r\n" or ord(c) == 127 or c == "\ufffd" for c in text):
            return policy("ROBOTS_INVALID")
        lines = text.splitlines()
        if len(lines) > MAX_RECORDS:
            return policy("ROBOTS_SIZE_REJECTED")
        groups, names, rules, delay = [], [], [], 0
        seen_rule = False
        sitemap = False
        def flush():
            if names:
                groups.append((tuple(names), tuple(rules), delay))
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            m = FIELD.fullmatch(line)
            if not m:
                return policy("ROBOTS_INVALID")
            field, value = m[1].casefold(), m[2].strip()
            if field == "user-agent":
                if value != "*" and not TOKEN.fullmatch(value):
                    return policy("ROBOTS_INVALID")
                if seen_rule:
                    flush()
                    names, rules, delay = [], [], 0
                    seen_rule = False
                names.append(value.casefold())
            elif field in ("allow", "disallow"):
                seen_rule = True
                if not names:
                    return policy("ROBOTS_INVALID")
                if value:
                    if not value.startswith("/") and not value.startswith("*"):
                        return policy("ROBOTS_INVALID")
                    if len(value) > MAX_RULE:
                        return policy("ROBOTS_SIZE_REJECTED")
                    rule = normalize_path(value)
                    if len(rule) > MAX_RULE:
                        return policy("ROBOTS_SIZE_REJECTED")
                    rules.append((rule, field == "allow"))
                else:
                    # An empty rule ends the UA header but matches nothing.
                    rules.append(("", True))
            elif field == "sitemap":
                p = urlsplit(value)
                if (p.scheme not in ("https", "http") or not p.hostname
                        or p.username is not None or p.password is not None
                        or any(c.isspace() for c in value)):
                    return policy("ROBOTS_INVALID")
                sitemap = True
            elif field in ("crawl-delay", "request-rate"):
                if not names or not value:
                    return policy("ROBOTS_INVALID")
                seen_rule = True
                interval = interval_seconds(field, value)
                if interval is None or delay is None:
                    delay = None
                else:
                    delay = max(delay, interval)
            elif not names:
                return policy("ROBOTS_INVALID")
            # Other well-formed extension records do not terminate a group.
        flush()
        if not groups:
            return policy("ROBOTS_SITEMAP_ONLY_ALLOWED" if sitemap else "ROBOTS_EMPTY_ALLOWED")
        # Empty rules are markers for group separation, not matches.
        return policy("ROBOTS_PARSED", tuple((n, tuple((r,a) for r,a in rs if r), d)
                                             for n, rs, d in groups))
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return policy("ROBOTS_INVALID")
