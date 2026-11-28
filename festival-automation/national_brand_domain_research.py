"""Bounded brand-domain research for national festival edition leads.

A guessed domain is never a trusted URL. It is inspected with the existing
DNS-pinned transport and must pass first-party identity/edition checks.
This research neither publishes nor promotes a domain to an approved list.
"""
from datetime import date
from pathlib import Path
import re
import sys

from dns_pinned_https import safe_public_url, fetch_public_html, OfficialHTTPStatusError
from national_openagenda_research import pass_edition_title
from source_qualification import normalized
SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
from grossesondes_first_party_direct_edition import (
    GENERIC_WORDS, verify_first_party_claims, branded_official_site,
    private_proposal, validate_private_proposal,
)


def brand_domain_candidate(name, year, *, suffix="fr"):
    if suffix not in ("fr", "com"):
        return None
    title = pass_edition_title(name, year)
    if title is None:
        # Ordinary explicit festival titles are equally valid research hints.
        # Keep the exact edition identity; do not guess from a concert title,
        # a subtitle, an undated brand or an inferred provider calendar.
        if (not isinstance(name, str) or type(year) is not int
                or not 2026 <= year <= 2049 or not 7 <= len(name) <= 150):
            return None
        match = re.fullmatch(r"([\wÀ-ÿ '’-]+) (20[2-4][0-9])", name.strip())
        if match is None or int(match[2]) != year:
            return None
        core = match[1]
        if (re.search(r"\b20[2-4][0-9]\b", core)
                or re.search(r"\b(?:pass|tickets?|billetterie|concert|warm[- ]?up)\b", normalized(core))
                or not re.search(r"\b(?:festival|fest)\b", normalized(core))):
            return None
        title = name.strip()
    core = title.rsplit(" ", 1)[0]
    if re.fullmatch(r"[\wÀ-ÿ '-]+", core) is None:
        return None
    tokens = normalized(core).split()
    if (not 1 <= len(tokens) <= 5
            or any(re.fullmatch(r"[a-z0-9]+", token) is None for token in tokens)
            or not any(len(token) >= 5 and token not in GENERIC_WORDS
                       for token in tokens)):
        return None
    brand = "".join(tokens)
    if not 9 <= len(brand) <= 45 or not re.search(r"[a-z]", brand):
        return None
    # One deterministic candidate per suffix, never arbitrary URL input.
    site = "https://" + brand + "." + suffix + "/"
    return (title, site) if safe_public_url(site) == site else None


def research_brand_domain(lead, title, year, today, *, fetch=fetch_public_html):
    report = {"status": "NO_BRAND_DOMAIN_CANDIDATE", "review_only": True,
              "publication_authorized": False, "safe_to_publish": False,
              "site_review_only": None, "dates_review_only": None}
    if (not isinstance(lead, dict) or lead.get("review_only") is not True
            or lead.get("safe_to_publish") is not False
            or lead.get("publication_authorized") is not False
            or lead.get("observed_at") != today
            or lead.get("edition_year_hint") != year
            or year < date.fromisoformat(today).year):
        return report
    attempts = []
    report["diagnostics"] = {"attempts": attempts}
    for suffix in ("fr", "com"):
        candidate = brand_domain_candidate(lead.get("name_hint"), year, suffix=suffix)
        if candidate is None or normalized(candidate[0]) != normalized(title):
            return report
        canonical, site = candidate
        diagnostic = {"suffix": suffix, "homepage_read": False,
                      "branded_identity": False, "rate_limited": False}
        attempts.append(diagnostic)
        def observed_fetch(url):
            try:
                html = fetch(url)
            except OfficialHTTPStatusError as exc:
                if exc.status_code == 429:
                    diagnostic["rate_limited"] = True
                raise
            if url == site:
                diagnostic["homepage_read"] = True
                diagnostic["branded_identity"] = branded_official_site(site, canonical, html)
            return html
        claims = verify_first_party_claims(site, canonical, today, fetch=observed_fetch)
        if diagnostic["rate_limited"]:
            report["status"] = "BRAND_DOMAIN_RATE_LIMITED"
            return report
        if claims is not None:
            dates, city = claims
            report.update(status="FIRST_PARTY_BRAND_EDITION_REVIEW_ONLY",
                          site_review_only=site, dates_review_only=list(dates),
                          city_review_only=city)
            return report
        # A branded site with an unproven edition may contradict another
        # domain. Do not use a second guessed host to bypass that evidence.
        if diagnostic["branded_identity"]:
            break
    report["status"] = "BRAND_DOMAIN_OR_EDITION_UNPROVEN"
    return report


def brand_private_proposal(lead, title, year, today, review):
    """Nominate a direct-edition contract; the Publisher must refetch it.

    Re-derive the domain from the fresh lead rather than trust the report URL.
    No OpenAgenda pass date or inferred city is copied into the contract.
    """
    if (not isinstance(lead, dict) or lead.get("observed_at") != today
            or lead.get("edition_year_hint") != year
            or lead.get("review_only") is not True
            or lead.get("publication_authorized") is not False
            or lead.get("safe_to_publish") is not False
            or not isinstance(review, dict)
            or review.get("status") != "FIRST_PARTY_BRAND_EDITION_REVIEW_ONLY"
            or review.get("review_only") is not True
            or review.get("publication_authorized") is not False
            or review.get("safe_to_publish") is not False):
        return None
    candidates = [brand_domain_candidate(lead.get("name_hint"), year, suffix=suffix)
                  for suffix in ("fr", "com")]
    candidate = next((item for item in candidates if item is not None
                      and normalized(item[0]) == normalized(title)
                      and review.get("site_review_only") == item[1]), None)
    if candidate is None:
        return None
    dates = review.get("dates_review_only")
    if not isinstance(dates, list) or len(dates) != 2:
        return None
    proposal = private_proposal(candidate[0], candidate[1], dates, today,
                                city=review.get("city_review_only"))
    return proposal if proposal and validate_private_proposal(proposal, today) else None
