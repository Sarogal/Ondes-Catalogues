"""Bounded rechecks of editorially curated future-festival announcements.

All records and page observations remain on the private intake branch.
A repeated primary-site claim is not independent verification and never
authorizes an addition, ticket status, lineup, map pin or public patch.
"""
import argparse
from datetime import date, timedelta, datetime
from hashlib import sha256
from html.parser import HTMLParser
from http.client import HTTPException
import json
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

from official_watch import get_page, get_json, PAGES, GIT, permitted_url
from source_qualification import normalized

SCHEMA = "grossesondes.curated-future-leads.v1"
MAX_CHECKS = 2
MAX_LEADS = 7
RAGE_ID = "ragefest-2027"
RAGE_TICKET = "https://shotgun.live/fr/festivals/ragefest-2027"
RAGE_INSTITUTION = ("https://www.vendee-maraispoitevin.com/animations-on-sait-faire-la-fete/"
                    "grands-evenements/festival-ragefest-on-na-plus-20-ans/")
DRAIG_ID = "draigfest-2027"
DRAIG_TICKET = "https://www.helloasso.com/associations/draig-production/evenements/draigfest-2027"
DRAIG_HOME = "https://draigfest.com/"
# Both the exact hostname AND path have been reviewed. Private state and
# scraped HTML never supply destinations to the HTTP client.
ALLOWED = {
    DRAIG_ID: (DRAIG_TICKET, DRAIG_HOME),
    RAGE_ID: (RAGE_TICKET, RAGE_TICKET),
    "mozhell-open-air-2027":
        ("https://www.mozhell.fr/fr/le-mozhell-est-de-retour-pour-une-nouvelle-edition-en-2027",
         "https://www.mozhell.fr/fr/"),
    "festibarock-in-2027":
        ("https://www.festibarockin.fr/", "https://www.festibarockin.fr/"),
    "la-sainte-rock-festival-2027":
        ("https://lasainterockfestival.fr/", "https://lasainterockfestival.fr/"),
    "colombin-rock-festival-2027":
        ("https://www.colombin-rock.fr/programmation/", "https://www.colombin-rock.fr/"),
    "esqui-riot-2027":
        ("https://esquiriot.fr/", "https://esquiriot.fr/"),
}
FIELDS = {
    "id", "name", "source_url", "official_home_candidate", "date_phrase",
    "start_date", "end_date", "city_hint", "region_hint", "genre_hint",
}
PRIVATE_STATUS = "UNVERIFIED_PRIMARY_EDITION"


def load_leads(data):
    if (not isinstance(data, dict) or data.get("schema") != SCHEMA
            or not isinstance(data.get("leads"), list)
            or not 1 <= len(data["leads"]) <= MAX_LEADS):
        raise ValueError("configuration de recherche de festivals invalide")
    seen, result = set(), []
    for row in data["leads"]:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError("champs d'une piste de recherche invalides")
        key = row["id"]
        if (not isinstance(key, str) or key not in ALLOWED or key in seen
                or (row["source_url"], row["official_home_candidate"]) != ALLOWED[key]
                or not permitted_url(row["source_url"])
                or not permitted_url(row["official_home_candidate"])):
            raise ValueError("source de festival non autorisee")
        seen.add(key)
        for field in ("name", "city_hint", "region_hint", "genre_hint", "date_phrase"):
            if not isinstance(row[field], str) or not 3 <= len(row[field]) <= 160:
                raise ValueError("indication de festival invalide")
        if (normalized(row["date_phrase"]) != row["date_phrase"]
                or "2027" not in row["date_phrase"]
                or len(normalized(row["name"])) < 7):
            raise ValueError("preuve textuelle non canonique")
        start, end = row["start_date"], row["end_date"]
        if (start is None) != (end is None):
            raise ValueError("dates partielles interdites")
        if start is not None:
            try:
                begin, finish = date.fromisoformat(start), date.fromisoformat(end)
            except (TypeError, ValueError) as exc:
                raise ValueError("dates invalides") from exc
            if not (begin.year == finish.year == 2027
                    and begin <= finish and (finish - begin).days <= 7):
                raise ValueError("edition datee incoherente")
        # An organizer-specific ticket URL is not a general ticket-platform
        # trust grant. A one-day festival ending after midnight stays one day.
        if key == DRAIG_ID and (
                row["name"] != "DraigFest"
                or row["date_phrase"] != "samedi 29 mai 2027"
                or (start, end) != ("2027-05-29", "2027-05-29")
                or row["city_hint"] != "La Roche-Maurice"
                or row["region_hint"] != "Bretagne"):
            raise ValueError("piste DraigFest non conforme")
        if key == RAGE_ID and (
                row["name"] != "Ragefest"
                or row["date_phrase"] != "26 et 27 mars 2027"
                or (start, end) != ("2027-03-26", "2027-03-27")
                or row["city_hint"] != "Fontenay-le-Comte"
                or row["region_hint"] != "Pays de la Loire"):
            raise ValueError("piste Ragefest non conforme")
        result.append(dict(row))
    return result


def published_duplicate(lead, published):
    """Existing 2027 edition wins even if a prospective slug differs."""
    if not isinstance(published, dict) or not isinstance(published.get("festivals"), list):
        raise ValueError("catalogue de reference invalide")
    expected = normalized(lead["name"])
    for row in published["festivals"]:
        if not isinstance(row, dict):
            raise ValueError("ligne de catalogue invalide")
        if row.get("slug") == lead["id"]:
            return True
        first = row.get("startDate")
        if not isinstance(first, str) or not first.startswith("2027-"):
            continue
        title = re.sub(r"\s+2027$", "", normalized(row.get("name", "")))
        if title == expected or (lead["id"] == DRAIG_ID and
                                 title in {"draigfest", "draig fest"}):
            return True
        # A reviewed current-edition rename is a duplicate warning only.
        if (lead["id"] == RAGE_ID and title == "on n a plus 20 ans"
                and first == lead["start_date"]):
            return True
        if (row.get("officialSite") == lead["official_home_candidate"]
                and title and expected in title):
            return True
    return False


def select_leads(leads, checked, today, limit):
    if (not 0 <= limit <= MAX_CHECKS or not isinstance(checked, dict)):
        raise ValueError("budget de collecte invalide")
    current = date.fromisoformat(today)
    choices = []
    for lead in leads:
        previous = checked.get(lead["id"])
        if previous:
            if not isinstance(previous, str):
                raise ValueError("historique de passage non conforme")
            checked_at = date.fromisoformat(previous)
            if checked_at > current:
                raise ValueError("historique de passage futur")
            if checked_at == current:
                continue
            key = (1, checked_at.isoformat(), lead["id"])
        else:
            key = (0, "", lead["id"])
        choices.append((key, lead))
    return [lead for _, lead in sorted(choices, key=lambda x: x[0])[:limit]]


class _VisibleBody(HTMLParser):
    """Exclude hidden attribute blocks and scripts, including nested markup."""
    HIDDEN = {"script", "style", "svg", "noscript", "template", "iframe"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img",
            "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        attributes = dict(attrs)
        style = (attributes.get("style") or "").replace(" ", "").lower()
        hidden = (tag in self.HIDDEN or "hidden" in attributes
                  or (attributes.get("aria-hidden") or "").lower() == "true"
                  or "display:none" in style or "visibility:hidden" in style
                  or (self.stack and self.stack[-1][1]))
        self.stack.append((tag, bool(hidden)))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, value):
        if (not self.stack or not self.stack[-1][1]) and len(self.parts) < 16000:
            self.parts.append(value)


def visible_text(html):
    if not isinstance(html, str) or len(html) > 650_000:
        raise ValueError("HTML non exploitable")
    parser = _VisibleBody()
    parser.feed(html)
    text = normalized(" ".join(parser.parts))
    if len(text) < 30:
        raise ValueError("texte visible insuffisant")
    return text


def inspect_primary(lead, html):
    """Visible exact identity plus manually curated 2027 date words."""
    try:
        text = visible_text(html)
    except (ValueError, TypeError):
        return False, False, ""
    identity = normalized(lead["name"])
    matched_name = bool(re.search(
        r"(?<![a-z0-9])" + re.escape(identity) + r"(?![a-z0-9])", text))
    matched_date = bool(re.search(
        r"(?<![a-z0-9])" + re.escape(lead["date_phrase"]) + r"(?![a-z0-9])", text))
    return matched_name, matched_date, sha256(text.encode("utf-8")).hexdigest()


# Explicit day headings are research evidence, not a claim of full billing.
WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
DAY_BILL_MARKER = re.compile(
    r"\bprogrammation\s+(" + "|".join(WEEKDAYS) + r")\s*:\s*", re.I)
DAY_BILL_NAME = re.compile(r"[\wÀ-ÿ&.'’+() -]{2,100}", re.UNICODE)


def _day_bill_names(names):
    if (not isinstance(names, list) or not 1 <= len(names) <= 40
            or any(not isinstance(n, str) or not DAY_BILL_NAME.fullmatch(n)
                   or n != " ".join(n.split()) or len(n.split()) > 8
                   or not any(c.isalpha() for c in n)
                   or re.search(r"\b(?:programmation|billetterie|artistes|groupes|horaires|"
                                r"concerts?|festival|tarif|reserve[zr]?|surprises|"
                                r"tba|a venir|a confirmer)\b", normalized(n))
                   for n in names)):
        return False
    keys = [normalized(n) for n in names]
    return all(keys) and len(set(keys)) == len(keys)


def _day_bill_dates(lead):
    try:
        start, end = (date.fromisoformat(lead[k]) for k in ("start_date", "end_date"))
        if start.year != end.year or not 1 <= (end-start).days <= 6:
            return []
        return [start + timedelta(days=n) for n in range((end-start).days+1)]
    except (ValueError, KeyError, TypeError):
        return []


def validated_day_bill(lead, hint):
    """Treat private state as untrusted; no URLs, authority or inferred names."""
    days = _day_bill_dates(lead)
    if (not days or not isinstance(hint, dict)
            or set(hint) != {"source_url", "days", "review_only", "publication_authorized"}
            or hint["source_url"] != lead["source_url"]
            or hint["review_only"] is not True or hint["publication_authorized"] is not False
            or not isinstance(hint["days"], list) or len(hint["days"]) != len(days)):
        return None
    for actual, expected in zip(hint["days"], days):
        if (not isinstance(actual, dict) or set(actual) != {"date_hint", "artist_names"}
                or actual["date_hint"] != expected.isoformat()
                or not _day_bill_names(actual["artist_names"])):
            return None
    return {"source_url": hint["source_url"], "review_only": True, "publication_authorized": False,
            "days": [{"date_hint": day["date_hint"], "artist_names": list(day["artist_names"])}
                     for day in hint["days"]]}


def visible_day_bill(lead, html):
    """Strict visible description list, before the separate artist profile grid.

    The list is retained only as an unverified hint. In particular, its size
    is NOT a completeness or musical admission decision. No additional read.
    """
    days = _day_bill_dates(lead)
    if not days or not isinstance(html, str) or len(html) > 650_000:
        return None
    try:
        class DescriptionBody(_VisibleBody):
            def handle_starttag(self, tag, attrs):
                if tag in ("nav", "footer", "aside", "header"):
                    attrs = list(attrs) + [("hidden", "")]
                super().handle_starttag(tag, attrs)
        parser = DescriptionBody()
        parser.feed(html)
        parser.close()
        if len(parser.parts) >= 16000:
            return None
        text = " ".join(" ".join(parser.parts).split())
        # A distinct visible description followed by the structured profile
        # grid. Never fill gaps from navigation or recommendation cards.
        sections = re.findall(r"\b(?:à propos|a propos)\b\s*(.*?)\bline[ -]*up\b",
                              text, re.I)
        if len(sections) != 1 or len(sections[0]) > 12000:
            return None
        section = sections[0]
        markers = list(DAY_BILL_MARKER.finditer(section))
        if len(markers) != len(days):
            return None
        context = normalized(section[:markers[0].start()])
        for phrase in (normalized(lead["name"]), lead["date_phrase"], normalized(lead["city_hint"])):
            if not phrase or not re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", context):
                return None
        if re.search(r"\b(?:annule|annulee|reporte|reportee|cancelled|postponed)\b", normalized(section)):
            return None
        result = []
        for i, (day, match) in enumerate(zip(days, markers)):
            if match[1].casefold() != WEEKDAYS[day.weekday()]:
                return None
            stop = markers[i+1].start() if i+1 < len(markers) else len(section)
            names = [n.strip() for n in re.split(r"\s+[-–—]\s+", section[match.end():stop].strip())]
            if not _day_bill_names(names):
                return None
            result.append({"date_hint": day.isoformat(), "artist_names": names})
        return validated_day_bill(lead, {"source_url": lead["source_url"], "days": result,
                                          "review_only": True, "publication_authorized": False})
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return None


def checked_curated_fetch(url, *, robots_check=None, page_fetch=None):
    """New reviewed routes: exact URL, same-agent robots, no redirects.
    Existing curated routes retain their established transport.
    """
    if url not in (RAGE_TICKET, RAGE_INSTITUTION):
        return get_page(url)
    # Reuse the production pinned transport and origin-bound robots gate.
    scripts = str(Path(__file__).resolve().parents[1] / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    if robots_check is None:
        from grossesondes_artist_event_pair_review import robots_verdict, read_robots_status
        robots_check = lambda target: robots_verdict(target, read_robots_status)
    if not robots_check(url).get("allowed"):
        raise ValueError("reviewed source held by robots policy")
    if page_fetch is None:
        from dns_pinned_https import fetch_public_html
        page_fetch = fetch_public_html
    return page_fetch(url, max_redirects=0)



DIAGNOSTIC_CODES = frozenset({
    "ROBOTS_HELD", "HTTP_INCOMPLETE", "TLS_HANDSHAKE", "DNS_RESOLUTION",
    "NETWORK_TIMEOUT", "URL_REJECTED", "DNS_REJECTED", "DNS_NO_SAFE_ANSWER",
    "REDIRECT_REJECTED", "REDIRECT_OTHER_HOST", "REDIRECT_LIMIT", "HTTP_NON_200",
    "CONTENT_ENCODING_REJECTED", "CONTENT_TYPE_REJECTED", "BODY_TOO_LARGE",
    "BODY_INVALID", "CHARSET_REJECTED", "VALIDATION_REJECTED", "NETWORK_IO",
    "UNCLASSIFIED", "BODY_OR_VISIBLE_TEXT_UNUSABLE", "IDENTITY_NOT_VISIBLE",
    "DATE_NOT_VISIBLE", "PRIMARY_VISIBLE", "PRIMARY_BILL_VISIBLE", "ALREADY_PUBLISHED",
})


def valid_diagnostic_code(code):
    return isinstance(code, str) and (code in DIAGNOSTIC_CODES or
                                      re.fullmatch(r"HTTP_[1-5][0-9]{2}", code) is not None)


def primary_fetch_failure_code(exc):
    """Reuse transport vocabulary, never retain exception messages or HTML."""
    if isinstance(exc, HTTPException):
        return "HTTP_INCOMPLETE"
    if isinstance(exc, ValueError) and str(exc) == "reviewed source held by robots policy":
        return "ROBOTS_HELD"
    # Lazy import keeps the source-reader independent of the geo modules
    # until a failure actually needs classification.
    from future_geo_preflight import safe_fetch_failure_code
    code = safe_fetch_failure_code(exc)
    return code if valid_diagnostic_code(code) else "UNCLASSIFIED"


def scan(report, state, leads, published, today, fetch=checked_curated_fetch, limit=MAX_CHECKS):
    if (not isinstance(report, dict)
            or report.get("schema") != "grossesondes.source-watch-report.v1"
            or report.get("date") != today
            or not isinstance(state, dict)
            or state.get("schema") != "grossesondes.source-watch.v1"):
        raise ValueError("rapport ou etat de veille non conforme")
    checked = state.setdefault("curated_future_lead_last_checked", {})
    observations = state.setdefault("curated_future_lead_observations", {})
    diagnostics = state.setdefault("curated_future_lead_diagnostics", {})
    if not isinstance(diagnostics, dict):
        raise ValueError("diagnostics prives non conformes")
    for key in list(diagnostics):
        if key not in ALLOWED:
            del diagnostics[key]
    if not isinstance(checked, dict) or not isinstance(observations, dict):
        raise ValueError("observations privees non conformes")
    # Private state is never trusted as a fetch list or public data source.
    for key in list(checked):
        if key not in ALLOWED:
            del checked[key]
    for key in list(observations):
        if key not in ALLOWED or not isinstance(observations[key], dict):
            del observations[key]
    outcomes = []
    for lead in select_leads(leads, checked, today, limit):
        key, url = lead["id"], lead["source_url"]
        entry = {"id": key, "source_url": url, "observed_at": today,
                 "status": "SOURCE_UNAVAILABLE", "name_seen": False,
                 "date_seen": False, "publication_authorized": False,
                 "editor_review_required": True}
        if published_duplicate(lead, published):
            entry["status"] = "ALREADY_PUBLISHED"
            diagnostics[key] = {"observed_at": today, "code": "ALREADY_PUBLISHED"}
            checked[key] = today
            outcomes.append(entry)
            continue
        failure = None
        try:
            html = fetch(url)
            name_seen, date_seen, digest = inspect_primary(lead, html)
        except (OSError, HTTPException, ValueError, UnicodeError, TypeError) as exc:
            name_seen = date_seen = False
            digest = ""
            failure = primary_fetch_failure_code(exc)
        entry["name_seen"], entry["date_seen"] = name_seen, date_seen
        if name_seen and date_seen:
            before = observations.get(key, {})
            was_previous_day = before.get("lastSeen") == (
                date.fromisoformat(today) - timedelta(days=1)).isoformat()
            same_claim = (before.get("claim") ==
                          [lead["name"], lead["start_date"], lead["end_date"],
                           lead["date_phrase"], url])
            stable = was_previous_day and same_claim and (
                before.get("status") == PRIVATE_STATUS)
            entry["status"] = (
                "TWO_DAYS_PRIMARY_OBSERVATION_PRIVATE" if stable
                else "FIRST_PRIMARY_OBSERVATION_PRIVATE")
            entry["dated_edition"] = lead["start_date"] is not None
            observations[key] = {
                "status": PRIVATE_STATUS, "firstSeen": (
                    before["firstSeen"] if stable else today),
                "lastSeen": today, "lastVisibleDigest": digest,
                "claim": [lead["name"], lead["start_date"], lead["end_date"],
                          lead["date_phrase"], url],
                "publication_authorized": False,
            }
            bill = visible_day_bill(lead, html)
            if bill is not None:
                observations[key]["day_bill_review_only"] = bill
                entry["day_bill_names_review_only"] = sum(len(day["artist_names"]) for day in bill["days"])
        else:
            if digest:
                entry["status"] = "VISIBLE_EVIDENCE_INSUFFICIENT"
            # Fail closed: network failures and truncated/incomplete HTML are
            # inconclusive, not proof that an old positive claim still holds.
            # Never carry stale positive evidence into editorial proposals.
            observations.pop(key, None)
        if failure is not None:
            code = failure
        elif not digest:
            code = "BODY_OR_VISIBLE_TEXT_UNUSABLE"
        elif not name_seen:
            code = "IDENTITY_NOT_VISIBLE"
        elif not date_seen:
            code = "DATE_NOT_VISIBLE"
        elif entry.get("day_bill_names_review_only"):
            code = "PRIMARY_BILL_VISIBLE"
        else:
            code = "PRIMARY_VISIBLE"
        diagnostics[key] = {"observed_at": today, "code": code}
        entry["private_diagnostic_code"] = code
        checked[key] = today
        outcomes.append(entry)
    report["curated_future_leads_configured_review_only"] = len(leads)
    report["curated_future_leads_checked_review_only"] = len(outcomes)
    report["curated_future_leads_two_day_review_only"] = sum(
        x["status"] == "TWO_DAYS_PRIMARY_OBSERVATION_PRIVATE" for x in outcomes)
    report["curated_future_leads_review_only"] = outcomes
    report["curated_future_leads_publications"] = 0
    return outcomes



def scan_if_catalogues_agree(report, state, leads, pages, git, today,
                             fetch=checked_curated_fetch, limit=MAX_CHECKS):
    """Skip only this optional research stream while Pages and Git disagree.

    An outdated Pages snapshot is not negative evidence and must never stop
    unrelated institutional, generic-domain or archived festival research.
    No observation is refreshed, revoked or treated as publishable on drift.
    """
    if (not isinstance(report, dict)
            or report.get("schema") != "grossesondes.source-watch-report.v1"
            or report.get("date") != today
            or not isinstance(state, dict)
            or state.get("schema") != "grossesondes.source-watch.v1"
            or not isinstance(leads, list)
            or not 0 <= limit <= MAX_CHECKS):
        raise ValueError("invalid guarded festival research inputs")
    valid = lambda data: (isinstance(data, dict) and data.get("schema") == 1
                          and isinstance(data.get("festivals"), list))
    if not valid(pages) or not valid(git):
        status = "PUBLIC_CATALOGUE_UNAVAILABLE_OR_INVALID_SKIP"
    elif pages != git:
        status = "PUBLIC_CATALOGUE_DRIFT_SKIP"
    else:
        report["curated_future_leads_catalogue_status_review_only"] = "MATCHED"
        return scan(report, state, leads, git, today, fetch=fetch, limit=limit)
    report.update({
        "curated_future_leads_catalogue_status_review_only": status,
        "curated_future_leads_configured_review_only": len(leads),
        "curated_future_leads_checked_review_only": 0,
        "curated_future_leads_two_day_review_only": 0,
        "curated_future_leads_review_only": [],
        "curated_future_leads_publications": 0,
    })
    return []


def _read_catalogue_or_none(url):
    try:
        return get_json(url)
    except (OSError, ValueError, UnicodeError, TypeError):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intake", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=MAX_CHECKS)
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    config = json.loads(Path(__file__).with_name(
        "curated_future_leads.json").read_text(encoding="utf-8"))
    leads = load_leads(config)
    pages, git = _read_catalogue_or_none(PAGES), _read_catalogue_or_none(GIT)
    state_path = args.intake / "source-watch-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    report = json.loads(args.report.read_text(encoding="utf-8"))
    result = scan_if_catalogues_agree(report, state, leads, pages, git,
                                      today, limit=args.limit)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print("PISTES_FESTIVALS_2027:", json.dumps({
        "configured": len(leads), "checked": len(result),
        "catalogue_status": report["curated_future_leads_catalogue_status_review_only"],
        "two_day_private": report["curated_future_leads_two_day_review_only"],
        "results": [{k: row[k] for k in ("id", "status")} for row in result],
        "published": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()

