"""Reviewed institution -> organizer ticket edition, independent Publisher proof.

Only immutable, reviewed pairs are network selectors. Private rows are
sanitized selectors, not evidence. A successful independent recheck may
produce a map-free edition with a fresh, concordant roster. Venue coordinates
and map visibility remain the responsibility of the existing geographic gate.
"""
from datetime import date
from http.client import HTTPException
from pathlib import Path
import re
import sys

ENGINE = str(Path(__file__).resolve().parents[1] / "festival-automation")
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)

from curated_future_lead_watch import (
    RAGE_ID, RAGE_TICKET, RAGE_INSTITUTION, checked_curated_fetch,
    published_duplicate, _day_bill_names,
)
from curated_ticket_pair import _Article, _contains, CANCEL, paired_day_bill
from source_qualification import normalized
from grossesondes_structured_roster import JsonLD, walk, edition_name, ALLOWED_EVENT_TYPES
from grossesondes_structured_edition import (
    ROW_KEYS, PRIVATE_KEYS, no_same_edition_jsonld_contradiction,
    conflicts_with_existing,
)

PROOF_MODE = "reviewed-institution-organizer-ticket.v1"
PRIVATE_NOTES = "Sources de l’édition à relire ; programmation et lieu non certifiés."
PRIVATE_STATUS = "Couple institution et billetterie à revérifier"
PRIVATE_CONFIDENCE = "Sources concordantes (observation privée)"
PUBLISHED_NOTES = "Dates et programmation concordantes sur la billetterie et la fiche institutionnelle relues ; coordonnées et tarifs à confirmer."
PUBLISHED_STATUS = "Dates et programmation revérifiées sur les deux sources"
PUBLISHED_CONFIDENCE = "Billetterie organisateur et office de tourisme (relecture indépendante)"
# Explicit exact-source review, NOT a platform-wide trust grant. Assertions
# still have to appear in the freshly retrieved pages; no inherited data.
REVIEWED = {
    RAGE_ID: {
        "lead": {"id": RAGE_ID, "name": "Ragefest", "source_url": RAGE_TICKET,
                 "official_home_candidate": RAGE_TICKET, "date_phrase": "26 et 27 mars 2027",
                 "start_date": "2027-03-26", "end_date": "2027-03-27",
                 "city_hint": "Fontenay-le-Comte", "region_hint": "Pays de la Loire"},
        "institution": RAGE_INSTITUTION,
        "organizer": "Rage Tour",
        "venue": "Espace René Cassin – La Gare",
    },
}

MUSIC = re.compile(r"\b(?:metal|metalcore|punk|hardcore punk|grindcore|deathcore|thrash)\b")
TOUR = re.compile(r"\b(?:tournee itinerante|date de la tournee|concert tour|tournee de \d+ concerts?)\b")


def private_proposal(key, today):
    spec = REVIEWED.get(key) if isinstance(key, str) else None
    if spec is None:
        return None
    lead = spec["lead"]
    try:
        checked = date.fromisoformat(today)
        start = date.fromisoformat(lead["start_date"])
        end = date.fromisoformat(lead["end_date"])
    except (TypeError, ValueError):
        return None
    if not checked <= start <= end or start.year > checked.year + 2:
        return None
    return {
        "slug": key, "name": lead["name"] + " " + str(start.year),
        "startDate": start.isoformat(), "endDate": end.isoformat(),
        "city": None, "department": None, "region": None, "venue": None,
        "lat": None, "lon": None, "showOnMap": False,
        "dateRangeIsContinuous": False, "lineup": [], "bands": 0, "price": None,
        "status": "Annoncé", "officialSite": lead["source_url"], "source": spec["institution"],
        "lastVerified": today, "notes": PRIVATE_NOTES,
        "verificationStatus": PRIVATE_STATUS, "sourceConfidence": PRIVATE_CONFIDENCE,
        "proofMode": PROOF_MODE, "originSlug": spec["institution"],
        "evidence": [spec["institution"], lead["source_url"]], "verified_at": today,
    }


def validate_private_proposal(proposal, today):
    if not isinstance(proposal, dict) or set(proposal) != ROW_KEYS | PRIVATE_KEYS:
        return None
    try:
        checked = date.fromisoformat(proposal["verified_at"])
        current = date.fromisoformat(today)
        start = date.fromisoformat(proposal["startDate"])
    except (ValueError, TypeError):
        return None
    if not checked <= current <= start:
        return None
    expected = private_proposal(proposal["slug"], proposal["verified_at"])
    return REVIEWED[proposal["slug"]] if expected == proposal else None


def _article(html):
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    p = _Article()
    p.feed(html)
    p.close()
    if p.frames or len(p.parts) >= 16000:
        return None
    return p


def fresh_names(spec, ticket_html, institution_html):
    """Both complete visible day bills must agree, with venue/organizer context."""
    lead = spec["lead"]
    try:
        ticket, institution = _article(ticket_html), _article(institution_html)
        if ticket is None or institution is None:
            return None
        start, end = (date.fromisoformat(lead[k]) for k in ("start_date", "end_date"))
        title = normalized(lead["name"]) + " " + str(start.year)
        for page in (ticket, institution):
            text = normalized(" ".join(page.parts))
            if CANCEL.search(text) or TOUR.search(text):
                return None
            if not all(_contains(text, normalized(phrase)) for phrase in
                       (spec["organizer"], spec["venue"], lead["city_hint"])):
                return None
            if not any(kind in ("h1", "h2") and _contains(normalized(label), title)
                       for kind, label in page.blocks):
                return None
        # The institution explicitly attributes the same ticket destination to
        # the reviewed organizer; a generic external link is insufficient.
        if not any(href == lead["source_url"] and
                   _contains(normalized(label), normalized(spec["organizer"]))
                   for href, label in institution.links):
            return None
        programme = [i for i, (kind, label) in enumerate(institution.blocks)
                     if kind.startswith("h") and normalized(label) == "programmation " + str(start.year)]
        if len(programme) != 1:
            return None
        intro = normalized(" ".join(institution.parts[:institution.heading_spans[programme[0]][0]]))
        if not (MUSIC.search(intro) and _contains(intro, title)
                and _contains(intro, lead["date_phrase"]) and
                _contains(intro, normalized(lead["city_hint"])) and
                _contains(intro, normalized(spec["venue"]))):
            return None
        if not all(no_same_edition_jsonld_contradiction(
                html, lead["name"] + " " + str(start.year), start, end)
                for html in (ticket_html, institution_html)):
            return None
        match = paired_day_bill(lead, spec["institution"], ticket_html, institution_html)
        if match is None:
            return None
        names = [name for day in match["days"] for name in day["artist_names"]]
        return names if _day_bill_names(names) else None
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return None


def signed_pair(row):
    """Match immutable edition/source identity, not private claim or platform."""
    if not isinstance(row, dict):
        return None
    key = row.get("slug")
    if not isinstance(key, str):
        return None
    spec = REVIEWED.get(key)
    if spec is None:
        return None
    lead = spec["lead"]
    expected = {
        "name": lead["name"] + " " + lead["start_date"][:4],
        "startDate": lead["start_date"], "endDate": lead["end_date"],
        "officialSite": lead["source_url"], "source": spec["institution"],
    }
    if (any(row.get(k) != v for k, v in expected.items())
            or row.get("status") in ("Annulé", "Reporté", "Dates à venir")
            or row.get("cancelled") is True
            or (row.get("city") and normalized(row["city"]) != normalized(lead["city_hint"]))):
        return None
    return spec


def _structured_city_agrees(html, spec):
    """Structured exact-edition location may veto, never create a city."""
    parser = JsonLD()
    parser.feed(html)
    parser.close()
    lead = spec["lead"]
    year = lead["start_date"][:4]
    for document in parser.documents[:30]:
        for event in walk(document):
            types = event.get("@type", [])
            types = types if isinstance(types, list) else [types]
            if not {str(t).rsplit("/", 1)[-1].casefold() for t in types}.intersection(ALLOWED_EVENT_TYPES):
                continue
            title = event.get("name")
            if (not isinstance(title, str) or edition_name(title) != edition_name(lead["name"])
                    or year not in re.findall(r"\b20[2-4]\d\b", title)):
                continue
            location = event.get("location")
            if location is None:
                continue
            if not isinstance(location, dict):
                return False
            address = location.get("address")
            if address is None:
                continue
            if not isinstance(address, dict):
                return False
            if address.get("addressLocality") and normalized(address["addressLocality"]) != normalized(lead["city_hint"]):
                return False
            country = address.get("addressCountry")
            if isinstance(country, dict):
                country = country.get("name") or country.get("identifier")
            if country and normalized(country) not in ("fr", "fra", "france"):
                return False
    return True


def _nearby(text, *phrases, window=450):
    """Every phrase must occur around one exact edition anchor."""
    anchor = normalized(phrases[0])
    for m in re.finditer(r"(?<![a-z0-9])" + re.escape(anchor) + r"(?![a-z0-9])", text):
        fragment = text[max(0, m.start()-window):m.end()+window]
        if all(_contains(fragment, normalized(phrase)) for phrase in phrases[1:]):
            return True
    return False


def fresh_city(spec, ticket_html, institution_html):
    """Fresh, localized city agreement independently of music/roster updates.

    No coordinates or map permission here. Both exact sources must identify
    the current edition, exact dates, municipality and same reviewed venue.
    The public admin registry must later resolve the unique French commune.
    """
    lead = spec["lead"]
    try:
        start, end = (date.fromisoformat(lead[k]) for k in ("start_date", "end_date"))
        title = lead["name"] + " " + str(start.year)
        for is_institution, html in ((False, ticket_html), (True, institution_html)):
            page = _article(html)
            if page is None:
                return None
            text = normalized(" ".join(page.parts))
            if CANCEL.search(text) or TOUR.search(text):
                return None
            if not any(kind in ("h1", "h2") and _contains(normalized(label), normalized(title))
                       for kind, label in page.blocks):
                return None
            if not _nearby(text, lead["name"], lead["date_phrase"], lead["city_hint"]):
                return None
            if not _nearby(text, spec["venue"], lead["city_hint"], window=120):
                return None
            if not _contains(text, normalized(spec["organizer"])):
                return None
            if not no_same_edition_jsonld_contradiction(html, title, start, end):
                return None
            if not _structured_city_agrees(html, spec):
                return None
            if is_institution and not any(
                    href == lead["source_url"] and
                    _contains(normalized(label), normalized(spec["organizer"]))
                    for href, label in page.links):
                return None
        return lead["city_hint"]
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return None


def independently_verify_city(row, fetch=checked_curated_fetch):
    spec = signed_pair(row)
    if spec is None:
        return None
    try:
        institution_html = fetch(spec["institution"])
        ticket_html = fetch(spec["lead"]["source_url"])
    except HTTPException as exc:
        # Keep the existing private observer's transport-failure semantics;
        # a partial response must not be interpreted as contrary evidence.
        raise OSError("Reviewed pair HTTP response unavailable") from exc
    city = fresh_city(spec, ticket_html, institution_html)
    return {"slug": row["slug"], "city": city, "source": row["officialSite"]} if city else None


def _verified_row(proposal, names):
    return dict({key: proposal[key] for key in ROW_KEYS},
                lineup=list(names), bands=len(names), notes=PUBLISHED_NOTES,
                verificationStatus=PUBLISHED_STATUS, sourceConfidence=PUBLISHED_CONFIDENCE)


def validate_verified_row(proposal, verified, today):
    if validate_private_proposal(proposal, today) is None or not isinstance(verified, dict):
        return None
    names = verified.get("lineup")
    if not _day_bill_names(names):
        return None
    expected = _verified_row(proposal, names)
    return expected if verified == expected else None


def independently_verify(proposal, today, fetch=checked_curated_fetch):
    spec = validate_private_proposal(proposal, today)
    if spec is None:
        return None
    try:
        # Exact reviewed endpoints only, pinned TLS and robots gate in default
        # fetcher. A private row cannot supply a new destination or artist.
        institution_html = fetch(spec["institution"])
        ticket_html = fetch(spec["lead"]["source_url"])
        names = fresh_names(spec, ticket_html, institution_html)
        return _verified_row(proposal, names) if names else None
    except (OSError, HTTPException, ValueError, TypeError, UnicodeError):
        return None


def conflicts_with_catalogue(proposal, rows, history):
    spec = REVIEWED.get(proposal.get("slug"))
    if spec is None or conflicts_with_existing(proposal, rows, history):
        return True
    lead = spec["lead"]
    return published_duplicate(lead, {"festivals": list(rows) + list(history)})

