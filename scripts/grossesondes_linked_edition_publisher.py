"""Independent Publisher admission of distinct editions on a signed organizer site.

Private review observations nominate a signed parent, not a network destination
or public row. The fresh root must show both the known sibling and the new
edition as distinct dated links. Only then is the new detail page read.
"""
from copy import deepcopy
from datetime import date
import re
from urllib.parse import urlsplit

from dns_pinned_https import safe_public_url
from ondes_robots_policy import excluded_source
from grossesondes_linked_edition_leads import linked_edition_leads, base_name, same_brand
from grossesondes_linked_edition_detail import qualify_linked_edition

MAX_NOMINATIONS = 200
KIND = "linked-edition-detail-review-only"
LEAD_KIND = "linked-edition-review-only"


def permitted(url):
    return (isinstance(url, str) and safe_public_url(url) == url
            and not excluded_source(url))


def interval(row):
    try:
        a, b = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        return (a, b) if a <= b else None
    except (KeyError, ValueError, TypeError):
        return None


def identity(lead):
    return (lead.get("detail_url"), lead.get("start_date_hint"), lead.get("end_date_hint"))


def existing_siblings(rows, brand, root, period, target_url):
    """Require a dated same-brand sibling, and reject any overlapping/unknown edition."""
    a, b = period
    siblings = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("officialSite") == target_url or row.get("source") == target_url:
            return None
        if not same_brand(row.get("name", ""), brand):
            continue
        dates = interval(row)
        if dates is None:
            return None
        first, last = dates
        if a <= last and first <= b:
            return None
        if first.year == a.year or last.year == a.year:
            # A same-year homonym on a different origin, or an edition
            # without a distinct signed detail link, is not a sibling proof.
            url = row.get("officialSite")
            if (not permitted(url) or urlsplit(url).hostname != urlsplit(root).hostname
                    or url.rstrip("/") == root.rstrip("/")
                    or row.get("cancelled") is True
                    or row.get("status") in ("Annulé", "Reporté")):
                return None
            siblings.append((url, first.isoformat(), last.isoformat()))
    return siblings


def apply_linked_editions(target, signed, history, patch, today, fetch, tick=0):
    """Append at most one independently certified minimal edition per invocation."""
    out = deepcopy(target)
    report = {"nominations": 0, "root_reads": 0, "detail_reads": 0,
              "accepted": [], "source_proofs": [], "private_proposal_is_authority": False}
    if not isinstance(patch.get("deferred"), list) or type(tick) is not int:
        return out, report
    now = date.fromisoformat(today)
    parents = {r["slug"]: r for r in signed["festivals"]}
    rows = out["festivals"]
    all_rows = rows + history["knownFestivals"]
    nominations = {}
    for entry in patch["deferred"][-MAX_NOMINATIONS:]:
        if (not isinstance(entry, dict)
                or entry.get("evidence_kind") not in (KIND, LEAD_KIND)
                or entry.get("safe_to_publish") is not False):
            continue
        kind = entry["evidence_kind"]
        slug = entry.get("slug")
        parent = parents.get(slug) if isinstance(slug, str) else None
        lead = entry.get("linked_edition_detail" if kind == KIND else "linked_edition_lead")
        if (not parent or not isinstance(lead, dict)
                or lead.get("review_only") is not True
                or lead.get("publication_authorized") is not False):
            continue
        if kind == KIND and (lead.get("detail_verified") is not True
                or lead.get("qualification") != "EXACT_LINKED_EDITION_DETAIL"):
            continue
        root = parent.get("officialSite")
        if (not permitted(root) or urlsplit(root).path not in ("", "/")
                or lead.get("source_url") != root):
            continue
        try:
            reviewed = date.fromisoformat(
                lead["verified_at"] if kind == KIND else entry["observed_at"])
            first = date.fromisoformat(lead["start_date_hint"])
            last = date.fromisoformat(lead["end_date_hint"])
            url = lead["detail_url"]
            if (reviewed > now
                    or not now <= first <= last or (last-first).days > 7
                    or first.year != last.year or first.year > now.year + 2
                    or not permitted(url) or urlsplit(url).hostname != urlsplit(root).hostname):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        siblings = existing_siblings(all_rows, base_name(parent.get("name", "")),
                                     root, (first, last), url)
        if not siblings:
            continue
        # A discovery alone is a nomination, not publication evidence.
        # Avoid waiting for a redundant private detail check: the Publisher
        # ALWAYS performs its own fresh root AND detail validation below.
        nomination_key = (slug, url, first.isoformat(), last.isoformat())
        if kind == KIND or nomination_key not in nominations:
            nominations[nomination_key] = (parent, lead, siblings)
    report["nominations"] = len(nominations)
    if not nominations:
        return out, report
    keys = sorted(nominations)
    parent, hint, siblings = nominations[keys[tick % len(keys)]]
    root = parent["officialSite"]
    try:
        report["root_reads"] = 1
        # Passing an empty catalogue here retains the existing sibling cards
        # as corroboration, rather than filtering them out as duplicates.
        fresh = linked_edition_leads(fetch(root), root, parent, [], today, permitted)
        fresh_ids = {identity(lead) for lead in fresh}
        if not set(siblings) <= fresh_ids:
            return out, report
        matching = [lead for lead in fresh if identity(lead) == identity(hint)]
        if len(matching) != 1:
            return out, report
        lead = matching[0]
        if lead["title_hint"] != hint.get("title_hint"):
            return out, report
        report["detail_reads"] = 1
        proof = qualify_linked_edition(fetch(lead["detail_url"]), lead, parent, today, permitted)
        if not proof:
            return out, report
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return out, report
    first = date.fromisoformat(proof["start_date_hint"])
    last = date.fromisoformat(proof["end_date_hint"])
    brand = re.sub(r"\s+20[2-4]\d$", "", parent["name"]).strip()
    if not brand or len(brand) > 150:
        return out, report
    # Stable identity from the signed parent brand and independently proven
    # period. Never overwrite the existing edition or derive a season label.
    slug = base_name(brand).replace(" ", "-") + "-" + first.isoformat()
    if any(row.get("slug") == slug for row in all_rows):
        return out, report
    detail = proof["detail_url"]
    row = {
        "slug": slug, "name": brand + " " + str(first.year),
        "startDate": first.isoformat(), "endDate": last.isoformat(),
        "city": None, "department": None, "region": None, "venue": None,
        "lat": None, "lon": None, "showOnMap": False,
        "dateRangeIsContinuous": False, "lineup": [], "bands": 0, "price": None,
        "status": "Annoncé", "officialSite": detail, "source": detail,
        "lastVerified": today, "auditSources": [root, detail],
        "notes": "Édition distincte confirmée sur l'agenda et la page officielle ; programmation, lieu, tarifs et coordonnées à compléter.",
        "verificationStatus": "Deux éditions distinctes revérifiées sur le site officiel",
        "sourceConfidence": "Agenda et page officielle de l'édition revérifiés indépendamment",
    }
    rows.append(row)
    out["generatedAt"] = today
    report["accepted"].append(slug)
    report["source_proofs"] = [root, detail]
    return out, report
