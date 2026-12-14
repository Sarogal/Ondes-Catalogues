"""Common Ondes crawl-policy decisions; no network or publication authority.

Keep the caller's HTTPS/DNS/robots transport, size/time/rate limits and
identity. A decision is bound to the exact origin and evaluated per URL.
An unknown or malformed response is held, not treated as an absent file.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import urlsplit

MAX_BYTES = 512_000
MAX_RECORDS = 8192
MAX_RULE = 2048
EXCLUDED_DOMAINS = frozenset({"sueurdemetal.com"})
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


def excluded_source(url):
    o = origin(url)
    return o is not None and any(o[1] == d or o[1].endswith("." + d)
                                 for d in EXCLUDED_DOMAINS)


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

    def verdict(self, agent, url):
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
            # Existing collectors do not yet implement per-agent pacing for
            # this extension; do not silently ignore applicable delays.
            if any(delay for _, _, delay in selected):
                return {"outcome": "ROBOTS_CRAWL_DELAY_HELD", "allowed": False}
            return {"outcome": "ROBOTS_ALLOWED", "allowed": True}
        except (ValueError, TypeError, IndexError, AttributeError, UnicodeError):
            return {"outcome": "ROBOTS_INVALID", "allowed": False}

    def can_fetch(self, agent, url):
        return self.verdict(agent, url)["allowed"]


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
        groups, names, rules, delay = [], [], [], False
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
                if rules or delay:
                    flush()
                    names, rules, delay = [], [], False
                names.append(value.casefold())
            elif field in ("allow", "disallow"):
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
                # Do not interpret invalid numeric values as permission.
                delay = True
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
