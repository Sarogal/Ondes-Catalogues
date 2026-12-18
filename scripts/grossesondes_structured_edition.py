"""Independent publication proof for a next-year festival edition.

The private new-edition record is NEVER proof. Only the immutable published
parent's registered officialSite may be downloaded by the public synchronizer.
A new edition can be added to the list but gets no map pin, venue, inherited
bands, price or sessions. The JSON-LD must specify the precise year AND dates.
"""
from datetime import date, timedelta
import re

from grossesondes_official_html_edition import (
    visible_official_edition, festival_visible_content, explicit_ranges,
    dominant_visible_range, fold, MONTHS, MONTH_WORD, CANCEL, _FestivalContent,
)

from grossesondes_structured_roster import (
    JsonLD, walk, iso_day, edition_name, ALLOWED_EVENT_TYPES,
    SENSITIVE_STATUSES,
)

PROOF_MODE = "structured-edition.v1"
ARCHIVED_PROOF_MODE = "structured-archived-edition.v1"
HTML_PROOF_MODE = "official-html-edition.v1"
ARCHIVED_HTML_PROOF_MODE = "official-html-archived-edition.v1"
ARCHIVED_BROWSER_PROOF_MODE = "official-browser-archived-edition.v1"
SLUG = re.compile(r"^(.+)-(20[2-4][0-9])$")
EMBEDDED_YEAR = re.compile(r"(?<![0-9])20[2-4][0-9](?![0-9])")


# Reviewed first-party edition routes, separate from the historical archive.
# Extend this registry without rewriting past editions. The archive identity,
# original URL, current title and exact new page are reviewed together.
# These entries nominate a source, never dates, artists, location or approval.
ARCHIVED_ALTERNATE_SOURCES = {
    ("superbowl-of-hardcore", 2027): {
        "archiveName": "Superbowl of Hardcore Festival",
        "archiveSite": "https://www.facetofaceconcert.com/",
        "title": "Superbowl of Hardcore",
        "url": "https://www.jardinmoderne.org/agenda/superbowl-of-hardcore-2027/",
        "role": "official_venue",
    },
    ("we-metal-fest", 2027): {
        "archiveName": "We Metal Fest",
        "archiveSite": "https://openagenda.com/fr/ile-de-france/events/we-metal-fest-2026",
        "title": "We Metal Fest",
        "url": "https://billetterie.leplan.com/en/event/871004-we-metal-fest-2027",
        "role": "official_venue_box_office",
    },
    ("languederock", 2027): {
        "archiveName": "Languederock",
        "archiveSite": "https://languederock.com/",
        "archiveOrganizer": "Association Rock Enchant",
        "title": "Languederock",
        "url": "https://shotgun.live/fr/festivals/languederock-4",
        "role": "official_organizer_box_office",
        "number": 4,
        "organizer": "Rock Enchant",
    },
    ("le-bal-des-vauriens", 2027): {
        "archiveName": "Le Bal des Vauriens",
        "archiveSite": None,
        "archiveSource": "https://www.vitry94.fr/evenements/le-bal-des-vauriens/",
        "archiveOrganizer": "BSC et Los Locos",
        "title": "Le Bal des Vauriens",
        "url": "https://www.helloasso.com/associations/bsc-concerts/evenements/le-bal-des-vauriens-7",
        "role": "official_organizer_box_office",
        "number": 7,
        "organizer": "BSC et Los Locos",
    },
}


def alternate_archived_parent(parent, year):
    """Return a fresh validation view of the signed archive, never mutate it."""
    if not isinstance(parent, dict) or type(year) is not int:
        return None
    slug = parent.get("slug")
    if not isinstance(slug, str):
        return None
    route = ARCHIVED_ALTERNATE_SOURCES.get((slug, year))
    identity = pinned_parent_identity(parent)
    if (route is None or identity is None or year <= identity[1]
            or parent.get("lastKnownYear") != identity[1]
            or parent.get("name") != route["archiveName"]
            or parent.get("officialSite") != route["archiveSite"]):
        return None
    result = dict(parent, name=route["title"], officialSite=route["url"])
    if route["role"] == "official_organizer_box_office":
        # The exact signed archive identity, including organizer and any
        # historic institutional source, is required, even if it had no site.
        if (parent.get("organizer") != route["archiveOrganizer"]
                or ("archiveSource" in route
                    and parent.get("source") != route["archiveSource"])):
            return None
        result["_reviewedTicketRoute"] = route
    return result


def pinned_parent_identity(parent):
    """Derive a parent edition year without trusting the private proposal.

    Existing suffixed slugs work as before. For truly yearless slugs only,
    the frozen Infomaniak parent startDate establishes the reference year.
    Slugs with embedded years (often multi-city festivals) cannot be stripped.
    """
    slug = parent.get("slug")
    if not isinstance(slug, str) or not slug:
        return None
    match = SLUG.fullmatch(slug)
    if match:
        return match.group(1), int(match.group(2))
    if EMBEDDED_YEAR.search(slug):
        return None
    start_raw = parent.get("startDate")
    start = iso_day(start_raw)
    if not start or start_raw != start.isoformat():
        return None
    named_years = EMBEDDED_YEAR.findall(str(parent.get("name", "")))
    if named_years and (len(set(named_years)) != 1
                        or named_years[0] != str(start.year)):
        return None
    return slug, start.year


PRIVATE_NOTES = (
    "Édition annoncée dans les données structurées du site officiel ; "
    "dates de l'événement vérifiables. Lieu, séances, tarifs et "
    "coordonnées restent à confirmer."
)
PRIVATE_STATUS = "Édition et dates à confirmer indépendamment avant publication"
PRIVATE_CONFIDENCE = "Site officiel (JSON-LD privé, preuve publique requise)"
PUBLISHED_STATUS = "Édition et dates vérifiées indépendamment ; lieu et séances à confirmer"
PUBLISHED_CONFIDENCE = "Site officiel (JSON-LD vérifié indépendamment)"
ROW_KEYS = {
    "slug", "name", "startDate", "endDate", "city", "department",
    "region", "venue", "lat", "lon", "showOnMap",
    "dateRangeIsContinuous", "lineup", "bands", "price", "status",
    "officialSite", "source", "lastVerified", "notes",
    "verificationStatus", "sourceConfidence",
}
PRIVATE_KEYS = {"proofMode", "originSlug", "evidence", "verified_at"}



def no_same_edition_jsonld_contradiction(html, title, start, end):
    """Visible HTML is proof only when matching official JSON-LD agrees.

    An unrelated or previous-year event does not veto the future edition.
    Same-edition JSON-LD is never itself proof in HTML mode: it can only
    contradict, cancel, or corroborate the visible, independently fetched page.
    """
    parser = JsonLD()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError):
        return False
    for document in parser.documents[:30]:
        for event in walk(document):
            types = event.get("@type")
            if not isinstance(types, list):
                types = [types]
            types = {str(t).rsplit("/", 1)[-1].casefold() for t in types}
            if not types.intersection(ALLOWED_EVENT_TYPES):
                continue
            name = event.get("name")
            if (not isinstance(name, str)
                    or edition_name(name) != edition_name(title)
                    or str(start.year) not in
                       re.findall(r"\b20[2-4][0-9]\b", name)):
                continue
            status = str(event.get("eventStatus", "")).rsplit("/", 1)[-1].casefold()
            if (iso_day(event.get("startDate")) != start
                    or iso_day(event.get("endDate")) != end
                    or status in SENSITIVE_STATUSES):
                return False
    return True


# Direct organizer-operated event pages may display a service window that ends
# after midnight. Only the exact reviewed event/organizer and an explicit
# advertised programme interval can turn that into the previous calendar day.
_FR_WINDOW = re.compile(
    r"\bdu (?:[a-z]{3,9}\.? )?(?P<d1>\d{1,2}) (?P<m1>" + MONTH_WORD +
    r") (?P<y1>20[2-4]\d) a (?P<h1>\d{1,2}):(?P<n1>\d{2})"
    r"\s+au (?:[a-z]{3,9}\.? )?(?P<d2>\d{1,2}) (?P<m2>" + MONTH_WORD +
    r") (?P<y2>20[2-4]\d) a (?P<h2>\d{1,2}):(?P<n2>\d{2})\b")
_EN_WINDOW = re.compile(
    r"\bfrom (?:[a-z]+ )?(?P<m1>" + MONTH_WORD +
    r") (?P<d1>\d{1,2}),? (?P<y1>20[2-4]\d) at (?P<h1>\d{1,2}):(?P<n1>\d{2}) (?P<a1>am|pm)"
    r" to (?:[a-z]+ )?(?P<m2>" + MONTH_WORD +
    r") (?P<d2>\d{1,2}),? (?P<y2>20[2-4]\d) at (?P<h2>\d{1,2}):(?P<n2>\d{2}) (?P<a2>am|pm)\b")


def _ticket_window(match, year):
    try:
        g = match.groupdict()
        if int(g["y1"]) != year or int(g["y2"]) != year:
            return None
        first = date(year, MONTHS[g["m1"]], int(g["d1"]))
        last = date(year, MONTHS[g["m2"]], int(g["d2"]))
        hours = []
        for i in ("1", "2"):
            h, m = int(g["h"+i]), int(g["n"+i])
            ampm = g.get("a"+i)
            if not 0 <= m <= 59:
                return None
            if ampm:
                if not 1 <= h <= 12:
                    return None
                h = h % 12 + (12 if ampm == "pm" else 0)
            elif not 0 <= h <= 23:
                return None
            hours.append(h * 60 + m)
        if not 0 <= (last-first).days <= 8 or (last == first and hours[1] < hours[0]):
            return None
        return first, last, hours[1]
    except (ValueError, KeyError):
        return None


def reviewed_ticket_dates(html, parent, year):
    """No private URL, historical venue or guessed date becomes proof."""
    route = parent.get("_reviewedTicketRoute")
    if (not isinstance(route, dict) or route.get("role") != "official_organizer_box_office"
            or parent.get("officialSite") != route["url"]
            or not isinstance(html, str) or not 0 < len(html) <= 1_400_000):
        return None
    try:
        parser = _FestivalContent()
        parser.feed(html)
        parser.close()
        norm = lambda value: " ".join(re.findall(r"[a-z0-9]+", fold(value)))
        exact = norm(route["title"] + " " + str(route["number"]))
        headings = {norm(" ".join(parser.parts[a:b]))
                    for a, b, level in parser.heading_spans if level == 1}
        if headings != {exact}:
            return None
        text, outside = festival_visible_content(html)
        # Match the named organizer, not a platform name or an arbitrary link.
        organizer = re.escape(norm(route["organizer"]))
        identity = norm(text)
        if not re.search(r"(?<![a-z0-9])" + organizer + r"(?![a-z0-9])", identity):
            return None
        name = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(
            re.escape(x) for x in norm(route["title"]).split()) + r"(?![a-z0-9])")
        # A conflicting cancellation in the event announcement cannot be ignored.
        for mention in list(name.finditer(text))[:80]:
            if CANCEL.search(text[max(0, mention.start()-100):mention.end()+450]):
                return None
        windows = list(_FR_WINDOW.finditer(text)) + list(_EN_WINDOW.finditer(text))
        if len(windows) > 4 or any(
                not name.search(text[max(0,m.start()-450):m.end()+450])
                for m in windows):
            return None
        periods = {_ticket_window(m, year) for m in windows}
        if None in periods or len(periods) > 1:
            return None
        # Remove ONLY the explicitly labelled timed service window; ordinary
        # visible dates still have to agree. No date is derived from a title.
        for m in sorted(windows, key=lambda x:x.start(), reverse=True):
            text = text[:m.start()] + " " + text[m.end():]
        ranges = {(a,b) for _,_,a,b in explicit_ranges(text,year)}
        programme = dominant_visible_range(ranges)
        if ranges and (programme is None or not any(
                (a,b) == programme and name.search(text[max(0,i-300):j+420])
                for i,j,a,b in explicit_ranges(text,year))):
            return None
        if periods:
            first, last, close = next(iter(periods))
            if programme is None:
                # A same-day or ordinary late evening service date is exact;
                # a next-day-small-hours closing alone is not a programme day.
                if last > first and close < 360:
                    return None
                programme = (first,last)
            elif programme != (first,last):
                if not (programme[0] == first
                        and programme[1] + timedelta(days=1) == last
                        and close < 360):
                    return None
        if programme is None or any(
                (a,b) == programme for section in outside
                for _,_,a,b in explicit_ranges(section,year)):
            return None
        start,end = programme
        # Structured data for the exact numbered event must also agree (an
        # explicitly timed overnight closing can agree with the programme).
        jsonld = JsonLD()
        jsonld.feed(html)
        jsonld.close()
        for document in jsonld.documents[:30]:
            for event in walk(document):
                types = event.get("@type", [])
                if not isinstance(types, list):
                    types = [types]
                if not {str(t).rsplit("/",1)[-1].casefold() for t in types}.intersection(ALLOWED_EVENT_TYPES):
                    continue
                if norm(event.get("name","")) not in (exact,norm(route["title"]+" "+str(year))):
                    continue
                raw = event.get("endDate","")
                status = str(event.get("eventStatus","")).rsplit("/",1)[-1].casefold()
                ev_end = iso_day(raw)
                if (iso_day(event.get("startDate")) != start or status in SENSITIVE_STATUSES
                        or (ev_end != end and not (
                            ev_end == end+timedelta(days=1) and periods
                            and next(iter(periods))[1] == ev_end
                            and re.match(r"^\d{4}-\d{2}-\d{2}T0[0-5]:", str(raw))))):
                    return None
        return start,end
    except (TypeError, ValueError, UnicodeError, KeyError, OverflowError):
        return None


def validate_structured_edition(proposal, parent, html, today, proof_mode=PROOF_MODE,
                                allow_skipped_archive_years=False):
    """Return sanitized new row or None; never partially accept."""
    if not (isinstance(proposal, dict) and isinstance(parent, dict)
            and isinstance(html, str) and 0 < len(html) <= 1_400_000):
        return None
    if set(proposal) != ROW_KEYS | PRIVATE_KEYS:
        return None
    if (proof_mode not in (PROOF_MODE, HTML_PROOF_MODE)
            or proposal.get("proofMode") != proof_mode):
        return None
    old_slug, new_slug = parent.get("slug"), proposal.get("slug")
    parent_identity = pinned_parent_identity(parent)
    new_match = SLUG.fullmatch(new_slug) if isinstance(new_slug, str) else None
    if parent_identity is None or new_match is None:
        return None
    base_slug, old_year = parent_identity
    year = int(new_match.group(2))
    if not (year in (2027, 2028) and year > old_year
            and (year == old_year + 1 or allow_skipped_archive_years)
            and base_slug == new_match.group(1)
            and proposal["originSlug"] == old_slug):
        return None
    title = proposal["name"]
    url = parent.get("officialSite")
    if not (isinstance(title, str) and 8 <= len(title) <= 180
            and isinstance(parent.get("name"), str)
            and len(edition_name(title)) >= 8
            and edition_name(title) == edition_name(parent["name"])
            and re.search(r"\b" + str(year) + r"\b", title)
            and isinstance(url, str) and url.startswith("https://")
            and proposal["officialSite"] == proposal["source"] == url
            and proposal["evidence"] == [url]):
        return None
    start = iso_day(proposal["startDate"])
    end = iso_day(proposal["endDate"])
    checked = iso_day(proposal["lastVerified"])
    received = iso_day(today)
    if not (start and end and checked and received
            and proposal["startDate"] == start.isoformat()
            and proposal["endDate"] == end.isoformat()
            and proposal["lastVerified"] == checked.isoformat()
            and proposal["verified_at"] == proposal["lastVerified"]
            and checked <= received <= start
            and start.year == end.year == year
            and 0 <= (end - start).days <= 7):
        return None
    if not (proposal["status"] == "Annoncé"
            and proposal["showOnMap"] is False
            and proposal["dateRangeIsContinuous"] is False
            and proposal["lineup"] == []
            and type(proposal["bands"]) is int and proposal["bands"] == 0
            and all(proposal[k] is None for k in (
                "city", "department", "region", "venue", "lat", "lon", "price"))
            and proposal["notes"] == PRIVATE_NOTES
            and proposal["verificationStatus"] == PRIVATE_STATUS
            and proposal["sourceConfidence"] == PRIVATE_CONFIDENCE):
        return None
    # Structured markup must not resurrect an explicitly separate concert
    # when that exact interval is visible only in off-festival programming.
    # Real same-day festival editions remain possible if independently
    # identified in the remaining visible festival context.
    try:
        _, outside = festival_visible_content(html)
    except (TypeError, ValueError, UnicodeError):
        return None
    if (any((first, last) == (start, end)
            for section in outside
            for _, _, first, last in explicit_ranges(section, year))
            and not visible_official_edition(html, title, start, end)):
        return None
    if proof_mode == HTML_PROOF_MODE:
        if parent.get("_reviewedTicketRoute"):
            if reviewed_ticket_dates(html, parent, year) != (start, end):
                return None
        elif (not visible_official_edition(html, title, start, end)
                or not no_same_edition_jsonld_contradiction(
                    html, title, start, end)):
            return None
    else:
        parser = JsonLD()
        parser.feed(html)
        seen_matching = False
        for document in parser.documents[:30]:
            for event in walk(document):
                types = event.get("@type")
                if not isinstance(types, list):
                    types = [types]
                types = {str(t).rsplit("/", 1)[-1].casefold() for t in types}
                if not types.intersection(ALLOWED_EVENT_TYPES):
                    continue
                event_name = event.get("name")
                if (not isinstance(event_name, str)
                        or edition_name(event_name) != edition_name(title)
                        or str(year) not in re.findall(r"\b20[2-4][0-9]\b", event_name)):
                    continue
                # Any conflicting same-edition event invalidates the whole page.
                ev_start = iso_day(event.get("startDate"))
                ev_end = iso_day(event.get("endDate"))
                status = str(event.get("eventStatus", "")).rsplit("/", 1)[-1].casefold()
                if (event_name.strip() != title.strip()
                        or ev_start != start or ev_end != end
                        or status in SENSITIVE_STATUSES):
                    return None
                seen_matching = True
        if not seen_matching:
            return None
    result = {k: proposal[k] for k in ROW_KEYS}
    result["verificationStatus"] = PUBLISHED_STATUS
    if proof_mode == HTML_PROOF_MODE:
        result["notes"] = (
            "Édition annoncée sur une page du site officiel ; dates visibles "
            "revérifiées. Lieu, séances, tarifs et coordonnées à confirmer."
        )
    result["sourceConfidence"] = (
        "Site officiel (HTML visible vérifié indépendamment)"
        if proof_mode == HTML_PROOF_MODE else PUBLISHED_CONFIDENCE)
    return result


def validate_archived_structured_edition(proposal, archived, html, today,
                                         proof_mode=ARCHIVED_PROOF_MODE):
    """Require 2027/2028 JSON-LD on the pinned ARCHIVE first-party homepage.

    The historical edition is an identity and network-origin reference only.
    It is never evidence of the next edition, its date, address, artists,
    tickets or map pin. The organizer's current JSON-LD is re-fetched by the
    existing public cloud publisher, not supplied from the private proposal.
    """
    if (not isinstance(proposal, dict) or not isinstance(archived, dict)
            or proof_mode not in (ARCHIVED_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
                                  ARCHIVED_BROWSER_PROOF_MODE)
            or proposal.get("proofMode") != proof_mode
            or proposal.get("originSlug") != archived.get("slug")):
        return None
    old_start = iso_day(archived.get("startDate"))
    old_end = iso_day(archived.get("endDate"))
    verified_today = iso_day(today)
    last_year = archived.get("lastKnownYear")
    if (type(last_year) is not int or old_start is None or old_end is None
            or verified_today is None
            or not old_start <= old_end < verified_today
            or old_start.year != last_year or old_end.year != last_year):
        return None
    # An alternate route is available only through the reviewed registry and
    # the original immutable archive. Never use a private URL to select a host.
    alternate = None
    if proof_mode == ARCHIVED_HTML_PROOF_MODE:
        begin = iso_day(proposal.get("startDate"))
        if begin:
            alternate = alternate_archived_parent(archived, begin.year)
    use_alternate = (alternate is not None
                     and proposal.get("officialSite") == alternate["officialSite"])
    if use_alternate:
        archived = alternate
    elif not isinstance(archived.get("officialSite"), str):
        return None
    # Reuse the stricter published-parent validator unchanged, with an
    # internal proof-mode adapter. A forged field or extra key still fails.
    internal_mode = (HTML_PROOF_MODE if proof_mode in (
        ARCHIVED_HTML_PROOF_MODE, ARCHIVED_BROWSER_PROOF_MODE) else PROOF_MODE)
    adapted = dict(proposal, proofMode=internal_mode)
    result = validate_structured_edition(
        adapted, archived, html, today, proof_mode=internal_mode,
        allow_skipped_archive_years=True)
    if result is not None and archived.get("_reviewedTicketRoute") and use_alternate:
        result["verificationStatus"] = "Édition vérifiée sur la billetterie officielle de l'organisateur ; lieu et coordonnées à confirmer"
        result["sourceConfidence"] = "Billetterie officielle de l'organisateur, revérifiée indépendamment"
    elif result is not None:
        result["verificationStatus"] = (
            ("Édition vérifiée sur une annonce officielle de la salle ; "
             "lieu et coordonnées de la nouvelle édition à confirmer")
            if use_alternate else
            ("Édition vérifiée sur le site officiel de l'archive ; "
             "lieu et coordonnées 2027 non confirmés")
        )
    return result


def conflicts_with_existing(proposal, calendar, history):
    """Block duplicate identities even when slugs differ or archives hold it."""
    slug = proposal.get("slug")
    title = proposal.get("name")
    start = proposal.get("startDate")
    if not (isinstance(slug, str) and isinstance(title, str)
            and isinstance(start, str)):
        return True
    year = start[:4]
    for row in list(calendar) + list(history):
        if row.get("slug") == slug:
            return True
        row_name = row.get("name", "")
        row_year = str(row.get("startDate") or "")[:4]
        if (isinstance(row_name, str)
                and edition_name(row_name) == edition_name(title)
                and (row_year == year or
                     year in re.findall(r"\b20[2-4][0-9]\b", row_name))):
            return True
    return False

