"""Read-only, secretless Chromium evidence for the *signed public* festival set.

This program runs in a separate GitHub Actions job with contents:read, a
credential-free checkout and no private intake token. The publisher treats
the resulting HTML as untrusted input and independently validates each field.
Never choose targets from a private patch, from HTML links, or from CLI URLs.
"""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor
import os
import re
from datetime import datetime, date
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import sys

_AUTOMATION_DIR = str(Path(__file__).resolve().parents[1] / "festival-automation")
if _AUTOMATION_DIR not in sys.path:
    sys.path.insert(0, _AUTOMATION_DIR)

from dns_pinned_https import safe_public_url, fetch_public_html, OfficialHTMLSizeError
from grossesondes_archived_html_intake import organizer_homepage
from grossesondes_official_browser_probe import rendered_html, BrowserEvidenceError
from grossesondes_existing_official_updates import (
    linked_pages, page, signed_rotation, signed_historical_programme_audit,
    historical_programme_links, literal_reservation_button_leads,
)

SCHEMA = "grossesondes.browser-official-evidence.v1"
MAX_ENTRIES = 8
MAX_LINKS_PER_SITE = 2
MAX_BYTES = 1_400_000
MAX_RAW_PROBES = 48
MAX_FAILURE_SLOTS = 5


def _eligible_url(row):
    url = row.get("officialSite") if isinstance(row, dict) else None
    return url if safe_public_url(url) and organizer_homepage(url) else None


def _rotate(items, slot, count):
    if not items or count <= 0:
        return []
    items = sorted(items, key=lambda pair: pair[0])
    start = (slot * max(1, count)) % len(items)
    return [items[(start + i) % len(items)] for i in range(min(count, len(items)))]


def signed_targets(published, history, today, slot, limit=MAX_ENTRIES, *,
                   quotas=(4, 3, 1)):
    """Prioritize unlocated current editions, then rotate archived origins."""
    if (not isinstance(published, dict) or published.get("schema") != 1
            or not isinstance(published.get("festivals"), list)
            or not isinstance(history, dict) or history.get("schema") != 2
            or not isinstance(history.get("knownFestivals"), list)
            or type(slot) is not int or slot < 0
            or type(limit) is not int or not 1 <= limit <= MAX_ENTRIES):
        raise ValueError("Invalid signed festival inputs")
    unlocated, located, archived = [], [], []
    published_slugs = set()
    for row in published["festivals"]:
        if not isinstance(row, dict) or not isinstance(row.get("slug"), str):
            continue
        published_slugs.add(row["slug"])
        url = _eligible_url(row)
        start = row.get("startDate")
        edition = row["slug"].rsplit("-", 1)[-1]
        if not url:
            continue
        if isinstance(start, str):
            try:
                # The signed catalogue is authoritative, but a finished
                # edition cannot consume scarce future-browser slots.
                if date.fromisoformat(start) < today:
                    continue
            except ValueError:
                continue
        elif start is None:
            if not (edition.isdigit() and len(edition) == 4
                    and int(edition) >= today.year):
                continue
        else:
            continue
        if (row.get("lat") is None or row.get("lon") is None
                or row.get("showOnMap") is not True):
            unlocated.append((row["slug"], url))
        else:
            # Geolocated festivals still announce lineup, prices, cancellations.
            located.append((row["slug"], url))
    for row in history["knownFestivals"]:
        url = _eligible_url(row)
        if not url or not isinstance(row.get("slug"), str):
            continue
        old_year = row.get("lastKnownYear")
        if type(old_year) is not int or not 2024 <= old_year <= today.year:
            continue
        next_year = max(today.year + 1, old_year + 1)
        if row["slug"] + "-" + str(next_year) not in published_slugs:
            archived.append((row["slug"], url))
    # Every two daily cycles rotate all three cohorts. Never starve
    # already-located editions of lineup/price/cancellation rechecks.
    groups = (unlocated, located, archived)
    result = []
    seen = set()
    for group, quota in zip(groups, quotas):
        for _slug, url in _rotate(group, slot, min(limit - len(result), quota)):
            if url not in seen:
                result.append(url)
                seen.add(url)
    # If a cohort is empty or duplicates another official origin, spend
    # spare capacity on the other cohorts rather than wasting a browser slot.
    for group in groups:
        if len(result) >= limit:
            break
        for _slug, url in _rotate(group, slot + 1, len(group)):
            if url not in seen:
                result.append(url)
                seen.add(url)
                if len(result) >= limit:
                    break
    return result


def prioritize_unavailable(published, history, today, slot, *,
                           event_name="", fetch=fetch_public_html, rotation_tick=None):
    """Use ordinary HTTPS probes of the Publisher's own signed batch.

    All probes run in the secretless job. Failures only prioritize ordinary
    browser navigation; they cannot authorize an unsigned URL or publication.
    Leave at least three slots for the rotating cohorts, including archives.
    """
    rotation = slot if rotation_tick is None else rotation_tick
    baseline = signed_targets(published, history, today, rotation)
    budget = MAX_RAW_PROBES if event_name == "push" else 24
    candidates = [
        url for url, _ in signed_rotation(
            published, today.isoformat(), limit=budget, tick=slot)
        if _eligible_url({"officialSite": url}) == url
    ]
    # A successful HTTP response without navigable links can be a dynamic
    # shell. Prioritize these only for explicitly incomplete signed lineups.
    # Ordinary HTTP failures retain precedence and the same slot budget.
    incomplete = {row.get("officialSite") for row in published["festivals"]
                  if isinstance(row, dict) and "bands" in row
                  and row.get("bands") in (None, 0) and not row.get("lineup")}
    dated_incomplete = {row.get("officialSite") for row in published["festivals"]
                        if isinstance(row, dict) and row.get("officialSite") in incomplete
                        and row.get("startDate") and row.get("endDate")}
    # A periodic date-review slot can also need a browser root, even
    # when the signed edition already has valid coordinates.
    from undated_ticket_calendar_review import undated_vendor_targets
    undated = {row["officialSite"]: row for row in published["festivals"]
               if isinstance(row, dict) and row.get("officialSite")
               and row.get("status") == "Dates à venir"
               and row.get("startDate") is None and row.get("endDate") is None
               and not row.get("cancelled")}
    # A real raw CMS action rejected solely by its HTML context may be
    # visible after the browser constructs the DOM. Reserve at most one
    # existing priority slot for a signed dated edition still missing GPS.
    ticket_context_candidates = {row.get("officialSite")
        for row in published["festivals"] if isinstance(row, dict)
        and row.get("startDate") and row.get("endDate")
        and row.get("lat") is None and row.get("lon") is None
        and not row.get("cancelled") and row.get("status") not in ("Annulé", "Reporté")}

    def probe(url):
        try:
            html = fetch(url)
            parsed = page(html)
            if (slot % 3 == 1 and url in undated
                    and undated_vendor_targets(undated[url], html, today.isoformat()) == set()):
                return "undated_ticket_linkless"
            if url in ticket_context_candidates:
                diagnostic = {}
                literal_reservation_button_leads(html, diagnostic=diagnostic)
                if (diagnostic["literal_actions"] > 0
                        and diagnostic["literal_actions"] == diagnostic["rejected_context"]
                        and not diagnostic["accepted_targets"]):
                    return "ticket_context_rejected"
            if url in incomplete and not linked_pages(url, parsed, prefer_programme=True):
                return "linkless"
            return "ok"
        except OfficialHTMLSizeError:
            return "oversized_roster" if url in dated_incomplete else "unavailable"
        except (OSError, TimeoutError, ValueError, UnicodeError, TypeError):
            return "unavailable"
    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(zip(candidates, pool.map(probe, candidates)))
    failures = [url for url, state in outcomes if state in ("unavailable", "oversized_roster")]
    oversized = {url for url, state in outcomes if state == "oversized_roster"}
    linkless = [url for url, state in outcomes if state == "linkless"]
    # Stable daily rotation through unavailable sites; do not repeatedly
    # select the first five when more than five require browser recovery.
    # Prioritize genuinely unlocated future editions among actual failures,
    # without starving located editions' updates. Keep the same five-slot
    # failure budget, and rotate within each cohort (not a named allowlist).
    unlocated = {row.get("officialSite") for row in published["festivals"]
                 if isinstance(row, dict)
                 and (row.get("lat") is None or row.get("lon") is None)}
    missing_geo = [(url, url) for url in failures if url in unlocated]
    other = [(url, url) for url in failures if url not in unlocated]
    geo_quota = min(len(missing_geo), MAX_FAILURE_SLOTS - min(2, len(other)))
    def failure_cohort(group, quota):
        # Oversized signed editions with missing rosters need browser proof
        # before the Publisher can spend its sitemap slot. Alternate one
        # priority slot per existing cohort with a complete ordinary rotation.
        # Retain the quotas, and advance the ordinary rotation once per pair
        # so alternating passes cannot skip part of a cohort indefinitely.
        priority = [pair for pair in group if pair[1] in oversized]
        if not priority or quota <= 0:
            return [url for _, url in _rotate(group, rotation, quota)]
        pair_tick = rotation // 2
        chosen = [url for _, url in _rotate(group, pair_tick, quota)]
        if rotation % 2:
            preferred = _rotate(priority, pair_tick, 1)[0][1]
            if preferred not in chosen:
                chosen[-1] = preferred
        return chosen

    selected = failure_cohort(missing_geo, geo_quota)
    selected += failure_cohort(other, MAX_FAILURE_SLOTS - len(selected))
    selected += [url for _, url in _rotate(
        [(url, url) for url in linkless], rotation, MAX_FAILURE_SLOTS - len(selected))]
    calendar_roots = [url for url, state in outcomes if state == "undated_ticket_linkless"]
    if calendar_roots:
        preferred = _rotate([(url, url) for url in calendar_roots], rotation, 1)[0][1]
        if preferred not in selected:
            # One existing priority slot, never a ninth browser root.
            # Ordinary failure rotation resumes on the other two ticks.
            if len(selected) == MAX_FAILURE_SLOTS:
                selected[-1] = preferred
            else:
                selected.append(preferred)
    context_roots = [url for url, state in outcomes if state == "ticket_context_rejected"]
    if context_roots and not calendar_roots:
        preferred = _rotate([(url, url) for url in context_roots], rotation, 1)[0][1]
        if preferred not in selected:
            # Reuse the same priority quota. Reserve the existing rotating
            # cohort slots below, and never displace a calendar-priority root.
            if len(selected) == MAX_FAILURE_SLOTS:
                selected[-1] = preferred
            else:
                selected.append(preferred)
    if not selected:
        return baseline, len(candidates), len(failures)
    # Reserve one rotating root from each cohort before filling spare
    # capacity. In particular, a full unlocated cohort must not displace
    # the archive root merely because baseline was completed with fallbacks.
    reserved = signed_targets(published, history, today, rotation, limit=3,
                              quotas=(1, 1, 1))
    for url in reserved + baseline:
        if len(selected) >= MAX_ENTRIES:
            break
        if url not in selected:
            selected.append(url)
    return selected, len(candidates), len(failures)



_PROGRAMME_ROUTE = re.compile(
    r"/(?:lineup|line-up|programmation|programme|program|artists|artistes)/?$", re.I)


def _is_programme_href(href):
    if not isinstance(href, str) or not 0 < len(href) <= 500:
        return False
    try:
        return bool(_PROGRAMME_ROUTE.search("/" + urlsplit(href).path.lstrip("/")))
    except ValueError:
        return False


class _AnchorInventory(HTMLParser):
    """Diagnostic only: count markup anchors, including non-visible ones."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors = self.programmes = 0

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if isinstance(href, str) and href:
            self.anchors = min(10000, self.anchors + 1)
            if _is_programme_href(href):
                self.programmes = min(10000, self.programmes + 1)


def programme_link_inventory(html, parsed, selected):
    """Only fixed bounded counts, never hrefs, content or extra authority."""
    raw = _AnchorInventory()
    raw.feed(html)
    raw.close()
    return {
        "markup_anchors": raw.anchors,
        "markup_programme_anchors": raw.programmes,
        "parsed_anchors": min(10000, len(parsed.links)),
        "parsed_programme_anchors": min(10000, sum(
            _is_programme_href(href) for href, _ in parsed.links)),
        "selected_links": len(selected),
        "selected_programme_links": sum(_is_programme_href(link) for link in selected),
    }


def collect(urls, renderer=rendered_html, *, diagnostics=None,
            published=None, today=None, audit_tick=None, audit_fetch=fetch_public_html):
    """Visit signed roots and at most two bounded link reads per root."""
    result, seen = [], set()
    audit_budget = 1
    if diagnostics is None:
        diagnostics = []
    def record_ticket_context(html, detail):
        counts = {}
        literal_reservation_button_leads(html, diagnostic=counts)
        if counts["cms_action_buttons"]:
            # Numeric review-only telemetry; no vendor URL or HTML here.
            detail["literal_reservation_button_review"] = counts

    for url in urls:
        if url in seen:
            continue
        if not _eligible_url({"officialSite": url}):
            raise ValueError("Unsafe signed browser target")
        try:
            html = renderer(url)
            if (not isinstance(html, str)
                    or not 0 < len(html.encode("utf-8")) <= MAX_BYTES):
                diagnostics.append({"url": url, "status": "invalid_bounded_dom"})
                continue
            result.append({"officialSite": url, "sha256": sha256(
                html.encode("utf-8")).hexdigest(), "html": html})
            seen.add(url)
            diagnostics.append({"url": url, "status": "root_rendered",
                                "bytes": len(html.encode("utf-8"))})
            record_ticket_context(html, diagnostics[-1])
            # A link is only a bounded research target discovered in CURRENT
            # same-host rendered HTML; it cannot grant publication authority.
            parsed = page(html, rendered=True)
            links = linked_pages(url, parsed, prefer_programme=True)[:MAX_LINKS_PER_SITE]
            # Log inventories only on linkless roots. Never use them to
            # select hidden links or to grant publication authority.
            if not links:
                diagnostics[-1].update(programme_link_inventory(html, parsed, links))
            # A completely linkless signed root may use its two otherwise
            # unused link reads for one signed audit page and one programme.
            # This is navigation only; never recurse or render a guessed URL.
            if not parsed.links and audit_budget and isinstance(published, dict):
                audit = signed_historical_programme_audit(
                    url, published.get("festivals", []), today, audit_tick)
                if audit and audit not in seen:
                    audit_budget -= 1
                    detail = {"url": url, "link_slot": 1, "role": "historical_navigation"}
                    try:
                        audit_html = audit_fetch(audit)
                        links = historical_programme_links(audit, audit_html)[:1]
                        if links:
                            result.append({"officialSite": audit, "sha256": sha256(
                                audit_html.encode("utf-8")).hexdigest(), "html": audit_html})
                            seen.add(audit)
                        diagnostics.append(dict(detail, status=(
                            "audit_programme_found" if links else "audit_no_programme")))
                    except Exception as exc:
                        links = []
                        reason = ("http_429" if getattr(exc, "status_code", None) == 429
                                  else "audit_unavailable")
                        diagnostics.append(dict(detail, status=reason))
                    # The audit read spent one of the two link slots.
                    first_link_slot = 2
                else:
                    first_link_slot = 1
            else:
                first_link_slot = 1
            for index, link in enumerate(links, first_link_slot):
                # Never disclose an untrusted discovered URL in diagnostics.
                detail = {"url": url, "link_slot": index,
                          "role": "programme" if re.search(
                              r"/(?:lineup|line-up|programmation|programme|program|artists|artistes)/?$",
                              link, re.I) else "other"}
                if link in seen:
                    diagnostics.append(dict(detail, status="link_already_seen"))
                    continue
                if safe_public_url(link) is None:
                    diagnostics.append(dict(detail, status="unsafe_destination"))
                    continue
                seen.add(link)
                try:
                    linked = renderer(link)
                    if (not isinstance(linked, str)
                            or not 0 < len(linked.encode("utf-8")) <= MAX_BYTES):
                        diagnostics.append(dict(detail, status="invalid_bounded_dom"))
                        continue
                    result.append({"officialSite": link, "sha256": sha256(
                        linked.encode("utf-8")).hexdigest(), "html": linked})
                    diagnostics.append(dict(detail, status="link_rendered",
                                            bytes=len(linked.encode("utf-8"))))
                    record_ticket_context(linked, diagnostics[-1])
                except Exception as exc:
                    reason = exc.reason if isinstance(exc, BrowserEvidenceError) else (
                        "network_error" if isinstance(exc, OSError) else
                        "invalid_evidence" if isinstance(exc, ValueError) else "browser_error")
                    diagnostics.append(dict(detail, status=reason))
                    # Do not consume another link request after an explicit 429.
                    if reason == "http_429":
                        break
                    continue
        except Exception as exc:
            # Log only the already signed URL and fixed error categories, not
            # exception text, response HTML, redirected URLs or credentials.
            reason = exc.reason if isinstance(exc, BrowserEvidenceError) else (
                "network_error" if isinstance(exc, OSError) else
                "invalid_evidence" if isinstance(exc, ValueError) else "browser_error")
            diagnostics.append({"url": url, "status": reason})
            continue
    return {"schema": SCHEMA, "entries": result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--published", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    now = datetime.now(ZoneInfo("Europe/Paris"))
    published = json.loads(args.published.read_text(encoding="utf-8"))
    history = json.loads(args.history.read_text(encoding="utf-8"))
    slot = now.date().toordinal() * 2 + (now.hour >= 15)
    # Repeated pushes/retries in the same half-day must not select the
    # same scarce browser slots. Keep the raw batch anchored to its date.
    run_number = os.environ.get("GITHUB_RUN_NUMBER", "")
    rotation = int(run_number) if re.fullmatch(r"[0-9]{1,10}", run_number) else slot
    targets, raw_probed, raw_unavailable = prioritize_unavailable(
        published, history, now.date(), slot,
        event_name=os.environ.get("GITHUB_EVENT_NAME", ""), rotation_tick=rotation)
    print("SIGNED_BROWSER_RAW_PROBES:", raw_probed)
    print("SIGNED_BROWSER_RAW_UNAVAILABLE:", raw_unavailable)
    diagnostics = []
    report = collect(targets, diagnostics=diagnostics, published=published,
                     today=now.date().isoformat(), audit_tick=slot)
    print("SIGNED_BROWSER_ROTATION:", rotation)
    print("SIGNED_BROWSER_DIAGNOSTICS:", json.dumps(diagnostics, ensure_ascii=True))
    report["date"] = now.date().isoformat()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False) + "\n", encoding="utf-8")
    print("SIGNED_BROWSER_TARGETS:", len(targets))
    roots = sum(entry["officialSite"] in targets for entry in report["entries"])
    print("SIGNED_BROWSER_ROOT_SUCCESSES:", roots)
    print("SIGNED_BROWSER_ROOT_UNAVAILABLE:", len(targets) - roots)
    print("SIGNED_BROWSER_LINK_SUCCESSES:", len(report["entries"]) - roots)
    print("SIGNED_BROWSER_SUCCESSES:", len(report["entries"]))


if __name__ == "__main__":
    main()
