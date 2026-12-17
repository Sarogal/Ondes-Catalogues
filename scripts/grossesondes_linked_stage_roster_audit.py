"""Bounded read-only audit of a festival's related artist profile links.

First live target: Hellfest's 2027 programme and "sur la même scène" cards.
An explicit programme link or related-stage card nominates an artist page;
it never proves an identity, genre, performance or publication authority.
The caller supplies independently obtained HTML, under existing HTTPS rules.
"""
import datetime as dt
import http.client
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import re
from urllib.parse import urljoin, urlsplit

from scripts import concert_artist_scope_contract as scope
from scripts.grossesondes_visible_artist_cards import Parser, clean_name, key, MAX_HTML

PROGRAMME = "https://hellfest.fr/line-up/"
PROFILE = re.compile(r"/artiste/[a-z0-9][a-z0-9-]{0,100}/?")
RELATED = {"sur la même scène", "on the same stage"}
STAGES = {"MAINSTAGE 1", "MAINSTAGE 2", "WARZONE", "RIOT", "VALLEY",
          "ABYSS", "ALTAR", "FORGE", "TEMPLE", "CRYPT"}
PLACEHOLDERS = {"very special guest", "special guest", "tba", "tbc", "à venir"}


def parse(html):
    scope.require(isinstance(html, str) and 0 < len(html.encode('utf-8')) <= MAX_HTML)
    p = Parser()
    p.feed(html)
    p.close()
    return list(p.root.walk())


def profile_url(raw):
    if not isinstance(raw, str) or not 0 < len(raw) <= 500:
        return None
    if any(c in raw for c in ("%", "\\", "?", "#")):
        return None
    if ".." in urlsplit(raw).path.split("/"):
        return None
    url = urljoin(PROGRAMME, raw)
    parts = urlsplit(url)
    return url if (parts.scheme == "https" and parts.netloc == "hellfest.fr"
                   and PROFILE.fullmatch(parts.path)) else None


def index_links(html, *, year):
    nodes = parse(html)
    headings = [scope.exact(n.text()) for n in nodes if n.tag in ("h1","h2")]
    scope.require(headings.count("line-up") == 1
                  and any(scope.exact(n.text()) == "hellfest "+str(year)
                          for n in nodes if n.tag in ("p","span","div","h2","h3")))
    rows = {}
    for n in nodes:
        if n.tag != "a":
            continue
        target = profile_url(n.attrs.get("href"))
        name = clean_name(n.text())
        if not target or not name or scope.exact(name) in PLACEHOLDERS:
            continue
        if target in rows:
            scope.require(scope.exact(rows[target]) == scope.exact(name))
        rows[target] = name
    scope.require(2 <= len(rows) <= 350)
    return rows


def related_links(html, *, name, url, start, end):
    """Only explicit same-stage cards after the unique related section.
    
    Candidate names must be separated by a known stage and a valid day label.
    All results are hints: a detail page must independently prove inclusion.
    """
    scope.require(profile_url(url) == url and type(start) is dt.date
                  and type(end) is dt.date and start <= end)
    nodes = parse(html)
    titles = [scope.exact(n.text()) for n in nodes if n.tag == "h1"]
    scope.require(titles == [scope.exact(name)])
    markers = [i for i,n in enumerate(nodes) if n.tag in ("h2","h3","h4")
               and scope.exact(n.text()) in RELATED]
    scope.require(len(markers) == 1)
    marker = markers[0]
    prefix = nodes[:marker]
    stage_set = {n.text().upper() for n in prefix
                 if n.tag in ("p","span","div","h2","h3") and n.text().upper() in STAGES}
    scope.require(len(stage_set) == 1)
    stage = next(iter(stage_set))
    days = set()
    for offset in range((end-start).days+1):
        day = start + dt.timedelta(days=offset)
        scope.require(day.month == 6)
        days.add(("lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche")[day.weekday()]
                 + " " + str(day.day) + " juin")
    scope.require(any(scope.exact(n.text()) in days for n in prefix))
    pattern = re.compile(r"^(.{1,120}?)\s+"+re.escape(stage)
                         +r"\s+("+"|".join(sorted(days))+r")\s+.{1,120}$", re.I)
    rows = {}
    for n in nodes[marker+1:]:
        if n.tag in ("h1","h2","h3","h4"):
            break
        if n.tag != "a":
            continue
        target = profile_url(n.attrs.get("href"))
        match = pattern.fullmatch(n.text())
        label = clean_name(match[1]) if match else None
        if not target or not label or target == url or scope.exact(label) in PLACEHOLDERS:
            continue
        if target in rows:
            scope.require(scope.exact(rows[target]) == scope.exact(label))
        rows[target] = label
    scope.require(len(rows) <= 80)
    return rows


def audit(index_html, profile_pages, published_names, *, start, end):
    """One bounded batch, no network and no automatic new seed traversal."""
    scope.require(type(start) is dt.date and type(end) is dt.date
                  and start.year == end.year and 0 <= (end-start).days <= 7
                  and isinstance(profile_pages, dict) and len(profile_pages) <= 10
                  and isinstance(published_names, list)
                  and all(scope.exact(n) for n in published_names))
    seeds = index_links(index_html, year=start.year)
    known = {key(n) for n in published_names}
    leads = {}
    for url, html in sorted(profile_pages.items()):
        scope.require(url in seeds)
        for target, name in related_links(html, name=seeds[url], url=url,
                                          start=start, end=end).items():
            if target in leads:
                scope.require(scope.exact(leads[target]["name"]) == scope.exact(name))
            else:
                leads[target] = {"name": name, "profileUrl": target,
                                 "observedOnProfile": url,
                                 "alreadyPublishedByName": key(name) in known,
                                 "requiresIndependentVerification": True,
                                 "publicationAllowed": False}
    return {"schema":"grossesondes.festival.linked-stage-audit.v1",
            "indexProfiles":len(seeds), "seedProfilesRead":len(profile_pages),
            "relatedProfiles":len(leads),
            "newNameHints":sum(not r["alreadyPublishedByName"] for r in leads.values()),
            "leads":[leads[k] for k in sorted(leads)],
            "publicationAllowed":False, "eventPublicationAllowed":False}


def select_seeds(seeds, *, limit, offset=0, seed_name=None):
    """Select only URLs independently observed on the current programme."""
    scope.require(type(limit) is int and 1 <= limit <= 10
                  and type(offset) is int and 0 <= offset < len(seeds))
    ordered = sorted(seeds)
    if seed_name is not None:
        scope.require(bool(scope.exact(seed_name)) and offset == 0)
        matches = [url for url, name in seeds.items()
                   if scope.exact(name) == scope.exact(seed_name)]
        scope.require(len(matches) == 1)
        ordered.remove(matches[0])
        ordered.insert(0, matches[0])
    return ordered[offset:offset+limit]


class BrowserAuditHold(ValueError):
    def __init__(self, status_code=None):
        self.status_code = status_code
        super().__init__("browser_http_hold")


class BrowserAuditRefused(ValueError):
    REASONS = frozenset({"unsafe_origin", "navigation_failed", "unsafe_destination",
                        "invalid_bounded_dom", "dom_input_over_limit",
                        "dom_compaction_insufficient", "browser_error"})

    def __init__(self, reason):
        self.reason = reason if reason in self.REASONS else "browser_error"
        super().__init__(self.reason)


def browser_fetcher(renderer, browser_error):
    """Reuse the existing pinned, sandboxed browser. No HTTP fallback.

    Only the reviewed Hellfest programme or a profile observed by the reader
    can reach the renderer; the latter also validates DNS and origin.
    """
    def fetch(url, *, max_redirects):
        scope.require((url == PROGRAMME and max_redirects == 1) or
                      (profile_url(url) == url and max_redirects == 0))
        try:
            html = renderer(url)
        except browser_error as exc:
            if exc.reason == "http_429":
                raise BrowserAuditHold(429) from None
            if exc.reason == "http_rejected":
                raise BrowserAuditHold() from None
            raise BrowserAuditRefused(exc.reason) from None
        except Exception:
            # Browser exceptions may contain remote URLs or document content.
            raise BrowserAuditRefused("browser_error") from None
        scope.require(isinstance(html, str) and
                      0 < len(html.encode("utf-8")) <= MAX_HTML)
        return html
    return fetch


def transport_reason(exc):
    """Fixed categories from the pinned transport; never emit exception text."""
    if isinstance(exc, BrowserAuditRefused):
        return exc.reason
    if type(exc).__name__ == "OfficialHTMLSizeError":
        return "html_size_limit"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, (OSError, http.client.HTTPException)):
        return "network_or_http_protocol"
    if isinstance(exc, UnicodeError):
        return "encoding_error"
    return {
        "Forbidden or excessive redirect": "redirect_refused",
        "Redirect left original HTTPS host": "redirect_host_refused",
        "Compressed HTML not allowed": "content_encoding_refused",
        "Non-HTML response": "mime_refused",
        "Unbounded HTML body": "body_limit",
        "Invalid bounded HTML body": "body_limit",
        "Invalid bounded HTML body type": "body_invalid",
        "Unknown HTML encoding": "charset_refused",
        "Non-global or IPv4-embedded DNS address": "dns_address_refused",
        "DNS answer absent or excessive": "dns_answers_refused",
        "Unexpected DNS socket family": "dns_family_refused",
        "IPv4-mapped address forbidden": "dns_address_refused",
        "Untrusted candidate URL": "url_refused",
        "Source excluded by Ondes editorial collection policy": "source_policy_refused",
    }.get(str(exc), "transport_validation_refused")


def live_audit(row, *, today, fetch, http_error, limit=3, offset=0, seed_name=None):
    """Single bounded live batch; never retry a service hold or write state."""
    scope.require(row["officialSite"] == "https://hellfest.fr/"
                  and row["status"] in ("Confirmé", "Annoncé")
                  and type(today) is dt.date and type(limit) is int and 1 <= limit <= 10
                  and type(offset) is int and offset >= 0)
    start, end = (dt.date.fromisoformat(row[k]) for k in ("startDate", "endDate"))
    scope.require(today <= start <= end and start.year == end.year
                  and 0 <= (end-start).days <= 7)
    report = {"schema": "grossesondes.festival.linked-stage-live-audit.v1",
              "status": "index_unverified", "indexProfiles": 0,
              "seedProfilesRead": 0, "relatedProfiles": 0, "newNameHints": 0,
              "profilesAttempted": 0, "profilesRefused": 0, "serviceHeld": False,
              "indexTransportReason": None, "profileTransportReasons": {},
              "httpStatus": None,
              "publicationAllowed": False, "eventPublicationAllowed": False}
    try:
        # Same-host redirects only, as enforced by the existing pinned transport.
        html = fetch(PROGRAMME, max_redirects=1)
    except http_error as exc:
        status = getattr(exc, "status_code", None)
        return dict(report, status="service_held", serviceHeld=True,
                    indexTransportReason="http_status",
                    httpStatus=status if type(status) is int and 100 <= status <= 599 else None)
    except (OSError, TimeoutError, ValueError, UnicodeError, http.client.HTTPException) as exc:
        return dict(report, status="index_fetch_refused",
                    indexTransportReason=transport_reason(exc))
    try:
        seeds = index_links(html, year=start.year)
    except (ValueError, TypeError, RecursionError):
        return report
    report["indexProfiles"] = len(seeds)
    try:
        selected = select_seeds(seeds, limit=limit, offset=offset, seed_name=seed_name)
    except ValueError:
        return dict(report, status="seed_unverified")
    pages = {}
    for target in selected:
        report["profilesAttempted"] += 1
        try:
            page = fetch(target, max_redirects=0)
        except (http_error, OSError, TimeoutError, http.client.HTTPException) as exc:
            report["serviceHeld"] = True
            status = getattr(exc, "status_code", None)
            if isinstance(exc, http_error):
                reason = "http_status"
                report["httpStatus"] = status if type(status) is int and 100 <= status <= 599 else None
            else:
                reason = transport_reason(exc)
            report["profileTransportReasons"][reason] = report["profileTransportReasons"].get(reason, 0) + 1
            break
        except (ValueError, UnicodeError) as exc:
            reason = transport_reason(exc)
            report["profileTransportReasons"][reason] = report["profileTransportReasons"].get(reason, 0) + 1
            report["profilesRefused"] += 1
            continue
        try:
            related_links(page, name=seeds[target], url=target, start=start, end=end)
        except (ValueError, TypeError, RecursionError):
            report["profilesRefused"] += 1
            continue
        pages[target] = page
    try:
        result = audit(html, pages, row["lineup"], start=start, end=end)
    except (ValueError, TypeError, RecursionError):
        return dict(report, status="conflicting_observations")
    for key in ("seedProfilesRead", "relatedProfiles", "newNameHints"):
        report[key] = result[key]
    report["status"] = ("service_held" if report["serviceHeld"] else
                        "profiles_unverified" if not pages else
                        "no_related_profiles" if not result["relatedProfiles"] else
                        "observations_ready")
    return report


def main():
    import argparse
    import json
    from dns_pinned_https import fetch_public_html, OfficialHTTPStatusError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--seed-name")
    parser.add_argument("--transport", choices=("https", "browser"), default="https")
    args = parser.parse_args()
    rows = json.loads((ROOT / "docs/grossesondes/festivals.json").read_text(
        encoding="utf-8"))["festivals"]
    matches = [r for r in rows if r.get("slug") == "hellfest"]
    scope.require(len(matches) == 1)
    if args.transport == "browser":
        scope.require(args.limit == 1)
        from scripts.grossesondes_official_browser_probe import rendered_html, BrowserEvidenceError
        fetch = browser_fetcher(rendered_html, BrowserEvidenceError)
        http_error = BrowserAuditHold
    else:
        fetch, http_error = fetch_public_html, OfficialHTTPStatusError
    result = live_audit(matches[0], today=dt.date.today(), fetch=fetch,
                        http_error=http_error, limit=args.limit,
                        offset=args.offset, seed_name=args.seed_name)
    result["transport"] = args.transport
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "observations_ready" else 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "festival-automation"))
    raise SystemExit(main())
