"""Resumable, private discovery of first-party festival history; no admission authority.

Only committed, explicitly reviewed adapters may fetch. A stored roster is a
nomination, not an authenticated performance, genre, identity, or approval.
"""
import argparse
from collections import Counter
import copy
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
REGISTRY = "reviews/grossesondes-music-festival-archive-sources.json"
HISTORY = "docs/grossesondes/festival-history.json"
CONFIG_SCHEMA = "grossesondes.music.festival-archive-sources.v1"
STATE_SCHEMA = "grossesondes.music.festival-archive-research.v1"
MAX_PAGES = 50000
MAX_HTML = 400000
MAX_PER_CYCLE = 6
MAX_NAMES = 1000
MAX_SNAPSHOTS = 8
MULTI_EDITION_ADAPTERS = {"alcatraz-history"}
MAX_EDITION_YEARS = 100
MAX_MULTI_NAMES = 10_000
ADAPTERS = {
    # The paths, not only the hosts, are pinned. Query strings, fragments,
    # arbitrary redirects, and any unreviewed host remain out of scope.
    "graspop-history": ("https://www.graspop.be/en/history",
                       r"/en/history/(\d{4})"),
    "summer-breeze-history": ("https://www.summer-breeze.de/en/rueckblick/",
                              r"/en/rueckblick/summer-breeze-(\d{4})-\d+/?"),
    "party-san-history": ("https://www.party-san.de/en/history",
                          r"/en/history/(\d{4})(?:/bands-\1)?/?"),
    "alcatraz-history": ("https://alcatraz.be/en/history", None),
}
ADAPTER_SLUGS = {"graspop-history": "graspop-metal-meeting",
                 "summer-breeze-history": "summer-breeze",
                 "party-san-history": "party-san",
                 "alcatraz-history": "alcatraz"}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
HASH = re.compile(r"[a-f0-9]{64}")


# Stable diagnostic vocabulary; no URL, exception text or HTML in reports.
TRANSPORT_HOLD_CODES = (
    "unsafe_origin", "unsafe_dns", "transport_unavailable", "robots_denied",
    "robots_delay_deferred", "http_redirect", "http_rate_limit", "http_access_denied",
    "http_other_status", "response_over_cap", "page_missing", "network_error",
    "unclassified_fetch_hold",
)


class ArchiveTransportHeld(ValueError):
    def __init__(self, code):
        self.code = code if code in TRANSPORT_HOLD_CODES else "unclassified_fetch_hold"
        super().__init__(self.code)


def require(ok):
    if not ok:
        raise ValueError("Invalid archive engine input")


def label(value):
    return (isinstance(value, str) and 1 <= len(value) <= 160
            and not any(ord(c) < 32 or ord(c) == 127 for c in value)
            and bool(value.strip()))


def date(value):
    require(isinstance(value, str))
    day = dt.date.fromisoformat(value)
    require(day.isoformat() == value)
    return day


def edition_year(adapter, url):
    root, pattern = ADAPTERS[adapter]
    if pattern is None:
        return None  # The root is the only authorized URL; no inferred year paths.
    if not isinstance(url, str) or len(url) > 1024 or any(ord(c) < 33 for c in url):
        return None
    try:
        p = urlsplit(url)
        origin = urlsplit(root)
        if p.scheme != "https" or p.netloc != origin.netloc or p.query or p.fragment:
            return None
        if adapter == "party-san-history":
            # 2025 uses a flat roster URL; other editions use a dated child.
            if p.path in ("/en/history/bands-2025", "/en/history/bands-2025/"):
                return 2025
        match = re.fullmatch(pattern, p.path)
        return int(match[1]) if match and 1900 <= int(match[1]) <= 2100 else None
    except ValueError:
        return None


def registry(config, history):
    require(isinstance(config, dict) and set(config) == {"schema", "festivals"}
            and config["schema"] == CONFIG_SCHEMA and isinstance(config["festivals"], list)
            and len(config["festivals"]) <= 5000)
    require(isinstance(history, dict) and history.get("schema") == 2
            and isinstance(history.get("knownFestivals"), list))
    rows = {}
    for row in history["knownFestivals"]:
        slug, name = row.get("slug"), row.get("name")
        require(isinstance(slug, str) and SLUG.fullmatch(slug) and label(name)
                and slug not in rows)
        rows[slug] = {"slug": slug, "name": name, "country": "France",
                      "adapter": None, "status": "needs_source_review"}
    used = set()
    for row in config["festivals"]:
        require(isinstance(row, dict) and set(row) == {"slug", "name", "country", "adapter"}
                and isinstance(row["slug"], str) and SLUG.fullmatch(row["slug"])
                and label(row["name"]) and label(row["country"])
                and row["slug"] not in used
                and (row["adapter"] is None or (row["adapter"] in ADAPTERS
                     and ADAPTER_SLUGS[row["adapter"]] == row["slug"])))
        used.add(row["slug"])
        if row["slug"] in rows:
            require(rows[row["slug"]]["country"] == row["country"])
        rows[row["slug"]] = dict(row, status="reviewed_archive_source" if row["adapter"]
                                  else "needs_source_review")
    adapters = [r["adapter"] for r in rows.values() if r["adapter"]]
    require(len(adapters) == len(set(adapters)))
    return rows


class ArchiveHTML(HTMLParser):
    """Capture only isolated headings/paragraphs and non-nested lists."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.links = []
        self.blocks = []
        self.heading = None
        self.text = []
        self.list_depth = 0
        self.items = []
        self.item = None
        self.nested = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden += 1
        if self.hidden:
            return
        if tag == "a":
            href = dict(attrs).get("href")
            if isinstance(href, str):
                self.links.append(href)
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6", "p"}:
            self.heading, self.text = tag, []
        if tag in {"ul", "ol"}:
            if not self.list_depth:
                self.items, self.nested = [], False
            else:
                self.nested = True
            self.list_depth += 1
        if tag == "li" and self.list_depth == 1:
            if self.item is not None:
                self.nested = True
            self.item = []

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "template"}:
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag == self.heading:
            self.blocks.append(("text", " ".join("".join(self.text).split())))
            self.heading = None
        if tag == "li" and self.list_depth == 1 and self.item is not None:
            self.items.append(" ".join("".join(self.item).split()))
            self.item = None
        if tag in {"ul", "ol"} and self.list_depth:
            self.list_depth -= 1
            if not self.list_depth:
                self.blocks.append(("list", [] if self.nested else self.items))
                self.item = None

    def handle_data(self, data):
        if not self.hidden:
            if self.heading:
                self.text.append(data)
            if self.item is not None:
                self.item.append(data)


def party_san_roster_url(url):
    path = urlsplit(url).path.rstrip("/")
    return bool(re.fullmatch(r"/en/history/(?:\d{4}/bands-\d{4}|bands-2025)", path))


def extract(adapter, url, html, today):
    require(adapter not in MULTI_EDITION_ADAPTERS)
    require(isinstance(html, str) and 0 < len(html.encode("utf-8")) <= MAX_HTML)
    parser = ArchiveHTML()
    parser.feed(html)
    parser.close()
    root = ADAPTERS[adapter][0]
    if url == root:
        links = set()
        for href in parser.links:
            target = urljoin(root, href)
            year = edition_year(adapter, target)
            if (year is not None and year <= today.year
                    and (adapter != "party-san-history" or
                         (2005 <= year < today.year and not party_san_roster_url(target)))):
                links.add(target)
        require(0 < len(links) <= 150)
        years = [edition_year(adapter, u) for u in links]
        require(len(years) == len(set(years)))
        return sorted(links), []
    year = edition_year(adapter, url)
    require(year is not None and year <= today.year)
    if adapter == "party-san-history":
        from scripts import music_party_san_archive_reader as party
        require(2005 <= year < today.year)
        if party_san_roster_url(url):
            return [], party.roster(html, year)
        # Do not synthesize child URLs. Follow only a same-year roster link
        # actually present on the organizer's edition page.
        links = {urljoin(url, href) for href in parser.links}
        links = {target for target in links if edition_year(adapter, target) == year
                 and party_san_roster_url(target)}
        require(len(links) == 1)
        return sorted(links), []
    names = []
    waiting = False
    sections = 0
    for kind, value in parser.blocks:
        if kind == "text":
            if adapter == "graspop-history":
                waiting = bool(re.fullmatch(r"Played AT GMM in " + str(year), value, re.I))
            elif adapter == "summer-breeze-history":
                # Only a dated daily heading; never scrape the general nav.
                match = re.fullmatch(r"(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag)\s*,?\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", value, re.I)
                waiting = bool(match and int(match[3]) == year)
                if waiting:
                    dt.date(year, int(match[2]), int(match[1]))
        elif waiting:
            require(isinstance(value, list) and value and all(label(n) for n in value))
            sections += 1
            names.extend(value)
            waiting = False
    require(sections >= 1 and (adapter != "graspop-history" or sections == 1)
            and 1 <= len(names) <= MAX_NAMES)
    # Exact repeated billing is one observation; spelling variants remain.
    return [], list(dict.fromkeys(names))


def empty():
    return {"schema": STATE_SCHEMA, "publicationAllowed": False,
            "eventPublicationAllowed": False, "admissionAllowed": False,
            "pages": {}}


def new_page(slug, today):
    return {"slug": slug, "attempts": 0, "lastAttempt": None,
            "nextAttempt": today.isoformat(), "status": "pending", "snapshots": []}


def validate(state, rows, today):
    require(type(today) is dt.date and isinstance(state, dict) and set(state) == set(empty())
            and state["schema"] == STATE_SCHEMA and all(state[k] is False for k in
                ("publicationAllowed", "eventPublicationAllowed", "admissionAllowed"))
            and isinstance(state["pages"], dict) and len(state["pages"]) <= MAX_PAGES)
    for url, page in state["pages"].items():
        require(isinstance(page, dict) and set(page) == set(new_page("", today)))
        row = rows.get(page["slug"])
        require(row is not None and row["adapter"] in ADAPTERS)
        adapter = row["adapter"]
        root = ADAPTERS[adapter][0]
        year = edition_year(adapter, url)
        require(url == root or (year is not None and year <= today.year
                and (adapter != "party-san-history" or 2005 <= year < today.year)))
        require(type(page["attempts"]) is int and 0 <= page["attempts"] <= 100000
                and (page["lastAttempt"] is None or date(page["lastAttempt"]) <= today)
                and date(page["nextAttempt"]) <= today + dt.timedelta(days=365)
                and page["status"] in {"pending", "index", "collected", "held"}
                and isinstance(page["snapshots"], list) and len(page["snapshots"]) <= MAX_SNAPSHOTS)
        require((page["attempts"] == 0) == (page["lastAttempt"] is None))
        seen = {}
        occurrences = set()
        for obs in page["snapshots"]:
            multi = adapter in MULTI_EDITION_ADAPTERS
            field = "editions" if multi else "names"
            require(isinstance(obs, dict)
                    and set(obs) == {"observedOn", "documentSha256", field}
                    and date(obs["observedOn"]) <= today
                    and isinstance(obs["documentSha256"], str)
                    and HASH.fullmatch(obs["documentSha256"]))
            if multi:
                require(url == root and isinstance(obs[field], dict)
                        and 1 <= len(obs[field]) <= MAX_EDITION_YEARS)
                for y, names in obs[field].items():
                    require(isinstance(y, str) and re.fullmatch(r"[0-9]{4}", y)
                            and 2008 <= int(y) < date(obs["observedOn"]).year
                            and int(y) <= 2100)
                    validate_names(names)
                require(sum(map(len, obs[field].values())) <= MAX_MULTI_NAMES)
            else:
                require(url != root and (adapter != "party-san-history" or party_san_roster_url(url)))
                validate_names(obs[field])
            digest = obs["documentSha256"]
            occurrence = (obs["observedOn"], digest)
            require(occurrence not in occurrences
                    and (digest not in seen or seen[digest] == obs[field]))
            occurrences.add(occurrence)
            seen[digest] = obs[field]


def validate_names(names):
    require(isinstance(names, list) and 1 <= len(names) <= MAX_NAMES
            and all(label(n) for n in names) and len(names) == len(set(names)))


def current_snapshot(page):
    """The same latest unambiguous collected observation as qualification."""
    if page["status"] != "collected" or not page["snapshots"]:
        return None
    newest = max(row["observedOn"] for row in page["snapshots"])
    latest = [row for row in page["snapshots"] if row["observedOn"] == newest]
    return latest[0] if len(latest) == 1 else None


def snapshot_editions(adapter, url, snapshot):
    """Read one validated snapshot without inventing a URL for each year."""
    if adapter in MULTI_EDITION_ADAPTERS:
        return [(int(y), names) for y, names in sorted(snapshot["editions"].items())]
    return [(edition_year(adapter, url), snapshot["names"])]


def capture(adapter, url, html, today):
    """Return discovered links or one observation payload, never both."""
    if adapter == "alcatraz-history":
        from scripts import music_alcatraz_archive_reader as reader
        require(url == ADAPTERS[adapter][0])
        return [], {"editions": {str(year): names for year, names in reader.editions(html, today).items()}}
    links, names = extract(adapter, url, html, today)
    return links, {"names": names} if names else {}


def reviewed_edition_years(archive, today):
    """Use only the established editorial archive gates for queue priority.

    Even a partially reviewed edition remains due; this merely puts missing
    years ahead of partially covered years on their first visit.
    """
    from itertools import chain
    from automation.concerts import festival_music_encyclopedia as seed
    from automation.concerts import music_specialized_archive_admissions as specialized
    return {(obs["slug"], int(obs["startDate"][:4])) for _, obs in chain(
        seed.licensed_archive_observations(archive, today),
        specialized.observations(archive, today))}


def cycle(config, history, prior, *, today, fetch=None, limit=MAX_PER_CYCLE,
          checkpoint=None, archive=None, daily_total_limit=None):
    """One bounded private pass. No callback means plan-only, no requests.

    One page per origin per UTC day (even after failure or restart); a failed
    fetch never removes previous snapshots. Root pages revisit every 30 days.
    A caller may also impose a total daily cap across all origins, counted
    from the durable pre-fetch reservations (including failed requests).
    """
    require(type(today) is dt.date and type(limit) is int and 1 <= limit <= MAX_PER_CYCLE)
    require(checkpoint is None or (fetch is not None and callable(checkpoint)))
    require(daily_total_limit is None or (type(daily_total_limit) is int
            and 1 <= daily_total_limit <= MAX_PER_CYCLE and checkpoint is not None))
    rows = registry(config, history)
    validate(prior, rows, today)
    if daily_total_limit is not None:
        used = sum(p["lastAttempt"] == today.isoformat() for p in prior["pages"].values())
        limit = min(limit, max(0, daily_total_limit - used))
    state = copy.deepcopy(prior)
    pages = state["pages"]
    for row in rows.values():
        if row["adapter"]:
            pages.setdefault(ADAPTERS[row["adapter"]][0], new_page(row["slug"], today))
    hosts = {urlsplit(u).netloc for u, p in pages.items() if p["lastAttempt"] == today.isoformat()}
    reviewed = reviewed_edition_years(archive, today) if archive is not None else set()
    # With a shared daily cap, rotate origins by their most recent reserved
    # attempt. Otherwise a domain sorting first could monopolize an entire
    # historical backlog. Within each origin keep the existing page policy.
    origin_last = {}
    if daily_total_limit is not None:
        for url, page in pages.items():
            host = urlsplit(url).netloc
            origin_last[host] = max(origin_last.get(host, ""), page["lastAttempt"] or "")

    def priority(url):
        page = pages[url]
        # Preserve the existing oldest-attempt policy for retries/refreshes.
        # Prioritize only never-visited pages; a root is needed to discover
        # edition URLs, then unreviewed years precede reviewed partial ones.
        first_visit = 0
        if page["lastAttempt"] is None:
            adapter = rows[page["slug"]]["adapter"]
            year = edition_year(adapter, url)
            first_visit = (0 if year is None else
                           2 if (page["slug"], year) in reviewed else 1)
        return (origin_last.get(urlsplit(url).netloc, ""),
                page["lastAttempt"] or "", first_visit, url)

    due = sorted((u for u, p in pages.items() if date(p["nextAttempt"]) <= today),
                 key=priority)
    attempts = 0
    outcomes = Counter()
    if fetch is not None:
        for url in due:
            host = urlsplit(url).netloc
            if attempts >= limit:
                break
            if host in hosts:
                continue
            hosts.add(host)
            attempts += 1
            page = pages[url]
            page["attempts"] += 1
            page["lastAttempt"] = today.isoformat()
            page["status"] = "held"
            page["nextAttempt"] = (today + dt.timedelta(days=14)).isoformat()
            # Reserve durably before I/O, so a crash cannot replay the budget.
            if checkpoint is not None:
                checkpoint(copy.deepcopy(state))
            adapter = rows[page["slug"]]["adapter"]
            phase = "transport"
            try:
                html = fetch(url)
                phase = "document"
                links, payload = capture(adapter, url, html, today)
                if links:
                    require(len(pages) + len(set(links) - pages.keys()) <= MAX_PAGES)
                    for link in links:
                        pages.setdefault(link, new_page(page["slug"], today))
                    page["status"] = "index"
                else:
                    digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
                    # A previously seen document may not acquire different labels
                    # (e.g. after parser drift) without an explicit review.
                    require(bool(payload) and all(all(o.get(k) == v for k, v in payload.items())
                                for o in page["snapshots"] if o["documentSha256"] == digest))
                    # An earlier digest may recur after a changed roster. Only
                    # the sole latest observation can make this fetch redundant.
                    newest = max((o["observedOn"] for o in page["snapshots"]), default=None)
                    latest = [o for o in page["snapshots"] if o["observedOn"] == newest]
                    if len(latest) != 1 or latest[0]["documentSha256"] != digest:
                        require(len(page["snapshots"]) < MAX_SNAPSHOTS)
                        page["snapshots"].append({"observedOn": today.isoformat(),
                                                  "documentSha256": digest, **payload})
                    page["status"] = "collected"
                delay = 30 if links else 180
                outcome = page["status"]
            except (OSError, ValueError, TimeoutError) as exc:
                page["status"] = "held"
                delay = 14  # includes rate limits, robots holds and parse failures
                outcome = ("document_held" if phase == "document" else
                           exc.code if isinstance(exc, ArchiveTransportHeld) else
                           "transport_timeout" if isinstance(exc, TimeoutError) else
                           "unclassified_fetch_hold")
            outcomes[outcome] += 1
            page["nextAttempt"] = (today + dt.timedelta(days=delay)).isoformat()
            if checkpoint is not None:
                checkpoint(copy.deepcopy(state))
    validate(state, rows, today)
    counts = Counter(p["status"] for p in pages.values())
    no_request = (None if attempts else "plan_only" if fetch is None else
                  "daily_budget_exhausted" if limit == 0 else
                  "no_due_pages" if not due else "origin_budget_exhausted")
    report = {"festivals": len(rows), "reviewedSources": sum(bool(r["adapter"]) for r in rows.values()),
              "pages": len(pages), "statuses": dict(counts), "requestsAttempted": attempts,
              "attemptOutcomes": dict(outcomes), "noRequestReason": no_request,
              "rosterPages": sum(bool(p["snapshots"]) for p in pages.values()),
              "observedLabels": sum(len(names) for url, p in pages.items() for o in p["snapshots"]
                                    for _, names in snapshot_editions(rows[p["slug"]]["adapter"], url, o)),
              "admissionsAdded": 0, "publicationAllowed": False, "eventPublicationAllowed": False}
    return state, report


def nominations(state, config, history, *, today):
    """Private, dated-by-year candidates only; never grant archive membership."""
    rows = registry(config, history)
    validate(state, rows, today)
    return [{"festivalSlug": p["slug"], "editionYear": year,
             "sourceUrl": url, "observedOn": o["observedOn"], "documentSha256": o["documentSha256"],
             "artistName": n, "performanceVerified": False, "admissionAllowed": False}
            for url, p in sorted(state["pages"].items()) for o in p["snapshots"]
            for year, names in snapshot_editions(rows[p["slug"]]["adapter"], url, o) for n in names]


def review_plan(state, config, history, archive, *, today):
    """Join read-only nominations with the existing editorial authority.

    Source-year/name agreement nominates a review, not an automatic exact
    identity match. Known editorial references stay usable by Concerts through
    the existing authority; no new membership is granted by this report.
    """
    from automation.concerts import festival_music_encyclopedia as seed
    from automation.concerts import music_editorial_profiles as editorial
    members = editorial.membership(archive, today)
    dated = set()
    for name, obs in seed.archive_observations(archive, today):
        dated.add((obs["slug"], int(obs["startDate"][:4]), seed.stable_name_key(name)))
    observed = nominations(state, config, history, today=today)
    latest = {url: (obs["observedOn"], obs["documentSha256"])
              for url, page in state["pages"].items()
              if (obs := current_snapshot(page)) is not None}
    # Partition by the strongest existing nominal status across current source
    # years; a reference is not an authenticated artist identity or eligible job.
    precedence = {"new_archive_candidate": 0, "historical_corroboration_candidate": 1,
                  "already_admitted_reference": 2}
    latest_status = {}
    latest_pages, latest_editions = set(), set()
    latest_labels = 0
    result = []
    counts = Counter()
    for row in observed:
        key = seed.stable_name_key(row["artistName"])
        match = (row["festivalSlug"], row["editionYear"], key) in dated
        status = ("already_admitted_reference" if key in members
                  else "historical_corroboration_candidate" if match
                  else "new_archive_candidate")
        counts[status] += 1
        if (row["editionYear"] < today.year and latest.get(row["sourceUrl"]) ==
                (row["observedOn"], row["documentSha256"])):
            latest_labels += 1
            latest_pages.add(row["sourceUrl"])
            latest_editions.add((row["festivalSlug"], row["editionYear"]))
            if key not in latest_status or precedence[status] > precedence[latest_status[key]]:
                latest_status[key] = status
        result.append(dict(row, reference=key, historicalNameMatch=match, status=status,
                           identityAuthenticated=False, eventPublicationAllowed=False))
    return {"counts": dict(counts), "observations": result,
            "currentSummary": {"currentRosterPages": len(latest_pages),
                               "currentRosterEditions": len(latest_editions),
                               "currentRosterLabels": latest_labels,
                               "currentRosterReferences": len(latest_status),
                               "currentReferenceCounts": dict(Counter(latest_status.values()))},
            "admissionsAdded": 0, "publicationAllowed": False, "eventPublicationAllowed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True, help="Private checkpoint outside the repository")
    parser.add_argument("--as-of", type=dt.date.fromisoformat, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", action="store_true", help="Explicitly opt into bounded collection")
    mode.add_argument("--review", action="store_true", help="Compare private observations to committed authority, offline")
    parser.add_argument("--limit", type=int, default=MAX_PER_CYCLE)
    args = parser.parse_args()
    require(not args.state.is_symlink() and not args.state.resolve().is_relative_to(ROOT.resolve()))
    config = json.loads((ROOT / REGISTRY).read_text(encoding="utf-8"))
    history = json.loads((ROOT / HISTORY).read_text(encoding="utf-8"))
    if not args.collect:
        prior = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else empty()
        state, report = cycle(config, history, prior, today=args.as_of, limit=args.limit)
        if args.review:
            from scripts import music_publisher_registry_git as storage
            from scripts.music_targeted_admission_plan import committed_archive
            base = storage.git(ROOT, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
            plan = review_plan(state, config, history, committed_archive(ROOT, base), today=args.as_of)
            report["reviewCounts"] = plan["counts"]
            report.update(plan["currentSummary"])
            report["sourceCommit"] = base
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return
    require(args.as_of == dt.datetime.now(dt.timezone.utc).date())
    args.state.parent.mkdir(parents=True, exist_ok=True)
    # A concurrent collector must not read the previous checkpoint and reuse
    # its budget. The lock is scoped to the designated private state path.
    import fcntl
    lock_path = args.state.with_name(args.state.name + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not args.state.is_symlink())
        prior = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else empty()
        collect_and_save(config, history, prior, args)


def collect_and_save(config, history, prior, args):
    # Reuse the production HTTPS/robots policy; no independent transport.
    sys.path.insert(0, str(ROOT / "automation/concerts"))
    from source_evidence_probe import safe_fetch
    cache = {}
    def save(state):
        fd, tmp = tempfile.mkstemp(dir=args.state.parent, prefix=".archive-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(state, file, ensure_ascii=False, sort_keys=True)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, args.state)
            dirfd = os.open(args.state.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    state, report = cycle(config, history, prior, today=args.as_of,
                          fetch=lambda url: safe_fetch(url, cache), limit=args.limit,
                          checkpoint=save)
    save(state)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
