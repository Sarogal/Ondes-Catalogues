"""Private exhaustive inventory: reconcile EVERY national candidate with real stages.

Offline only. Names, evidence and intermediate municipal leads stay in the
private intake branch. This report never authorizes a publication or web fetch.
"""
import argparse
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from national_generic_publisher_funnel import dossier_edition_title

SCHEMA = "grossesondes.national-blocker-inventory-private.v1"
REPORTS = {
    "discovery": "national-festival-discovery-review.json",
    "editorial": "national-festival-editorial-review.json",
    "funnel": "national-festival-generic-publisher-funnel.json",
    "handoff": "national-festival-publisher-handoff.json",
    "municipal": "national-municipal-pages-review.json",
    "concerts": "concert-tour-referrals.json",
}


def _name(value):
    if not isinstance(value, str):
        return ""
    folded = unicodedata.normalize("NFKD", value.casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", re.sub(r"\s+20[2-4][0-9]$", "", folded)))


def _index(rows, key):
    if not isinstance(rows, list):
        raise ValueError("Missing private stage rows")
    out = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get(key), str) or row[key] in out:
            raise ValueError("Invalid or duplicate private dossier")
        out[row[key]] = row
    return out


def _patch_only_leads(patch, catalogue, today):
    """Include unadmitted private patch leads without trusting their claims.

    A deferred item can document an unannounced edition, unresolved geolocation
    or an archival mismatch. None is a publisher approval. Never limit names,
    genres, sites or organizers to a preapproved registry.
    """
    if patch is None:
        return []
    if (not isinstance(patch, dict)
            or patch.get("schema") != "grossesondes.patch.v1"
            or patch.get("generated_at") != today
            or patch.get("safe_to_publish") is not False):
        raise ValueError("Unsafe or stale private patch")
    if (not isinstance(patch.get("deferred"), list)
            or not isinstance(patch.get("additions"), list)
            or len(patch["deferred"]) > 10000
            or len(patch["additions"]) > 2000):
        raise ValueError("Invalid private patch entries")
    known_slugs = {
        r.get("slug") for r in catalogue["festivals"] if isinstance(r, dict)
    }
    extra = {}
    for entry, kind in (
        *((row, "PRIVATE_ADDITION_NOT_PUBLISHED") for row in patch["additions"]),
        *((row, "DEFERRED_RESEARCH_ONLY") for row in patch["deferred"]),
    ):
        if not isinstance(entry, dict):
            raise ValueError("Malformed private patch item")
        slug = entry.get("slug")
        if slug is None:
            # A field-level research note can lack a distinct festival identity.
            continue
        if (not isinstance(slug, str)
                or re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) is None):
            raise ValueError("Unsafe private patch slug")
        if slug in known_slugs:
            continue
        record = extra.setdefault(slug, {
            "slug": slug,
            "name_hint": (entry.get("name") if isinstance(entry.get("name"), str)
                          else slug.replace("-", " ")),
            "record_kinds": [],
            "issues_review_only": [],
            "sources_review_only": [],
            "publication_authorized": False,
            "independent_publisher_recheck_completed": False,
            "editorial_fit": "UNASSESSED_BY_AUTOMATION",
        })
        if kind not in record["record_kinds"]:
            record["record_kinds"].append(kind)
        issue = entry.get("issue")
        if isinstance(issue, str) and len(issue) <= 2000:
            if issue not in record["issues_review_only"]:
                record["issues_review_only"].append(issue)
        # These are clues only, never authorization for HTTP fetches.
        sources = entry.get("sources", [])
        if isinstance(sources, list):
            for source in sources[:12]:
                if (isinstance(source, str) and len(source) <= 1200
                        and source not in record["sources_review_only"]):
                    record["sources_review_only"].append(source)
    return sorted(extra.values(), key=lambda row: row["slug"])


MUNICIPAL_HISTORY_PATH = "automation-intake/grossesondes/national-municipal-pages-review.json"
MAX_HISTORIC_STATES = 24
MAX_MUNICIPAL_AGE_DAYS = 45


def municipal_git_history(intake, today):
    """Read bounded private git history locally; never access the network.

    The public runner already checks out the private intake branch with
    fetch-depth=0. Source rotations MUST NOT erase candidates encountered in
    a previous pass. Prior JSON is research only, never publisher proof.
    """
    root = intake.parents[1]
    try:
        listing = subprocess.run(
            ["git", "-C", str(root), "log", "-n", str(MAX_HISTORIC_STATES),
             "--format=%H", "--", MUNICIPAL_HISTORY_PATH],
            capture_output=True, text=True, timeout=8, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Private municipal history unavailable") from exc
    if listing.returncode != 0:
        raise ValueError("Cannot inspect private municipal history")
    out = []
    for sha in listing.stdout.splitlines()[:MAX_HISTORIC_STATES]:
        if not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise ValueError("Invalid private git history SHA")
        try:
            item = subprocess.run(
                ["git", "-C", str(root), "show",
                 sha + ":" + MUNICIPAL_HISTORY_PATH],
                capture_output=True, text=True, timeout=8, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Private municipal historical snapshot unavailable") from exc
        if item.returncode != 0 or len(item.stdout) > 1500000:
            # Old revision can delete or replace the file; never trust it.
            continue
        try:
            report = json.loads(item.stdout)
            as_of = date.fromisoformat(report.get("as_of", ""))
        except (ValueError, TypeError, AttributeError):
            continue
        if (report.get("schema")
                != "grossesondes.national-municipal-pages-private.v1"
                or report.get("review_only") is not True
                or report.get("publication_authorized") is not False):
            continue
        if (as_of <= date.fromisoformat(today)
                and (date.fromisoformat(today) - as_of).days
                <= MAX_MUNICIPAL_AGE_DAYS):
            out.append(report)
    return out


ROUTE_REPORTS = {
    "openagenda": ("national-openagenda-linked-edition-review.json",
                   "grossesondes.national-openagenda-linked-private.v1"),
    "primary_domain": ("national-generic-primary-date-review.json",
                       "grossesondes.national-generic-domain-dates-private.v1"),
}


def route_observations(reports, today, ids):
    """Private diagnostic join only; missing observations mean not checked.
    
    Never accept stale data as a current verification, or use an absence of
    evidence to exclude an event. Multiple URLs may belong to one dossier.
    Only bounded status codes are copied; no HTML or source text is exposed.
    """
    result = {}
    for route, report in reports.items():
        if (route not in ROUTE_REPORTS or not isinstance(report, dict)
                or report.get("schema") != ROUTE_REPORTS[route][1]
                or report.get("as_of") != today
                or report.get("review_only") is not True
                or report.get("safe_to_publish") is not False
                or report.get("publication_authorized") is not False
                or not isinstance(report.get("rows"), list)
                or len(report["rows"]) > 4):
            raise ValueError("Invalid private route diagnostics")
        for row in report["rows"]:
            if (not isinstance(row, dict)
                    or row.get("dossier_id") not in ids
                    or row.get("review_only") is not True
                    or row.get("publication_authorized") is not False):
                raise ValueError("Invalid private route diagnostics")
            codes = {}
            for field in ("status", "diagnostic_code", "diagnostic_surface"):
                value = row.get(field)
                if value is not None:
                    if (not isinstance(value, str) or
                            not re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", value)):
                        raise ValueError("Invalid private route diagnostics")
                    codes[field] = value
            if "status" not in codes:
                raise ValueError("Invalid private route diagnostics")
            item = dict(route=route, **codes)
            found = result.setdefault(row["dossier_id"], [])
            if item not in found:
                found.append(item)
    return result


def persistent_openagenda_observations(state, dossiers, today):
    """Join recent private attempts by exact current source URL, not names.

    Last attempt status is diagnostic only: rate limiting and lack of proof
    never become a definitive exclusion. No URLs or proof digest are copied.
    """
    if state is None:
        return {}
    if not isinstance(state, dict) or state.get("schema") != "grossesondes.source-watch.v1":
        raise ValueError("Invalid private route diagnostics")
    saved = state.get("national_openagenda_linked_first_party_observations_private", {})
    if not isinstance(saved, dict) or len(saved) > 200:
        raise ValueError("Invalid private route diagnostics")
    current = date.fromisoformat(today)
    result = {}
    for dossier in dossiers:
        for source in dossier.get("sources", []):
            if not isinstance(source, dict) or source.get("kind") != "OPENAGENDA_PUBLIC_RESEARCH_ONLY":
                continue
            url = source.get("url")
            entry = saved.get(url) if isinstance(url, str) else None
            if not isinstance(entry, dict):
                continue
            try:
                checked = date.fromisoformat(entry.get("lastChecked"))
            except (ValueError, TypeError):
                continue
            if not 0 <= (current - checked).days <= 7:
                continue
            status = entry.get("lastResultStatus")
            if not isinstance(status, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", status):
                continue
            item = {"route": "openagenda", "last_checked": checked.isoformat(), "status": status}
            for key, field in (("lastProfessionalStatus", "professional_status"),
                               ("lastProfessionalDetailStatus", "professional_detail_status"),
                               ("lastBrandDomainStatus", "brand_domain_status")):
                code = entry.get(key)
                if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", code):
                    item[field] = code
            found = result.setdefault(dossier["id"], [])
            if item not in found:
                found.append(item)
    return result


def build_inventory(reports, catalogue, today, patch=None, municipal_history=(),
                    route_reports=None, watch_state=None):
    if (not isinstance(catalogue, dict) or catalogue.get("schema") != 1
            or not isinstance(catalogue.get("festivals"), list)):
        raise ValueError("Signed public catalogue required")
    for name, report in reports.items():
        if (not isinstance(report, dict) or report.get("as_of") != today
                or report.get("review_only") is not True
                or report.get("publication_authorized") is not False):
            raise ValueError("Missing, stale or unsafe " + name)
    dis = reports["discovery"]
    rows = dis.get("dossiers")
    if not isinstance(rows, list) or len(rows) > 200:
        raise ValueError("Unbounded private discovery")
    editorial = _index(reports["editorial"].get("dossiers"), "id")
    funnel = _index(reports["funnel"].get("dossiers"), "dossier_id")
    handoff = _index(reports["handoff"].get("dossiers"), "id")
    ids = [d.get("id") for d in rows if isinstance(d, dict)]
    if (len(ids) != len(rows) or len(set(ids)) != len(ids)
            or set(ids) != set(editorial) or set(ids) != set(funnel)
            or set(ids) != set(handoff)):
        raise ValueError("National dossier lost between stages")
    existing = set()
    for row in catalogue["festivals"]:
        if not isinstance(row, dict):
            raise ValueError("Malformed public festival")
        # A signed undated edition is an EXACT public edition only when
        # its year is explicit and agrees in BOTH name and slug. Keep this
        # identity rule in parity with national_generic_publisher_funnel's
        # _published_year; no date or map pin is invented here.
        start = row.get("startDate")
        if start is None:
            if (row.get("endDate") is None
                    and row.get("status") == "Dates à venir"
                    and isinstance(row.get("name"), str)
                    and isinstance(row.get("slug"), str)):
                name_year = re.search(r"(?<!\d)(20[2-4]\d)$", row["name"])
                slug_year = re.search(r"-(20[2-4]\d)$", row["slug"])
                if (name_year and slug_year and
                        name_year.group(1) == slug_year.group(1)):
                    existing.add((_name(row["name"]), int(name_year.group(1))))
            continue
        if not isinstance(start, str) or not re.fullmatch(r"20[2-4][0-9]-[01][0-9]-[0-3][0-9]", start):
            raise ValueError("Malformed public edition date")
        existing.add((_name(row.get("name")), int(start[:4])))
    referrals = {}
    from festival_to_concerts_handoff import MAX_LEADS, SCHEMA as inbox_schema, retained_referral
    inbox = reports["concerts"]
    leads = inbox.get("referrals", [])
    if not isinstance(leads, list) or len(leads) > MAX_LEADS:
        raise ValueError("Unmatched concert referral")
    retained = 0
    seen = set()
    for ref in leads:
        if not isinstance(ref, dict):
            raise ValueError("Unmatched concert referral")
        if "referralId" in ref:
            key = ref["referralId"]
            if not isinstance(key, str) or key in seen:
                raise ValueError("Unmatched concert referral")
            seen.add(key)
        if ref.get("dossierId") not in ids:
            # Pagination and the Concerts inbox have independent lifetimes.
            # A retained lead neither creates a dossier nor counts as fresh.
            if inbox.get("schema") != inbox_schema or not retained_referral(ref, today):
                raise ValueError("Unmatched concert referral")
            retained += 1
            continue
        referrals.setdefault(ref["dossierId"], []).append(ref.get("classification"))
    route_checks = route_observations(route_reports or {}, today, set(ids))
    persisted_checks = persistent_openagenda_observations(watch_state, rows, today)
    output = []
    for d in rows:
        ident = d["id"]
        title, year = d.get("name_hint"), d.get("edition_year_hint")
        if not isinstance(title, str) or not title or type(year) is not int:
            raise ValueError("Unnamed or undated national identity")
        e, f, h = editorial[ident], funnel[ident], handoff[ident]
        published = (_name(dossier_edition_title(d)), year) in existing
        if published != (f.get("status") == "EXACT_EDITION_IN_PUBLIC_SNAPSHOT"):
            raise ValueError("Publisher funnel/public snapshot mismatch")
        sources = d.get("sources")
        if not isinstance(sources, list) or len(sources) > 12:
            raise ValueError("Invalid dossier source list")
        observation = e.get("primary_observation")
        dates_seen = bool(isinstance(observation, dict)
                          and observation.get("dates_visible_in_primary") is True)
        blockers = e.get("missing_checks", [])
        if not isinstance(blockers, list) or not all(isinstance(x, str) for x in blockers):
            raise ValueError("Invalid editorial blockers")
        output.append({
            "id": ident, "name": title, "edition_year": year,
            "city_hint": d.get("city_hint"), "region_hint": d.get("region_hint"),
            "sources_review_only": [
                {"kind": s.get("kind"), "url": s.get("url")}
                for s in sources if isinstance(s, dict)
            ],
            "primary_edition_dates_observed": dates_seen,
            "first_party_date_hint_review_only": ({
                "start": observation.get("start_date_hint"),
                "end": observation.get("end_date_hint"),
            } if dates_seen else None),
            "editorial_status": e.get("status"),
            "editorial_missing_checks": sorted(set(blockers)),
            "location_enrichment_only": [
                b for b in blockers if b == "coordinates_review"
            ],
            "publisher_funnel_status": f.get("status"),
            "handoff_status": h.get("status"),
            "in_signed_public_catalogue": published,
            "generic_proposal_missing": (
                not published and f.get("status") == "NO_GENERIC_PUBLISHER_PROPOSAL"
            ),
            "first_party_dates_without_generic_proposal": (
                dates_seen and not published
                and f.get("status") == "NO_GENERIC_PUBLISHER_PROPOSAL"
            ),
            "concert_referral_types": referrals.get(ident, []),
            "independent_publisher_recheck_completed": (
                f.get("independent_publisher_recheck_completed") is True
            ),
            "editorial_fit": "UNASSESSED_BY_AUTOMATION",
            "current_route_observations_review_only": route_checks.get(ident, []),
            "recent_persisted_route_attempts_review_only": persisted_checks.get(ident, []),
            "publication_authorized": False,
        })
    names = {(_name(d["name"]), d["edition_year"]) for d in output}
    extra, seen = [], set()
    current_municipal = 0
    if len(municipal_history) > MAX_HISTORIC_STATES:
        raise ValueError("Unbounded municipal history")
    for report_idx, municipal_report in enumerate(
            (reports["municipal"], *municipal_history)):
        if (not isinstance(municipal_report, dict)
                or municipal_report.get("schema")
                   != "grossesondes.national-municipal-pages-private.v1"
                or municipal_report.get("review_only") is not True
                or municipal_report.get("publication_authorized") is not False
                or not isinstance(municipal_report.get("rows"), list)):
            raise ValueError("Unsafe private historical municipal report")
        as_of = date.fromisoformat(municipal_report.get("as_of", ""))
        delta = (date.fromisoformat(today) - as_of).days
        if delta < 0 or delta > MAX_MUNICIPAL_AGE_DAYS:
            continue
        for site in municipal_report["rows"]:
            for field in ("unknown_music_links_review_only",
                          "untyped_event_links_review_only"):
                for item in site.get(field, []):
                    title, url = item.get("title_hint"), item.get("detail_url_review_only")
                    if not isinstance(title, str) or not isinstance(url, str):
                        raise ValueError("Invalid intermediate municipal lead")
                    key = (_name(title), url)
                    if key in seen or (_name(title), int(
                            re.search(r"20[2-4][0-9]", title).group())
                            if re.search(r"20[2-4][0-9]", title) else -1) in names:
                        continue
                    seen.add(key)
                    extra.append({
                        "name": title, "source_url_review_only": url,
                        "index_url_review_only": item.get("index_url_review_only"),
                        "parent_dossier_id": site.get("dossier_id"),
                        "qualification": item.get("classification"),
                        "source_snapshot_as_of": municipal_report["as_of"],
                        "publication_authorized": False,
                    })
                    if report_idx == 0:
                        current_municipal += 1

    patch_leads = _patch_only_leads(patch, catalogue, today)
    counts = Counter(r["publisher_funnel_status"] for r in output)
    return {
        "schema": SCHEMA, "as_of": today, "review_only": True,
        "safe_to_publish": False, "publication_authorized": False,
        "publications": 0,
        "dossiers_count": len(output),
        "dossiers_without_generic_proposal": counts["NO_GENERIC_PUBLISHER_PROPOSAL"],
        "dossiers_already_in_public_snapshot": counts["EXACT_EDITION_IN_PUBLIC_SNAPSHOT"],
        "dossiers_with_first_party_dates_without_proposal": sum(
            r["first_party_dates_without_generic_proposal"] for r in output),
        "unpublished_dossiers_with_current_route_observations": sum(
            r["generic_proposal_missing"] and bool(r["current_route_observations_review_only"])
            for r in output),
        "unpublished_dossiers_with_recent_route_attempts": sum(
            r["generic_proposal_missing"] and bool(r["recent_persisted_route_attempts_review_only"]
                                                    or r["current_route_observations_review_only"])
            for r in output),
        "unpublished_dossiers_with_professional_rate_limit": sum(
            r["generic_proposal_missing"] and any(
                x.get("professional_status") == "PROFESSIONAL_RATE_LIMITED"
                for x in r["recent_persisted_route_attempts_review_only"])
            for r in output),
        "unpublished_dossiers_with_brand_domain_attempt": sum(
            r["generic_proposal_missing"] and any(
                x.get("brand_domain_status") in (
                    "BRAND_DOMAIN_RATE_LIMITED", "BRAND_DOMAIN_OR_EDITION_UNPROVEN",
                    "FIRST_PARTY_BRAND_EDITION_REVIEW_ONLY")
                for x in r["recent_persisted_route_attempts_review_only"])
            for r in output),
        "retained_concert_referrals_outside_queue": retained,
        "unpublished_dossiers_with_tour_referral": sum(
            r["generic_proposal_missing"] and "EXPLICIT_TOURING_CONCERT_STOP" in r["concert_referral_types"]
            for r in output),
        "municipal_intermediate_leads_count": len(extra),
        "municipal_current_cycle_leads_count": current_municipal,
        "municipal_historical_carryover_count": len(extra) - current_municipal,
        "patch_only_unpublished_references_count": len(patch_leads),
        "total_named_leads": len(output) + len(extra) + len(patch_leads),
        "dossiers": output, "municipal_intermediate_leads": extra,
        "patch_only_unpublished_references": patch_leads,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--intake", type=Path, required=True)
    p.add_argument("--catalog", type=Path, required=True)
    args = p.parse_args()
    today = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    reports = {name: json.loads((args.intake / file).read_text(encoding="utf-8"))
               for name, file in REPORTS.items()}
    catalogue = json.loads(args.catalog.read_text(encoding="utf-8"))
    private_patch = json.loads((args.intake / f"patch-{today}.json").read_text(
        encoding="utf-8"))
    municipal_history = municipal_git_history(args.intake, today)
    route_reports = {name: json.loads((args.intake / file).read_text(encoding="utf-8"))
                     for name, (file, _) in ROUTE_REPORTS.items()
                     if (args.intake / file).is_file()}
    inventory = build_inventory(reports, catalogue, today, patch=private_patch,
                                municipal_history=municipal_history,
                                route_reports=route_reports,
                                watch_state=json.loads((args.intake / 'source-watch-state.json').read_text(encoding='utf-8')))
    output = args.intake / "national-festival-blocker-inventory.json"
    output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print("Private inventory: named national=" + str(inventory["dossiers_count"])
          + ", unpublished=" + str(inventory["dossiers_without_generic_proposal"])
          + ", municipal total=" + str(inventory["municipal_intermediate_leads_count"])
          + ", municipal carried=" + str(inventory["municipal_historical_carryover_count"])
          + ", patch-only references=" + str(inventory["patch_only_unpublished_references_count"])
          + ", publications=0")


def safe_failure_code(exc):
    """Closed codes only: never surface names, URLs, private JSON, or traceback.

    GitHub's normal workflow intentionally hides complete private intake logs.
    A safe category allows maintainers to fix a failed diagnostic stage
    without publishing any private dossier or source material.
    """
    if not isinstance(exc, (ValueError, TypeError, KeyError, OSError)):
        return "INVENTORY_UNEXPECTED_FAILURE"
    reason = str(exc)
    codes = (
        ("Publisher funnel/public snapshot mismatch", "PUBLIC_SNAPSHOT_MISMATCH"),
        ("National dossier lost between stages", "DOSSIER_SET_MISMATCH"),
        ("Missing, stale or unsafe", "STAGE_REPORT_INVALID"),
        ("Unsafe or stale private patch", "PRIVATE_PATCH_INVALID"),
        ("Invalid private patch entries", "PRIVATE_PATCH_ITEMS_INVALID"),
        ("Unsafe private patch slug", "PRIVATE_PATCH_SLUG_INVALID"),
        ("Malformed private patch item", "PRIVATE_PATCH_ROW_INVALID"),
        ("Unmatched concert referral", "CONCERT_REFERRAL_ID_INVALID"),
        ("Invalid intermediate municipal lead", "MUNICIPAL_LINK_INVALID"),
        ("Unsafe private historical municipal report", "MUNICIPAL_HISTORY_INVALID"),
        ("Private municipal history unavailable", "MUNICIPAL_GIT_HISTORY_UNAVAILABLE"),
        ("Cannot inspect private municipal history", "MUNICIPAL_GIT_HISTORY_UNAVAILABLE"),
        ("Private municipal historical snapshot unavailable", "MUNICIPAL_GIT_SNAPSHOT_UNAVAILABLE"),
        ("Missing private stage rows", "STAGE_ROWS_INVALID"),
        ("Invalid or duplicate private dossier", "DUPLICATE_DOSSIER"),
        ("Invalid dossier source list", "DOSSIER_SOURCES_INVALID"),
        ("Invalid editorial blockers", "EDITORIAL_BLOCKERS_INVALID"),
        ("Invalid private route diagnostics", "ROUTE_DIAGNOSTICS_INVALID"),
        ("Malformed public edition date", "PUBLIC_DATE_INVALID"),
        ("Signed public catalogue required", "PUBLIC_CATALOGUE_INVALID"),
    )
    return next((code for phrase, code in codes if phrase in reason),
                "INVENTORY_UNCLASSIFIED_INVALID_INPUT")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # This exact ASCII marker carries only an enumerated constant.
        # The original exception remains in the confidential redirected log.
        print("FESTIVALS_INVENTORY_DIAG=" + safe_failure_code(exc),
              file=sys.stderr)
        raise
