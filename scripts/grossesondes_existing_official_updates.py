"""Recheck updates for already SIGNED festivals on their official first-party sites.

No closed lists of festivals, artists, places or domains. One official site is
a sufficient editorial source; the cloud Publisher itself re-fetches it and
only follows bounded, safe same-host news/line-up/ticket links. A checksum
change, an undated old edition or an external news site cannot modify data.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
from math import ceil
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from dns_pinned_https import (fetch_public_html, safe_public_url, OfficialHTTPStatusError,
                             OfficialHTMLSizeError)
from source_qualification import classify
from grossesondes_reviewed_venue_city import reviewed_box_office, reviewed_current_city, reviewed_venue_route
from future_city_preflight import (
    exact_edition_city, _normal as normal_city, _EditionTitle,
    current_edition_description, _city_from_multivenue_edition,
)
from future_geo_preflight import official_access_links
from official_admin_communes import verified_commune, verified_unique_current_commune
from grossesondes_official_status import (
    CANCELLED, POSTPONED, explicit_statuses, apply_status,
)
from grossesondes_admin_marker import historical_proof
from grossesondes_dated_ticket_tables import dated_ticket_table_summary, parse_dated_ticket_summary
from grossesondes_announced_tariffs import (
    announced_tariffs, parse_announced_tariffs, linked_split_calendar_tariffs,
    reviewed_category_tariffs,
)
from grossesondes_institutional_edition import VisibleInstitutionHeadings
from grossesondes_archived_html_intake import (
    official_date, official_structured_date, matching_official_jsonld_present,
)
from grossesondes_official_html_edition import (
    VisibleText, VisibleParagraphs, VOID, MONTHS as OFFICIAL_MONTHS, CANCEL as OFFICIAL_CANCELLATION,
    explicit_ranges as current_visible_ranges,
    fold as official_date_fold, visible_official_edition,
)
from grossesondes_visible_artist_cards import read_artist_cards
from grossesondes_signed_daily_ticket_roster import (
    signed_daily_ticket_url, signed_daily_ticket_roster,
    direct_single_day_ticket_url, direct_single_day_ticket_update,
)
from grossesondes_counted_biography_roster import counted_biography_roster

MAX_LINKS = 5
MAX_HOSTS = 8
MAX_PUBLISHER_POSTERS = 2
COMMUNE_FIELDS = frozenset((
    "city", "lat", "lon", "showOnMap", "geoCity", "geoPrecision",
    "geoInsee", "geoSource", "geoVerification",
))
DATE_FIELDS = frozenset((
    "startDate", "endDate", "days", "dateRangeIsContinuous",
    "status", "verificationStatus",
))
CHANGEABLE = (frozenset(("lineup", "bands", "price", "notes", "lastVerified", "auditSources", "venue"))
              | COMMUNE_FIELDS | DATE_FIELDS | {"futureVenueConfirmed"})
ROLE = re.compile(r"\b(?:programme|programmation|line up|lineup|groupes?|noms|artistes?|"
                  r"annonce|affiche|actualites?|news|billetterie|tarifs?|pass|"
                  r"annulation|annule|report|reporte|cancelled|postponed|202[7-9])\b")
GENRE_LIST = re.compile(r"\b(?:groupes?|noms|artistes?|programmation|lineup|affiche|ils seront)\b")
ANNOUNCE = re.compile(r"\b(?:nouveaux?|annonces?|programmation|affiche|ils seront|trois groupes)\b")
SENSITIVE = re.compile(r"\b(?:annule|annulee|reportee|cancelled|postponed)\b")
PRICE = re.compile(r"(\d{2,4}(?:[,.]\d{2})?)\s*€")
PASS = re.compile(r"\bpass\s*([1-7])\s*(?:jours?|j)\b")
# A trusted festival page can announce a new normal-price tier at the exact
# moment its EARLY BIRD tier sells out. The sentence must affirm the CURRENT
# pass is available and bind the category and price locally.
NORMAL_PRICE_AVAILABLE = re.compile(
    r"\bpass\s*([1-7])\s*(?:jours?|j)\s+"
    # Both official constructions identify the NEW normal-price tier:
    # "Pass 4J est désormais disponible au tarif normal de 239 €" and
    # "Pass 4J passe au tarif normal de 239 €". The latter commonly shares
    # a teaser with "Pass 1J reste en vente" without stating any 1J price.
    r"(?:est\s+(?:d[eé]sormais\s+)?disponible\s+au\s+|"
    r"passe\s+au\s+)"
    r"tarif\s+(?:normal|public)\s+de\s+"
    r"(\d{2,4}(?:[,.]\d{2})?)\s*€", re.I)



def fold(s):
    s = unicodedata.normalize("NFKD", str(s)).casefold()
    return " ".join(re.findall(r"[a-z0-9]+",
                    "".join(c for c in s if not unicodedata.combining(c))))


def key(s):
    return fold(s).replace(" ", "")




def literal_reservation_button_leads(html, *, diagnostic=None, context_targets=None):
    """Recognize a literal CMS navigation declaration, for diagnostics ONLY.

    Never execute JavaScript, click, fetch a destination or grant publication
    authority. This recognizes only the exact, observed x5engine button form;
    a generic script, variable, computed URL or mixed action is not a link.
    """
    from official_ticket_links import provider_for_host

    if diagnostic is None:
        diagnostic = {}
    diagnostic.update(outcome="INVALID_INPUT", html_bytes=0, buttons=0,
                      onclick_buttons=0, cms_action_buttons=0, literal_actions=0,
                      rejected_context=0, rejected_attributes=0, rejected_target=0,
                      rejected_label=0, accepted_targets=0)

    def bump(field):
        diagnostic[field] = min(10000, diagnostic[field] + 1)

    if not isinstance(html, str):
        return set()
    try:
        diagnostic["html_bytes"] = len(html.encode("utf-8"))
        if not 0 < diagnostic["html_bytes"] <= 650_000:
            diagnostic["outcome"] = "HTML_SIZE_LIMIT"
            return set()

        class Buttons(VisibleText):
            def __init__(self):
                super().__init__()
                self.active = None
                self.targets = set()

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                duplicate_attrs = len(a) != len(attrs)
                if (tag in ("nav", "footer", "header", "aside", "form", "template")
                        or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                     a.get("style") or "", re.I)
                        or "disabled" in a or a.get("aria-disabled") == "true"):
                    attrs = list(attrs) + [("hidden", "")]
                super().handle_starttag(tag, attrs)
                if tag != "button":
                    return
                bump("buttons")
                action = a.get("onclick") or ""
                if action:
                    bump("onclick_buttons")
                if "x5engine.utils.location" in action:
                    bump("cms_action_buttons")
                if self.active is not None:
                    self.active = None
                    return
                if (duplicate_attrs
                        or a.get("role") != "link" or a.get("type") != "button"
                        or any(k in a for k in ("form", "formaction", "href"))
                        or any(k.startswith("on") and k != "onclick" for k in a)):
                    if "x5engine.utils.location" in action:
                        bump("rejected_attributes")
                    return
                match = re.fullmatch(
                    r"""x5engine\.utils\.location\((['"])(https://[^'"\\\s]+)\1\);?""",
                    action.strip())
                if not match:
                    return
                bump("literal_actions")
                hidden = self.hidden()
                if hidden:
                    bump("rejected_context")
                    if context_targets is None:
                        return
                target = match[2]
                if (len(target) > 500 or any(c in target for c in ("%", "\\", "?", "#"))
                        or any(ord(c) < 33 for c in target)):
                    if not hidden:
                        bump("rejected_target")
                    return
                parts = urlsplit(target)
                if (not provider_for_host(parts.hostname) or parts.username is not None
                        or parts.password is not None or parts.port not in (None, 443)
                        or parts.path in ("", "/") or ".." in parts.path.split("/")
                        or safe_public_url(target) != target):
                    if not hidden:
                        bump("rejected_target")
                    return
                if hidden:
                    if len(context_targets) <= 12:
                        context_targets.add(target)
                    return
                self.active = (len(self.stack), len(self.parts), target)

            def handle_endtag(self, tag):
                if self.active is not None:
                    depth, begin, target = self.active
                    if tag == "button" and len(self.stack) == depth:
                        if fold(" ".join(self.parts[begin:])) in (
                                "reserver", "reserver vos billets", "reserver votre billet"):
                            self.targets.add(target)
                        else:
                            bump("rejected_label")
                        self.active = None
                super().handle_endtag(tag)
                if self.active is not None and len(self.stack) < self.active[0]:
                    self.active = None

        parser = Buttons()
        parser.feed(html)
        parser.close()
        if len(parser.targets) > 12:
            diagnostic["outcome"] = "TARGET_LIMIT"
            return set()
        diagnostic["accepted_targets"] = len(parser.targets)
        diagnostic["outcome"] = ("TARGETS_FOUND" if parser.targets else
                                 "NO_ACCEPTED_TARGET")
        return parser.targets
    except (ValueError, TypeError, UnicodeError, RecursionError):
        diagnostic["outcome"] = "PARSE_FAILED"
        return set()


def rendered_ticket_calendar_review(raw, rendered, row, today, *, fetch, diagnostic):
    """Bounded independent vendor read; no location publication authority."""
    from ticket_provider_probe import billetweb_calendar_city_review
    from structured_evidence import normalize
    diagnostic.update(outcome="INELIGIBLE", publication_authorized=False)
    try:
        begin = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        site = row["officialSite"]
        name = row["name"]
        if (safe_public_url(site) != site or not isinstance(name, str)
                or not date.fromisoformat(today) <= begin <= end
                or begin.year != end.year or not name.endswith(" " + str(begin.year))
                or row.get("cancelled") is True
                or row.get("status") in (CANCELLED, POSTPONED)):
            return
        hidden_targets, raw_counts = set(), {}
        visible = literal_reservation_button_leads(
            raw, diagnostic=raw_counts, context_targets=hidden_targets)
        rendered_counts = {}
        targets = literal_reservation_button_leads(rendered, diagnostic=rendered_counts)
        diagnostic.update(raw_context_targets=len(hidden_targets),
                          rendered_targets=len(targets))
        if (visible or raw_counts["outcome"] != "NO_ACCEPTED_TARGET"
                or not raw_counts["literal_actions"]
                or raw_counts["literal_actions"] != raw_counts["rejected_context"]
                or rendered_counts["outcome"] != "TARGETS_FOUND"
                or len(targets) != 1 or hidden_targets != targets):
            diagnostic["outcome"] = "NO_UNIQUE_CORROBORATED_TARGET"
            return
        target = next(iter(targets))
        parts = urlsplit(target)
        if (parts.hostname not in ("www.billetweb.fr", "billetweb.fr")
                or not re.fullmatch(r"/[a-zA-Z0-9-]+", parts.path)):
            diagnostic["outcome"] = "UNSUPPORTED_VENDOR"
            return
        # Nominate only a path containing the exact signed brand and year,
        # optionally followed by the printed positive ordinal edition.
        if not re.fullmatch(re.escape(normalize(name)) + r"(?: [1-9]\d{0,2})?",
                            normalize(parts.path[1:])):
            diagnostic["outcome"] = "TARGET_EDITION_MISMATCH"
            return
        diagnostic["outcome"] = "VENDOR_FETCH_FAILED"
        try:
            html = fetch(target)
        except OfficialHTTPStatusError as exc:
            diagnostic["http_status"] = exc.status_code
            return
        except (OSError, TimeoutError, ValueError, UnicodeError, TypeError, KeyError):
            return
        proof = billetweb_calendar_city_review(html, row, target)
        diagnostic["outcome"] = ("EXACT_CALENDAR_CITY_REVIEW" if proof else
                                 "VENDOR_CALENDAR_CITY_UNPROVEN")
        # Return fresh proof only in-process; never export the raw URL/city in diagnostics.
        if proof:
            return {"city": proof["city"], "ticket_source": target}
    except (ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        return


def signed_programmer_city_url(row):
    """Only a previously SIGNED official co-organizer/programmer source.

    Never take a new URL from a private intake patch, website link, or
    candidate. The signed public row must already identify the professional
    programming role and include this exact source in its audited URLs.
    """
    if not isinstance(row, dict):
        return None
    source, audit = row.get("source"), row.get("auditSources")
    trust = fold(row.get("sourceConfidence", ""))
    if (not isinstance(source, str)
            or source == row.get("officialSite")
            or not isinstance(audit, list) or source not in audit
            or not trust.startswith("organisateur programmateur officiel")
            or safe_public_url(source) is None):
        return None
    return source


def signed_programmer_current_city(html, row):
    """Current future-year city of exactly ONE festival on an official index.

    The festival heading, dated next edition, and named municipal production
    must all belong to the SAME visible h1/h2 section. A generic page footer,
    an adjacent festival's city/date or an archive never authorizes a marker.
    Only verifies the pre-existing signed town; returns no GPS or venue.
    """
    if (signed_programmer_city_url(row) is None
            or not isinstance(html, str) or not 0 < len(html) <= 650_000
            or not isinstance(row.get("city"), str)
            or not isinstance(row.get("department"), str)
            or not isinstance(row.get("name"), str)):
        return False
    try:
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
    except (KeyError, TypeError, ValueError):
        return False
    match = re.fullmatch(r"(.{8,160})\s+(20[2-4]\d)", row["name"].strip())
    if (match is None or int(match.group(2)) != start.year
            or end.year != start.year or end < start
            or (end - start).days > 7):
        return False
    expected = key(match.group(1))
    parser = VisibleInstitutionHeadings()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return False
    headings = [i for i, label in enumerate(parser.headings)
                if key(label) == expected]
    if len(headings) != 1:
        return False
    index = headings[0]
    begin = parser.heading_starts[index]
    finish = (parser.heading_starts[index + 1]
              if index + 1 < len(parser.headings) else len(parser.parts))
    section = " ".join(" ".join(parser.parts[begin:finish]).split())
    if not 15 <= len(section) <= 1800:
        return False
    visible = fold(section)
    years = set(re.findall(r"(?<!\d)20[2-4]\d(?!\d)", visible))
    if years != {str(start.year)} or OFFICIAL_CANCELLATION.search(visible):
        return False
    dates = {(a, b) for _, _, a, b
             in current_visible_ranges(visible, start.year)}
    if dates != {(start, end)} or "prochaine edition" not in visible:
        return False
    city_words = fold(row["city"]).split()
    if not 1 <= len(city_words) <= 6:
        return False
    city = r"\s+".join(re.escape(word) for word in city_words)
    municipal = (r"\b(?:production|organisation)\s+"
                 r"(?:mairie|ville|commune)\s+(?:de|du|d)\s+"
                 + city + r"\b")
    return re.search(municipal, visible) is not None



def _reprove_signed_municipal_origin(city, site):
    """Fresh Geo/DILA attribution for an already signed and re-read URL.

    Unlike discovery of an unknown edition, the exact official event page
    is already known. Do not require the rotating agenda index to rediscover
    that page a second time. DILA must still identify the identical origin.
    """
    from national_municipal_source_research import (
        verified_commune, mairie_records_url, fetch_dila_records,
        verified_mairie_site, INSEE,
    )
    admin = verified_commune(city)
    if not isinstance(admin, dict):
        return False
    name, code = admin.get("city"), admin.get("codeInsee")
    if (not isinstance(name, str) or normal_city(name) != normal_city(city)
            or not isinstance(code, str) or not INSEE.fullmatch(code)):
        return False
    root = verified_mairie_site(fetch_dila_records(mairie_records_url(code)), code, name)
    return root == "https://" + urlsplit(site).netloc + "/"


def valid_municipal_venue_label(value):
    return (isinstance(value, str) and 7 <= len(value) <= 100
            and value == " ".join(value.split())
            and not any(ord(ch) < 32 or ch in "<>{}" for ch in value))


def municipal_venue_note(row):
    """Reconcile only the exact legacy municipal note, not arbitrary prose."""
    from grossesondes_openagenda_linked_edition import (
        MUNICIPAL_PUBLIC_NOTES, MUNICIPAL_PUBLIC_CONFIDENCE,
    )
    if (row.get("sourceConfidence") != MUNICIPAL_PUBLIC_CONFIDENCE
            or row.get("notes") != MUNICIPAL_PUBLIC_NOTES
            or row.get("geoPrecision") != "commune"
            or row.get("showOnMap") is not True
            or not valid_municipal_venue_label(row.get("venue"))):
        return row.get("notes")
    geo = row.get("geoVerification")
    if (not isinstance(geo, dict)
            or geo.get("proofMode") != "current-edition-commune-direct-official.v1"
            or geo.get("markerMeaning") != "centre_indicatif_de_commune"):
        return row.get("notes")
    return ("Dates et genre revérifiés sur une fiche municipale officielle ; "
            "salle confirmée, artistes à confirmer ; "
            "repère indicatif au centre de la commune.")


def municipal_lineup_note(row):
    """Remove only the exact stale municipal roster caveat."""
    from grossesondes_openagenda_linked_edition import MUNICIPAL_PUBLIC_CONFIDENCE
    legacy = ("Dates et genre revérifiés sur une fiche municipale officielle ; "
              "salle confirmée, artistes à confirmer ; "
              "repère indicatif au centre de la commune.")
    if (row.get("sourceConfidence") == MUNICIPAL_PUBLIC_CONFIDENCE
            and row.get("notes") == legacy
            and row.get("geoPrecision") == "commune"
            and row.get("showOnMap") is True
            and valid_municipal_venue_label(row.get("venue"))
            and isinstance(row.get("lineup"), list) and row["lineup"]
            and row.get("bands") == len(row["lineup"])):
        return ("Dates et genre revérifiés sur une fiche municipale officielle ; "
                "salle confirmée, artistes annoncés sur la source officielle ; "
                "repère indicatif au centre de la commune.")
    return row.get("notes")


def signed_municipal_venue_city(html, row, today, fetch=fetch_public_html,
                                municipal_prover=None, diagnostic=None):
    """Reprove a signed municipal event and its explicitly named venue.

    The municipality in the page title is a search selector, not location
    proof. Require the exact current festival and dates, a venue named in
    that event's section, a same-origin venue page with the exact heading
    and a nearby postal address, and fresh Geo/DILA origin attribution.
    Only the commune can subsequently be resolved to an indicative centre.
    """
    from grossesondes_openagenda_linked_edition import (
        MUNICIPAL_PUBLIC_CONFIDENCE, _municipal_detail_dates,
        _municipal_heading_matches, municipal_selector,
    )
    from national_municipal_pages_preflight import safe_same_host_article

    def stage(value):
        if diagnostic is not None:
            diagnostic["municipal_venue"] = value

    class MunicipalHeadings(VisibleInstitutionHeadings):
        # Site-wide navigation and legal/contact footers cannot prove a
        # particular event or venue address. Keep local content headers.
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer") or dict(attrs).get("role") == "contentinfo":
                attrs = list(attrs) + [("hidden", "")]
            super().handle_starttag(tag, attrs)

    class MunicipalAnchors(VisibleText):
        # Track visible links with the same tag-aware hidden stack as the
        # edition parser. A void/self-closing element cannot accidentally
        # unhide a descendant or leave the rest of a large menu concealed.
        def __init__(self):
            super().__init__()
            self.anchors = []
            self.current = None

        def handle_starttag(self, tag, attrs):
            super().handle_starttag(tag, attrs)
            if tag == "a":
                href = dict(attrs).get("href")
                self.current = (href, []) if (
                    not self.hidden() and isinstance(href, str)) else None

        def handle_data(self, data):
            if self.current is not None and not self.hidden():
                if len(self.current[1]) < 40:
                    self.current[1].append(data)

        def handle_endtag(self, tag):
            if tag == "a":
                if self.current is not None and not self.hidden():
                    if len(self.anchors) < 2000:
                        self.anchors.append((self.current[0], "".join(self.current[1])))
                self.current = None
            super().handle_endtag(tag)

    stage("ineligible_signed_source")
    if (not isinstance(row, dict)
            or row.get("sourceConfidence") != MUNICIPAL_PUBLIC_CONFIDENCE
            or row.get("source") != row.get("officialSite")
            or not isinstance(html, str) or not 0 < len(html) <= 650_000):
        return None
    site = row.get("officialSite")
    if not isinstance(site, str) or safe_public_url(site) != site:
        return None
    try:
        name = row["name"]
        year = int(name.rsplit(" ", 1)[-1])
        dates = (row["startDate"], row["endDate"])
        stage("edition_date_or_genre_not_reproved")
        if _municipal_detail_dates(html, name, year, today) != (True, dates):
            return None
        stage("municipal_title_selector_missing")
        title = _EditionTitle()
        title.feed(html)
        title.close()
        # Some CMS append the identical site identity to a title that
        # already contains it. Accept only a verbatim repeated suffix,
        # never a second municipality or an arbitrary trailing string.
        match = re.fullmatch(
            r".{8,180}?\s+[-–—]\s+(.{2,80}?),\s*site officiel de la mairie"
            r"(?:\s+\1,\s*site officiel de la mairie)?",
            " ".join(" ".join(title.parts).split()), re.I)
        if match is None or not municipal_selector(match.group(1)):
            return None
        city = match.group(1)
        stage("signed_city_conflict")
        if row.get("city") and normal_city(row["city"]) != normal_city(city):
            return None
        stage("event_heading_not_unique")
        heading = MunicipalHeadings()
        heading.feed(html)
        heading.close()
        matches = [i for i, label in enumerate(heading.headings)
                   if _municipal_heading_matches(label, name, year)]
        if len(matches) != 1 or len(heading.headings) != len(heading.heading_starts):
            return None
        index = matches[0]
        start = heading.heading_starts[index]
        end = (heading.heading_starts[index + 1]
               if index + 1 < len(heading.heading_starts) else len(heading.parts))
        section = fold(" ".join(heading.parts[start:end]))
        anchors = MunicipalAnchors()
        anchors.feed(html)
        anchors.close()
        root = "https://" + urlsplit(site).netloc + "/"
        stage("no_visible_same_origin_venue_link")
        candidates = {}
        for href, label in anchors.anchors:
            venue = fold(label)
            if not 7 <= len(venue) <= 100:
                continue
            bare = re.sub(r"^(?:le|la|les|l)\s+", "", venue)
            if not re.search(r"\b(?:au|aux|a|a la|a l|dans|dans le|dans la)\s+"
                             + re.escape(bare) + r"\b", section):
                continue
            url = safe_same_host_article(href, site, root)
            if url and url != site and not urlsplit(url).query:
                candidates[url] = bare
        if not candidates:
            return None
        stage("ambiguous_venue_links")
        if len(candidates) > 3 or len(set(candidates.values())) != 1:
            return None
        proven = []
        stage("venue_heading_or_local_postal_address_missing")
        for url, venue in sorted(candidates.items()):
            body = fetch(url)
            if not isinstance(body, str) or not 0 < len(body) <= 650_000:
                return None
            parsed = MunicipalHeadings()
            parsed.feed(body)
            parsed.close()
            names = [i for i, label in enumerate(parsed.headings)
                     if re.sub(r"^(?:le|la|les|l)\s+", "", fold(label)) == venue]
            if len(names) != 1 or len(parsed.headings) != len(parsed.heading_starts):
                continue
            # Venue title and postal address must be in the same local
            # region of visible content, not an unrelated global footer.
            point = parsed.heading_starts[names[0]]
            nearby = fold(" ".join(parsed.parts[:point])[-800:] + " " +
                          " ".join(parsed.parts[point:])[:500])
            if not re.search(r"\b[0-9]{5}\s+" + re.escape(fold(city)) + r"\b",
                             nearby):
                continue
            display = " ".join(parsed.headings[names[0]].split())
            if not valid_municipal_venue_label(display):
                continue
            proven.append((url, display))
        if len(proven) != 1:
            return None
        stage("fresh_geo_dila_origin_not_reproved")
        if municipal_prover is not None:
            if municipal_prover(city, name, today, fetch=fetch) != (site, dates):
                return None
        elif not _reprove_signed_municipal_origin(city, site):
            return None
        stage("accepted")
        return {"slug": row["slug"], "city": city, "source": site,
                "venue_source": proven[0][0], "venue_name": proven[0][1]}
    except (OSError, TimeoutError, ValueError, TypeError, UnicodeError, KeyError):
        return None


def current_official_access_city(home_html, access_html, row, today):
    """Bind an explicitly current site plan to a named venue and postal town.

    The signed homepage must independently print the exact future dates.
    The linked access page must explicitly name the festival in a venue
    sentence, repeat the town in an adjacent postal address, and identify
    its plan as the current edition. A historical gallery, footer or
    parking address cannot establish a commune.
    """
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (start < date.fromisoformat(today) or start.year != end.year
                or not 0 <= (end-start).days <= 7):
            return None
        brand = fold(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
        if len(brand.replace(" ", "")) < 6:
            return None
        from grossesondes_official_html_edition import festival_visible_content
        home_visible, _ = festival_visible_content(home_html)
        ranges = {(a, z) for _, _, a, z in current_visible_ranges(home_visible, start.year)}
        if ranges != {(start, end)} or not re.search(
                r"\b" + re.escape(brand) + r"\b", fold(home_visible)):
            return None
        class AccessPage(Page):
            def handle_starttag(self, tag, attrs):
                if tag in ("footer", "nav", "aside", "header", "address"):
                    attrs = list(attrs) + [("hidden", None)]
                super().handle_starttag(tag, attrs)
        parsed = AccessPage()
        parsed.feed(access_html)
        parsed.close()
        blocks = [v["text"] for v in parsed.blocks]
        normalized = [fold(v) for v in blocks]
        if SENSITIVE.search(" ".join(normalized)):
            return None
        years = set()
        for value in normalized:
            if ("plan" in value and re.search(r"\b" + re.escape(brand) + r"\b", value)):
                years.update(re.findall(r"\bedition\s+(20[2-4]\d)\b", value))
        if years != {str(start.year)}:
            return None
        found = {}
        for i, value in enumerate(normalized[:-1]):
            match = re.fullmatch(
                r"(?:le |la |l )?" + re.escape(brand) +
                r"\s+(?:se deroule|se tient|a lieu)\s+(?:sur|dans|au|a)\s+.{3,130}\s+a\s+([a-z][a-z ]{1,60})", value)
            if not match:
                continue
            address = re.search(r"\b(\d{5})\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’ -]{1,60})\s*$",
                                blocks[i+1])
            if not address or fold(address[2]) != match[1]:
                continue
            found[(fold(address[2]), address[1])] = address[2].strip()
        if len(found) != 1:
            return None
        (_, postcode), city = next(iter(found.items()))
        return city, postcode
    except (ValueError, TypeError, KeyError, UnicodeError):
        return None


def signed_evening_structured_date(html, row, *, diagnostic=None):
    """Corroborate an already signed one-night event ending after midnight.

    Never authorizes a new date, shortens a multi-day festival or guesses an
    absent end time. Require exact visible calendar and a current named
    JSON-LD event with explicit Paris-local offsets and bounded overnight
    times. Every matching structured event must agree. No archive changes.
    """
    from datetime import datetime, timedelta, time
    from zoneinfo import ZoneInfo
    from grossesondes_structured_roster import JsonLD, walk, ALLOWED_EVENT_TYPES, SENSITIVE_STATUSES
    from grossesondes_official_html_edition import festival_visible_content
    def stage(value):
        if diagnostic is not None:
            diagnostic["outcome"] = value
    stage("INELIGIBLE")
    try:
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return None
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        name = row["name"]
        if (start != end or not name.endswith(" " + str(start.year))
                or row.get("cancelled") is True
                or row.get("status") in ("Annulé", "Reporté")):
            return None
        parent = {"name": re.sub(r"\s+20[2-4]\d$", "", name)}
        parser = JsonLD()
        parser.feed(html)
        parser.close()
        events = []
        for document in parser.documents[:30]:
            for event in walk(document):
                types = event.get("@type")
                if not isinstance(types, list):
                    types = [types]
                if (isinstance(event.get("name"), str)
                        and event["name"].strip() == name
                        and {str(t).rsplit("/", 1)[-1].casefold() for t in types}
                           .intersection(ALLOWED_EVENT_TYPES)):
                    events.append(event)
        if diagnostic is not None:
            diagnostic["matching_event_count"] = len(events)
        if not events:
            stage("NO_MATCHING_STRUCTURED_EVENT")
            return None
        pairs = set()
        for event in events:
            if str(event.get("eventStatus", "")).rsplit("/", 1)[-1].casefold() in SENSITIVE_STATUSES:
                stage("SENSITIVE_STRUCTURED_STATUS")
                return None
            raw_start, raw_end = event.get("startDate"), event.get("endDate")
            if diagnostic is not None:
                # Only calendar shape flags, never raw untrusted JSON values.
                diagnostic["end_present"] = raw_end is not None
            pattern = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?[+-]\d{2}:\d{2}"
            if not all(isinstance(v, str) and re.fullmatch(pattern, v)
                       for v in (raw_start, raw_end)):
                stage("MISSING_OR_NONEXPLICIT_TIMES")
                return None
            first, last = map(datetime.fromisoformat, (raw_start, raw_end))
            paris = ZoneInfo("Europe/Paris")
            if any(v.astimezone(paris).replace(tzinfo=None) != v.replace(tzinfo=None)
                   for v in (first, last)):
                stage("LOCAL_OFFSET_CONFLICT")
                return None
            if (first.date() != start or last.date() != start + timedelta(days=1)
                    or first.time() < time(16) or last.time() > time(6)
                    or not timedelta(0) < last - first <= timedelta(hours=12)):
                stage("NOT_ONE_BOUNDED_OVERNIGHT_EVENT")
                return None
            pairs.add((first, last))
        if len(pairs) != 1:
            stage("CONFLICTING_STRUCTURED_TIMES")
            return None
        stage("VISIBLE_CALENDAR_UNPROVEN")
        content, _outside = festival_visible_content(html)
        if (OFFICIAL_CANCELLATION.search(content)
                or official_date(html, parent, start.year) != (start, end)):
            return None
        stage("SIGNED_EVENING_CORROBORATED")
        return start, end
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return None


def signed_single_day_missing_structured_end(html, row, *, diagnostic=None):
    """Corroborate an already signed one-day calendar with an absent JSON-LD end.

    The visible official calendar, not a guessed duration, supplies the
    signed day. Every exact named structured event must agree on its start
    and omit its end. Never ignore a supplied end, cancellation or report.
    This is not a new-edition discovery or an end-time inference.
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from grossesondes_structured_roster import JsonLD, walk, ALLOWED_EVENT_TYPES
    from grossesondes_official_html_edition import festival_visible_content
    def stage(value):
        if diagnostic is not None:
            diagnostic["outcome"] = value
    stage("INELIGIBLE")
    try:
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return None
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        name = row["name"]
        if (start != end or not name.endswith(" " + str(start.year))
                or row.get("cancelled") is True
                or row.get("status") in ("Annulé", "Reporté")):
            return None
        parent = {"name": re.sub(r"\s+20[2-4]\d$", "", name)}
        parser = JsonLD()
        parser.feed(html)
        parser.close()
        starts = set()
        for document in parser.documents[:30]:
            for event in walk(document):
                types = event.get("@type")
                if not isinstance(types, list):
                    types = [types]
                if (not isinstance(event.get("name"), str)
                        or event["name"].strip() != name
                        or not {str(t).rsplit("/", 1)[-1].casefold() for t in types}
                               .intersection(ALLOWED_EVENT_TYPES)):
                    continue
                status = str(event.get("eventStatus", "")).rsplit("/", 1)[-1].casefold()
                if status not in ("", "eventscheduled"):
                    stage("STRUCTURED_STATUS_UNPROVEN")
                    return None
                if event.get("endDate") is not None:
                    stage("STRUCTURED_END_PRESENT")
                    return None
                raw = event.get("startDate")
                stage("STRUCTURED_START_UNPROVEN")
                if not isinstance(raw, str):
                    return None
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
                    if date.fromisoformat(raw) != start:
                        return None
                elif re.fullmatch(
                        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:\d{2})?", raw):
                    stamp = datetime.fromisoformat(raw)
                    if (stamp.date() != start or
                            (stamp.tzinfo is not None and
                             stamp.astimezone(ZoneInfo("Europe/Paris")).replace(tzinfo=None)
                             != stamp.replace(tzinfo=None))):
                        return None
                else:
                    return None
                starts.add(raw)
        if len(starts) != 1:
            stage("NO_UNIQUE_STRUCTURED_START")
            return None
        stage("VISIBLE_CALENDAR_UNPROVEN")
        content, _outside = festival_visible_content(html)
        if (OFFICIAL_CANCELLATION.search(content)
                or official_date(html, parent, start.year) != (start, end)):
            return None
        stage("SIGNED_DAY_CORROBORATED_WITHOUT_END")
        return start, end
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return None


def current_edition_postal_access(html, row, today, *, diagnostic=None):
    """Prove a current venue + postal town within the same official page.

    Two explicit forms: a named split warm-up announcement with a venue,
    or a one-day signed edition heading/date/venue-town banner. Both need
    a matching address under a visible access heading. Never use an
    organiser address, parking address, historical venue or map iframe.
    Returns a commune claim, not venue coordinates.
    """
    def stage(value):
        if diagnostic is not None:
            diagnostic["outcome"] = value

    stage("INVALID_INPUT")
    try:
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return None
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (not date.fromisoformat(today) <= start <= end or start.year != end.year
                or (end - start).days > 7 or row.get("cancelled") is True):
            return None
        name = row["name"]
        parent = {"name": re.sub(r"\s+20[2-4]\d$", "", name)}
        brand = fold(parent["name"])
        if len(brand.replace(" ", "")) < 8:
            return None
        stage("STRUCTURED_CALENDAR_CONFLICT")
        if matching_official_jsonld_present(html, parent, start.year):
            if (official_structured_date(html, parent, start.year) != (start, end)
                    and signed_evening_structured_date(html, row) != (start, end)
                    and signed_single_day_missing_structured_end(html, row) != (start, end)):
                return None
        # A current one-day banner may use a text-only div for its date
        # rather than a paragraph. Retain only an isolated calendar-shaped
        # leaf, not arbitrary div content or concatenated child sections.
        class AccessCalendarPage(_ArtistProfileContent):
            def __init__(self):
                super().__init__()
                self.date_divs = []

            def handle_starttag(self, tag, attrs):
                if self.date_divs:
                    self.date_divs[-1] = None
                # Only this access-specific reader recognizes the semantic
                # postal address tag. Keep the general profile reader's
                # exclusion of organizer addresses unchanged.
                if tag == "address":
                    Page.handle_starttag(self, "p", attrs)
                else:
                    super().handle_starttag(tag, attrs)
                if tag == "div":
                    self.date_divs.append([] if not self.hidden_tags else None)

            def handle_data(self, value):
                super().handle_data(value)
                if self.date_divs and self.date_divs[-1] is not None and not self.hidden_tags:
                    parts = self.date_divs[-1]
                    if sum(map(len, parts)) + len(value) <= 160 and len(parts) < 20:
                        parts.append(value)
                    else:
                        self.date_divs[-1] = None

            def handle_endtag(self, tag):
                if tag == "div" and self.date_divs:
                    parts = self.date_divs.pop()
                    if parts is not None and not self.hidden_tags:
                        value = " ".join("".join(parts).split())
                        if re.fullmatch(
                                r"(?:" + WEEKDAY_NAMES + r") \d{1,2} (?:" +
                                MONTH_NAMES + r") 20[2-4]\d", fold(value)):
                            self.blocks.append({"tag": "div", "text": value,
                                                "lead": "", "scope": "article" if self.article
                                                else "main" if self.main else "other"})
                if tag == "address":
                    count = len(self.blocks)
                    Page.handle_endtag(self, "p")
                    if len(self.blocks) > count:
                        self.blocks[-1]["tag"] = "address"
                else:
                    super().handle_endtag(tag)

        stage("PARSE_FAILED")
        parsed = AccessCalendarPage() if start == end else _ArtistProfileContent()
        parsed.feed(html)
        parsed.close()
        blocks = parsed.blocks
        stage("NO_MATCHING_EDITION_VENUE_BANNER")
        venues = set()
        expected_city, expected_dept = None, None
        split = explicitly_split_warmup_dates(html, parent, start.year)
        if split and split[0] == (start, end):
            for block in blocks:
                text = " ".join(official_date_fold(block["text"]).split())
                match = re.search(
                    r"(?<![a-z0-9])" + re.escape(brand) +
                    r"\s+(?:aura lieu|se tiendra|se deroulera)\s+du\s+\d{1,2}\s+au\s+"
                    r"\d{1,2}\s+(?:" + MONTH_NAMES + r")\s+" + str(start.year) +
                    r"\s+a\s+([a-z0-9][a-z0-9'’ -]{2,100}),\s+avec\s+",
                    text)
                if match:
                    venues.add(fold(match[1]))
        elif start == end:
            month = ("janvier", "fevrier", "mars", "avril", "mai", "juin",
                     "juillet", "aout", "septembre", "octobre", "novembre",
                     "decembre")[start.month - 1]
            weekdays = ("lundi", "mardi", "mercredi", "jeudi",
                        "vendredi", "samedi", "dimanche")
            expected_date = f"{weekdays[start.weekday()]} {start.day} {month} {start.year}"
            # An isolated explicit date (including a text-only div) must
            # never conflict with the signed calendar of this one-day event.
            # Do not silently skip a wrong weekday or a second date banner.
            date_pattern = re.compile(r"(?:" + WEEKDAY_NAMES + r") \d{1,2} (?:" +
                                      MONTH_NAMES + r") 20[2-4]\d")
            if any(date_pattern.fullmatch(fold(b["text"]))
                   and fold(b["text"]) != expected_date for b in blocks):
                stage("VISIBLE_DATE_CONFLICT")
                return None
            if diagnostic is not None:
                diagnostic["exact_title_blocks"] = sum(
                    b["tag"] == "h1" and fold(b["text"]) == fold(name) for b in blocks)
                diagnostic["exact_date_blocks"] = sum(
                    fold(b["text"]) == expected_date for b in blocks)
            for i, block in enumerate(blocks[:-2]):
                if block["tag"] != "h1" or fold(block["text"]) != fold(name):
                    continue
                dated, banner = blocks[i+1:i+3]
                if (fold(dated["text"]) != expected_date
                        or banner["tag"] not in ("p", "h2", "h3")):
                    continue
                parts = [p.strip() for p in banner["text"].split("·")]
                if len(parts) < 2:
                    continue
                locality = re.fullmatch(
                    r"([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’ -]{1,60})\s*\((\d{2})\)", parts[-1])
                venue = fold(parts[-2])
                if not locality or not 3 <= len(venue) <= 100:
                    continue
                if expected_city and (normal_city(locality[1]) != expected_city
                                      or locality[2] != expected_dept):
                    return None
                expected_city, expected_dept = normal_city(locality[1]), locality[2]
                venues.add(venue)
        if len(venues) != 1:
            return None
        venue = next(iter(venues))
        stage("NO_MATCHING_ACCESS_ADDRESS")
        claims = {}
        if diagnostic is not None:
            diagnostic["access_headings"] = sum(
                b["tag"] in ("h2", "h3") and fold(b["text"]) in
                ("venir", "comment venir", "acces", "adresse du festival") for b in blocks)
            diagnostic["semantic_address_blocks"] = sum(b["tag"] == "address" for b in blocks)
        for i, block in enumerate(blocks[:-1]):
            if (block["tag"] not in ("h2", "h3") or fold(block["text"]) not in
                    ("venir", "comment venir", "acces", "adresse du festival")):
                continue
            next_block = blocks[i+1]
            if next_block["tag"] not in ("p", "address"):
                continue
            raw = [next_block["text"]]
            if next_block["tag"] == "p" and i+2 < len(blocks) and blocks[i+2]["tag"] == "p":
                raw.append(next_block["text"] + " " + blocks[i+2]["text"])
            # Consecutive semantic addresses under one access heading
            # must not silently conceal a second, incompatible venue town.
            if next_block["tag"] == "address":
                j = i + 2
                while j < len(blocks) and blocks[j]["tag"] == "address":
                    raw.append(blocks[j]["text"])
                    j += 1
            for candidate in raw:
                m = re.fullmatch(
                    r"([A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9'’ -]{2,100})\s*,?\s+"
                    r"(\d{5})\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’ -]{1,60}?)"
                    r"(?:\s+[-–—]\s+France)?\.?", candidate, re.I)
                if not m or fold(m[1]) != venue:
                    continue
                city, postal = m[3].strip(), m[2]
                dept = postal[:2]
                if (dept in ("00", "20", "97", "98", "99")
                        or row.get("department") not in (None, "", dept)
                        or (expected_city and (normal_city(city) != expected_city
                                               or dept != expected_dept))):
                    stage("ADDRESS_ADMINISTRATIVE_CONFLICT")
                    return None
                claims[(normal_city(city), postal)] = city
        if len(claims) != 1:
            return None
        (_, postal), city = next(iter(claims.items()))
        stage("MATCHED_POSTAL_ACCESS")
        return city, postal
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None


def current_official_ticket_city(html, row):
    """Exact summer-edition locality printed on a CURRENT first-party ticket page.

    Generic evidence: title must identify the signed festival and season/year,
    and visible content must bind the SAME signed date interval to one city.
    Never derive a town from a generic footer, a former venue or winter dates.
    Only call for a same-host ticket/news link discovered in the signed home.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    try:
        begin = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        if (begin.year != end.year or begin.month != end.month
                or end < begin or (end - begin).days > 7):
            return None
        title_parser = _EditionTitle()
        title_parser.feed(html)
        title_parser.close()
        title = fold(" ".join(title_parser.parts))
        identity = fold(re.sub(r"\b20[2-4]\d\b", "", row["name"])).strip()
        if (not identity or key(identity) not in key(title)
                or "billetterie" not in title
                or f"ete {begin.year}" not in title):
            return None
        visible = VisibleText()
        visible.feed(html)
        visible.close()
        body = " ".join(visible.parts)
        months = ("janvier", "février", "mars", "avril", "mai", "juin",
                  "juillet", "août", "septembre", "octobre", "novembre", "décembre")
        month = months[begin.month - 1]
        pattern = (
            rf"\b(?:été|ete)\s+{begin.year}\s*[·:|–—-]?\s*"
            rf"{begin.day}\s*[-–—]\s*{end.day}\s+{month}\s+à\s+"
            r"([A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]*"
            r"(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-ÖØ-öø-ÿ'’\-]*){0,2})"
            r"\s*\(([^()]{2,35})\)"
        )
        cities = {match.group(1) for match in re.finditer(pattern, body, re.I)}
        return next(iter(cities)) if len({key(x) for x in cities}) == 1 else None
    except (KeyError, TypeError, ValueError, UnicodeError):
        return None


def verified_artist_alias_cleanup(lineup, official_names):
    """Collapse a billed soloist and its explicit performance description.

    The long name must also appear in the freshly read official roster. This
    cannot silently combine unrelated acts merely sharing a first word.
    """
    if not isinstance(lineup, list):
        return lineup
    confirmed = {key(x) for x in official_names if isinstance(x, str)}
    kept = list(lineup)
    for short in lineup:
        if not isinstance(short, str):
            continue
        prefix = fold(short) + " celebrating the songs of "
        if len(fold(short)) < 6:
            continue
        if any(isinstance(long, str) and long != short
               and fold(long).startswith(prefix) and key(long) in confirmed
               for long in lineup):
            if short in kept:
                kept.remove(short)
    return kept


def clean_obsolete_date_notes(notes):
    """Retire seulement les assertions de dates manquantes devenues fausses.

    Conserve les archives, indications de site, tarifs et faits historiques.
    L'appelant doit revérifier la période exacte sur la source officielle.
    """
    if not isinstance(notes, str):
        return notes
    sections = []
    removed_obsolete_claim = False
    for section in re.split(r"\s+\|\s+", notes):
        sentences = []
        for sentence in re.split(r"(?<=\.)\s+", section):
            clauses = []
            for clause in sentence.split(";"):
                normalized = fold(clause)
                wrong_end = ("date de fin" in normalized and any(
                    x in normalized for x in (
                        "pas etablie", "inconnue", "pas connue", "non connue",
                        "a confirmer", "inventee")))
                wrong_empty = ("startdate enddate vides" in normalized or
                               "statut dates a venir" in normalized)
                wrong_range = ("periode continue inventee" in normalized)
                if wrong_end or wrong_empty or wrong_range:
                    removed_obsolete_claim = True
                elif re.fullmatch(
                        r"dates exactes, artistes, lieu futur et coordonn[ée]es non [ée]tablis\.?",
                        clause.strip(), re.I):
                    # Only remove the now-proved date assertion. The other
                    # unknown fields remain explicitly unknown.
                    clauses.append(re.sub(r"^dates exactes,\s*", "",
                                          clause.strip(), flags=re.I)
                                   .replace("artistes,", "Artistes,", 1))
                    removed_obsolete_claim = True
                elif clause.strip():
                    clauses.append(clause.strip())
            if clauses:
                sentences.append("; ".join(clauses))
        if sentences:
            sections.append(" ".join(sentences))
    # Absolutely no editorial rewrite when nothing was obsolete.
    # In particular preserve punctuation, whitespace and semicolon spacing
    # in verified descriptions across successive scheduled rechecks.
    return " | ".join(sections) if removed_obsolete_claim else notes



def reconciled_archive_commune_metadata(row):
    """Repair exact stale archive prose using already signed current-city proof.

    No new facts or verification dates are inferred. Historical/delegated
    localities, arbitrary notes, precise venues and cancelled editions remain
    outside this narrow metadata-only lane.
    """
    from math import isfinite
    from official_admin_communes import search_url
    from grossesondes_admin_marker import valid_commune_marker_identity
    if (row.get("notes") != "Édition annoncée sur une page du site officiel ; dates visibles revérifiées. Lieu, séances, tarifs et coordonnées à confirmer."
            or row.get("verificationStatus") != "Édition vérifiée sur le site officiel de l'archive ; lieu et coordonnées 2027 non confirmés"
            or row.get("sourceConfidence") != "Site officiel (HTML visible vérifié indépendamment)"
            or row.get("showOnMap") is not True or row.get("geoPrecision") != "commune"
            or row.get("venue") is not None or row.get("futureVenueConfirmed") is True
            or row.get("cancelled") is True or row.get("status") not in ("Annoncé", "Confirmé")):
        return None
    geo = row.get("geoVerification")
    try:
        # The old status template includes a literal year; never rewrite
        # a different edition using that stale historical text.
        begin, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        observed = date.fromisoformat(geo["verifiedAt"])
        if (begin.year != 2027 or end.year != begin.year or end < begin
                or not isinstance(row.get("name"), str) or not row["name"].endswith(" 2027")
                or not isinstance(geo, dict)
                or geo.get("proofMode") not in ("current-edition-commune-direct-official.v1",
                                                "current-edition-commune-billetweb-calendar.v1")
                or geo.get("officialSite") != row.get("officialSite")
                or safe_public_url(row["officialSite"]) != row["officialSite"]
                or geo.get("markerMeaning") != "centre_indicatif_de_commune"
                or geo.get("firstObserved") != geo.get("verifiedAt")
                or observed > begin or observed > date.fromisoformat(row["lastVerified"])
                or historical_proof(geo)
                or row.get("geoCity") != row.get("city")
                or row.get("geoSource") != search_url(row["city"])
                or not isinstance(row.get("geoInsee"), str)
                or not re.fullmatch(r"[0-9AB]{5}", row["geoInsee"])
                or not all(type(row.get(k)) in (int, float) and isfinite(row[k])
                           for k in ("lat", "lon"))
                or not -90 <= row["lat"] <= 90 or not -180 <= row["lon"] <= 180
                or (row["lat"], row["lon"]) == (0, 0)
                or not valid_commune_marker_identity(row)):
            return None
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
        return None
    return {
        "notes": ("Édition annoncée sur une page du site officiel ; dates visibles revérifiées. "
                  "Repère indicatif au centre de la commune ; lieu précis, séances et tarifs à confirmer."),
        "verificationStatus": ("Édition vérifiée ; commune certifiée, repère indicatif au centre "
                               "administratif ; lieu précis non confirmé"),
    }



# Exact templates emitted by the archive admission and this reconciler.
# Keep price and roster assertions in their dedicated fields, so notes never
# again describe independently collected prices or names as unconfirmed.
_REVIEWED_VENUE_NOTES = (
    "Édition annoncée sur une page du site officiel ; dates visibles revérifiées. ")
_REVIEWED_VENUE_LEGACY = (
    _REVIEWED_VENUE_NOTES + "Lieu, séances, tarifs et coordonnées à confirmer.",
    "Édition vérifiée sur une annonce officielle de la salle ; lieu et coordonnées de la nouvelle édition à confirmer",
)
_REVIEWED_VENUE_COMMUNE = (
    _REVIEWED_VENUE_NOTES + "Repère indicatif au centre de la commune ; point précis du lieu à confirmer.",
    "Édition vérifiée ; commune certifiée, repère indicatif au centre administratif",
)
_REVIEWED_VENUE_BUILDING = (
    _REVIEWED_VENUE_NOTES + "Salle identifiée ; repère indicatif du bâtiment, non assimilé à son entrée.",
    "Édition vérifiée ; salle confirmée, centre indicatif du bâtiment",
)
_REVIEWED_VENUE_POINT = (
    _REVIEWED_VENUE_NOTES + "Salle identifiée ; point indicatif du lieu, non assimilé à son entrée.",
    "Édition vérifiée ; salle confirmée, point indicatif du lieu",
)


def reconciled_reviewed_venue_metadata(row):
    """Describe only already signed, independently checked venue evidence.

    Never assert ticket availability, a complete roster or a precise entrance.
    Exact old templates only; preserve bespoke editorial notes. Pure text
    normalization: no new timestamp, geography, source or artist authority.
    """
    from math import isfinite
    from official_admin_communes import search_url
    from grossesondes_admin_marker import valid_commune_marker_identity
    from grossesondes_shared_concert_venue_geo import load_venues, resolve_venue, PROOF_MODE
    if not isinstance(row, dict):
        return None
    route = reviewed_venue_route(row)
    old = row.get("notes"), row.get("verificationStatus")
    if (not route or old not in (_REVIEWED_VENUE_LEGACY, _REVIEWED_VENUE_COMMUNE)
            or row.get("sourceConfidence") != "Site officiel (HTML visible vérifié indépendamment)"
            or row.get("showOnMap") is not True
            or row.get("cancelled") is True
            or row.get("status") not in ("Annoncé", "Confirmé")):
        return None
    try:
        proof = row["geoVerification"]
        observed = date.fromisoformat(proof["verifiedAt"])
        site, city = row["officialSite"], row["city"]
        if (proof["firstObserved"] != proof["verifiedAt"]
                or proof["officialSite"] != site
                or observed > date.fromisoformat(row["startDate"])
                or observed > date.fromisoformat(row["lastVerified"])
                or not isinstance(city, str) or not city.strip()
                or row.get("geoCity") != city
                or not re.fullmatch(r"[0-9AB]{5}", row["geoInsee"])
                or not all(type(row.get(k)) in (int,float) and isfinite(row[k])
                           for k in ("lat","lon"))
                or not 41 <= row["lat"] <= 52 or not -6 <= row["lon"] <= 10
                or not isinstance(row.get("auditSources"),list)
                or site not in row["auditSources"]):
            return None
        if row.get("geoPrecision") == "commune":
            if (row.get("venue") is not None
                    or row.get("futureVenueConfirmed") is True
                    or proof.get("proofMode") != "current-edition-commune-direct-official.v1"
                    or proof.get("markerMeaning") != "centre_indicatif_de_commune"
                    or historical_proof(proof)
                    or row.get("geoSource") != search_url(city)
                    or not valid_commune_marker_identity(row)):
                return None
            expected = _REVIEWED_VENUE_COMMUNE
        elif row.get("geoPrecision") == "lieu":
            if (row.get("futureVenueConfirmed") is not True
                    or proof.get("proofMode") != PROOF_MODE
                    or row.get("venue") != route["venueLabel"]
                    or not route.get("locationUrl")
                    or proof.get("locationSource") != route["locationUrl"]
                    or route["locationUrl"] not in row["auditSources"]):
                return None
            pin = resolve_venue(row["venue"], city, proof.get("streetAddress"),
                                proof.get("postalCode"), load_venues())
            if (not pin or not all(row.get(k) == pin[k] for k in (
                        "venue","lat","lon","geoSource","geoPrecision","futureVenueConfirmed"))
                    or proof.get("venueId") != pin["venueId"]
                    or proof.get("markerMeaning") != pin["markerMeaning"]):
                return None
            expected = (_REVIEWED_VENUE_BUILDING if pin["markerMeaning"] ==
                        "centre_indicatif_du_batiment" else _REVIEWED_VENUE_POINT)
        else:
            return None
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeError):
        return None
    return dict(zip(("notes","verificationStatus"),expected)) if old != expected else None


def reconciled_split_edition_notes(row):
    """Deterministic reconciliation of the exact legacy future-edition note.

    Only previously signed dates, announced names and a certified commune
    are described. The caller must freshly prove the separate warm-up;
    this helper alone cannot authorize a factual update.
    """
    notes = row.get("notes")
    if not isinstance(notes, str) or not re.fullmatch(
            r"Retour de l'édition future explicitement annoncé sur le site officiel\s*;\s*"
            r"Artistes, lieu futur et coordonnées non établis\. "
            r"Ne pas déduire les informations de l'édition précédente\.", notes):
        return notes
    try:
        from datetime import timedelta
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        if ((end - start).days != 1 or row.get("days") != "2"
                or row.get("dateRangeIsContinuous") is not True
                or row.get("cancelled") is True
                or row.get("status") not in ("Annoncé", "Confirmé")
                or row.get("verificationStatus") != "Dates confirmées sur le site officiel"):
            return notes
        lineup = row.get("lineup")
        geo = row.get("geoVerification")
        if (not isinstance(lineup, list) or not lineup
                or not all(isinstance(n, str) and n.strip() for n in lineup)
                or row.get("bands") != len(lineup)
                or row.get("venue") is not None
                or row.get("showOnMap") is not True
                or row.get("geoPrecision") != "commune"
                or not isinstance(row.get("city"), str) or not row["city"].strip()
                or row.get("geoCity") != row["city"]
                or not isinstance(geo, dict)
                or geo.get("proofMode") != "current-edition-commune-direct-official.v1"
                or geo.get("markerMeaning") != "centre_indicatif_de_commune"
                or geo.get("officialSite") != row.get("officialSite")):
            return notes
        warmup = start - timedelta(days=1)
        return ("Retour de l'édition future explicitement annoncé sur le site officiel ; "
                "artistes annoncés sur le site officiel, programmation susceptible d'être complétée ; "
                "commune confirmée, lieu précis et coordonnées exactes à confirmer. "
                "Repère indicatif au centre de la commune. "
                "Ne pas déduire les informations de l'édition précédente. "
                "Warm-up distinct le " + warmup.strftime("%d/%m/%Y") +
                " (hors dates principales du festival).")
    except (ValueError, KeyError, TypeError, OverflowError):
        return notes


TICKET_EARLY_BIRD_CURRENT = (
    "Actualisation officielle : les trois paliers Early Bird "
    "du pass 4 jours sont épuisés."
)


def expected_ticket_notes_after_official_sale(notes, four_day_price):
    """Deterministic, narrowly scoped note delta for the signed-head guard.

    This function is NOT evidence that a ticket is sold out. Only the
    separate first-party Publisher HTML recheck supplies that evidence.
    """
    if (not isinstance(notes, str) or "early bird" not in fold(notes)
            or not isinstance(four_day_price, str)
            or re.fullmatch(r"\d{2,4}(?:,\d{2})? €", four_day_price) is None):
        return notes
    amount = re.escape(four_day_price[:-2].strip())
    updated, count = re.subn(
        rf"(palier\s+(?:r[eé]gulier|normal)\s+affich[eé]\s+[aà]\s+"
        rf"{amount}\s*€)\s*\(non encore disponible à cette vérification\)",
        r"\1", notes, flags=re.I)
    if count != 1:
        return notes
    # A stale note may describe the final Early Bird as "offered for sale"
    # at a dated historical checkpoint. Preserve the historical amount/date,
    # but do not continue presenting that exhausted tier as for sale today.
    updated = re.sub(
        r"(Early\s+Bird\s+[1-3]\s+[aà]\s+\d{2,4}\s*€)"
        r"\s+propos[eé]\s+[aà]\s+la\s+vente\s+au\s+"
        r"(\d{1,2}\s+[a-zA-ZÀ-ÿ]+\s+20\d{2})",
        r"\1 (désormais épuisé ; annonce initiale du \2)",
        updated, flags=re.I)
    if TICKET_EARLY_BIRD_CURRENT not in updated:
        updated = updated.rstrip() + " | " + TICKET_EARLY_BIRD_CURRENT
    return updated


def _current_official_early_bird_sold_out(visible_words):
    """Require both related current statements in ONE visible document.

    A headline mentioning one expired tier is insufficient. The sentence
    declaring ALL three tiers exhausted must be adjacent to that headline.
    No claims from other pages or old catalogue text can be stitched together.
    """
    if not isinstance(visible_words, str) or not visible_words:
        return False
    headline = re.search(
        r"\bpass\s*4\s*(?:j|jours)\s+early\s+birds?\s+sont\s+sold\s+out\b",
        visible_words)
    exhausted = re.search(
        r"\btrois\s+paliers\s+d\s+early\s+birds?\s+sont\s+epuises\b",
        visible_words)
    return bool(headline and exhausted and
                0 <= exhausted.start() - headline.end() <= 450)


def _ticket_visible_words_from_html(official_html):
    """Read visible same-host HTML, not only h1/h2/h3/p/li blocks.

    Official Astro news teasers may use div/h4 spans. The existing bounded
    VisibleText parser rejects script, template and hidden DOM content.
    """
    if not isinstance(official_html, str) or not 0 < len(official_html) <= 650_000:
        return ""
    p = VisibleText()
    try:
        p.feed(official_html)
        p.close()
        return fold(" ".join(p.parts))
    except (TypeError, ValueError, UnicodeError):
        return ""


def reconcile_obsolete_ticket_notes(notes, prices, current_official_blocks,
                                    current_official_html=None):
    """Reconcile old ticket statuses using newly fetched first-party proof.

    The old block extraction is kept for compatibility. The additional
    visible-HTML channel covers actual dynamic first-party markup that doesn't
    use the tags recognized by the roster/ticket extractor.
    """
    if (not isinstance(notes, str) or not isinstance(prices, dict)
            or 4 not in prices or not isinstance(current_official_blocks, list)):
        return notes
    blocks_text = fold(" ".join(
        block.get("text", "") for block in current_official_blocks
        if isinstance(block, dict) and isinstance(block.get("text"), str)))
    current_text = _ticket_visible_words_from_html(current_official_html)
    if not (_current_official_early_bird_sold_out(blocks_text)
            or _current_official_early_bird_sold_out(current_text)):
        return notes
    return expected_ticket_notes_after_official_sale(notes, prices[4])


class Page(HTMLParser):
    """Visible heading, paragraph, bullet, bold bullet and anchor evidence."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.links, self.open, self.anchors = [], [], [], []
        self.hidden_tags = []
        self.main = self.article = 0
        self.strong = None

    def handle_starttag(self, tag, attrs):
        # Void elements never have a closing tag. A hidden decorative image
        # must not hide the rest of the page. Track nested hidden subtrees
        # so that closing a same-named child does not expose hidden content.
        if self.hidden_tags or (
                tag in ("script", "style", "noscript", "svg", "template") or
                any(k == "hidden" or (k == "aria-hidden" and v == "true")
                    for k, v in attrs) or
                any(k == "style" and re.search(
                    r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", v or "", re.I)
                    for k, v in attrs)):
            if tag not in VOID:
                self.hidden_tags.append(tag)
            return
        # Visible edition logos often provide the accessible H1 title as
        # an image alt rather than a text node (e.g. the Motocultor 2027
        # Astro homepage). Respect hidden/aria-hidden checks above and use
        # only the first-party <img> alt inside a visible heading. Never
        # read img src, OCR artwork, or third-party image URLs.
        if tag == "img" and self.open and self.open[-1]["tag"] in (
                "h1", "h2", "h3"):
            alt = dict(attrs).get("alt")
            if isinstance(alt, str) and 8 <= len(alt) <= 180:
                self.open[-1]["buf"].append(alt)
        if tag == "main":
            self.main += 1
        if tag == "article":
            self.article += 1
        if tag in ("h1", "h2", "h3", "p", "li"):
            self.open.append({"tag": tag, "buf": [], "lead": "",
                              "scope": "article" if self.article else
                              "main" if self.main else "other"})
        if tag == "strong" and self.open and self.open[-1]["tag"] == "li":
            self.strong = []
        if tag == "a":
            self.anchors.append([dict(attrs).get("href"), []])

    def handle_data(self, value):
        if self.hidden_tags:
            return
        for b in self.open:
            b["buf"].append(value)
        for a in self.anchors:
            a[1].append(value)
        if self.strong is not None:
            self.strong.append(value)

    def handle_endtag(self, tag):
        if self.hidden_tags:
            for i in range(len(self.hidden_tags) - 1, -1, -1):
                if self.hidden_tags[i] == tag:
                    del self.hidden_tags[i:]
                    break
            return
        if tag == "strong" and self.strong is not None:
            if self.open and self.open[-1]["tag"] == "li":
                self.open[-1]["lead"] = " ".join(" ".join(self.strong).split())
            self.strong = None
        if tag in ("h1", "h2", "h3", "p", "li"):
            for i in range(len(self.open) - 1, -1, -1):
                if self.open[i]["tag"] == tag:
                    b = self.open.pop(i)
                    b["text"] = " ".join(" ".join(b.pop("buf")).split())
                    if b["text"]:
                        self.blocks.append(b)
                    break
        if tag == "a" and self.anchors:
            href, values = self.anchors.pop()
            self.links.append((href, " ".join(" ".join(values).split())))
        if tag == "article":
            self.article = max(0, self.article - 1)
        if tag == "main":
            self.main = max(0, self.main - 1)

    def relevant(self):
        for scope in ("article", "main", "other"):
            found = [b for b in self.blocks if b["scope"] == scope]
            if found:
                return found
        return []


def page(html, *, rendered=False):
    # Ordinary HTTPS remains capped at 650 KB. The separate isolated
    # browser artifact already admits at most 1.4 MB per entry.
    limit = 1_400_000 if rendered else 650_000
    if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= limit:
        raise ValueError("Untrusted official HTML")
    out = Page()
    out.feed(html)
    out.close()
    return out


def current_official_poster_candidates(html, site, row):
    """Discover visible same-host edition images, not evidence or publication.
    
    Never download image bytes or infer any field from the filename. The
    caller independently verifies the page belongs to the signed edition.
    """
    if (not isinstance(html, str) or not 0 < len(html) <= 650_000
            or safe_public_url(site) != site):
        return []
    try:
        year = date.fromisoformat(row["startDate"]).year
        brand = re.sub(r"\b20[2-4]\d\b", "", fold(row["name"]))
        tokens = [t for t in brand.split() if t not in ("festival", "fest")]
        if not tokens or len("".join(tokens)) < 3:
            return []
        host = urlsplit(site).hostname
        class Images(VisibleText):
            def __init__(self):
                super().__init__()
                self.urls = set()
            def handle_starttag(self, tag, attrs):
                attr = dict(attrs)
                if tag in ("nav", "footer", "aside"):
                    attrs = list(attrs) + [("hidden", None)]
                if (tag == "img" and not self.hidden()
                        and "hidden" not in attr and attr.get("aria-hidden") != "true"
                        and not re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                          attr.get("style") or "", re.I)
                        and len(self.urls) < 20):
                    for raw in (attr.get("src"), attr.get("data-src"),
                                attr.get("data-original"), attr.get("data-lazy-src")):
                        if (isinstance(raw, str) and 0 < len(raw) <= 500
                                and not any(c in raw for c in ("%", "\\", "#", "?"))
                                and ".." not in urlsplit(raw).path.split("/")):
                            url = urljoin(site, raw)
                            parts = urlsplit(url)
                            words = fold(parts.path.rsplit("/", 1)[-1])
                            label = fold(" ".join((attr.get(k) or "")[:500]
                                                  for k in ("alt", "title")))
                            years = set(re.findall(r"\b20[2-4]\d\b", words + " " + label))
                            role = r"\b(?:affiche|poster|lineup|line up|programmation)\b"
                            filename_match = (years == {str(year)}
                                and (all(t in words.split() for t in tokens)
                                     or re.search(role, words)))
                            # A neutral filename can identify a poster by its own
                            # editorial metadata on the independently verified page.
                            # No year in either source requires both brand and role.
                            label_match = (years in (set(), {str(year)})
                                and re.search(role, label)
                                and (years == {str(year)}
                                     or all(t in label.split() for t in tokens)))
                            if (not re.search(r"\b(?:logo|sponsor|partenaire|favicon|icon|thumbnail|thumb)\b", words + " " + label)
                                    and parts.hostname == host and safe_public_url(url) == url
                                    and not parts.query and not parts.fragment
                                    and re.search(r"\.(?:jpe?g|png|webp)$", parts.path, re.I)
                                    and (filename_match or label_match)):
                                self.urls.add(url)
                super().handle_starttag(tag, attrs)
        parser = Images()
        parser.feed(html)
        parser.close()
        return sorted(parser.urls)[:3]
    except (ValueError, TypeError, KeyError, UnicodeError):
        return []


def linked_pages(site, parsed, *, prefer_programme=False, prefer_access=False):
    if safe_public_url(site) != site:
        return []
    host = urlsplit(site).hostname
    ranked = {}
    for href, label in parsed.links[:300]:
        if not isinstance(href, str) or not 0 < len(href) <= 500:
            continue
        if any(c in href for c in ("%", "\\", "#")):
            continue
        raw = urlsplit(href)
        if ".." in raw.path.split("/"):
            continue
        url = urljoin(site, href)
        bits = urlsplit(url)
        # A relative href on a language-prefixed homepage sometimes repeats
        # that locale (e.g. /fr/ + fr/news => /fr/fr/news, a 404). Derive
        # the unique nonduplicated path ONLY from its actual first-party
        # anchor, without allowing a different host or a candidate URL.
        locale = urlsplit(site).path.strip("/")
        if (re.fullmatch(r"[a-z]{2}", locale or "") and
                bits.path.startswith("/" + locale + "/" + locale + "/")):
            url = "https://" + host + bits.path[len(locale)+1:]
            bits = urlsplit(url)
        if (bits.scheme != "https" or bits.hostname != host or bits.query or
                bits.fragment or bits.username or bits.password or
                bits.port is not None or url == site or
                safe_public_url(url) != url):
            continue
        if re.search(r"/(?:20[01]\d|202[0-6])(?:/|$)", bits.path):
            continue
        label = fold(label + " " + bits.path.replace("-", " "))
        programme_route = bool(re.search(
            r"/(?:lineup|line-up|programmation|programme|program|artists|artistes)/?$",
            bits.path, re.I))
        access_route = (prefer_programme or prefer_access) and bool(re.search(
            r"\b(?:acces|venir (?:au|a la|aux) [a-z0-9]+|plan du site|infos pratiques|informations pratiques|getting here|how to get there|access|directions)\b",
            label))
        if not ROLE.search(label) and not programme_route and not access_route:
            continue
        # Preserve the legacy poster/announcement priority for OCR scans.
        # Only the Publisher and its isolated browser prefer programme routes.
        rank = (-2 if re.search(r"annulation|annule|report|reporte|cancelled|postponed", label)
                else -1 if prefer_programme and programme_route
                else -0.5 if access_route
                else 0 if re.search(r"nouveaux? noms|groupes? annonces?|annonce|affiche", label)
                else 1 if re.search(r"programme|programmation|line up|lineup|groupes", label)
                else 2 if re.search(r"billetterie|pass|tarif", label)
                else 3)
        ranked[url] = min(rank, ranked.get(url, rank))
    return sorted(ranked, key=lambda u: (ranked[u], u))[:MAX_LINKS]


def signed_audit_navigation(site, rows, tick):
    """One already published same-origin audit URL, for discovery only."""
    if safe_public_url(site) != site or type(tick) is not int or tick < 0:
        return None
    candidates = set()
    for row in rows:
        if (row.get("officialSite") != site or row.get("bands") not in (None, 0)
                or row.get("lineup") or not row.get("startDate") or not row.get("endDate")):
            continue
        audit = row.get("auditSources")
        if not isinstance(audit, list) or len(audit) > 20:
            continue
        for url in audit:
            if not isinstance(url, str) or safe_public_url(url) != url or url == site:
                continue
            parts = urlsplit(url)
            if (parts.hostname != urlsplit(site).hostname or len(parts.path) > 500
                    or "%" in parts.path or ".." in parts.path.split("/")
                    or re.search(r"/(?:20[01]\d|202[0-6])(?:/|$)", parts.path)
                    or classify(url) in ("SOCIAL", "TICKETING", "MEDIA", "THIRD_PARTY")):
                continue
            candidates.add(url)
    ordered = sorted(candidates)
    return ordered[tick % len(ordered)] if ordered else None


def signed_historical_programme_audit(site, rows, today, tick):
    """Select the same historical navigation target as the robots-first lane."""
    if type(tick) is not int or tick % 4 != 3:
        return None
    eligible = []
    for row in rows:
        try:
            if date.fromisoformat(row["startDate"]) >= date.fromisoformat(today):
                eligible.append(row)
        except (KeyError, TypeError, ValueError):
            continue
    return signed_audit_navigation(site, eligible, tick // 4)


def historical_programme_links(audit_url, html):
    """Only bounded, visible same-origin programme links from the audit page."""
    from official_programme_sitemap import PROGRAMME
    return [url for url in linked_pages(audit_url, page(html), prefer_programme=True)
            if PROGRAMME.search(urlsplit(url).path)][:2]


def ticket_roster_review_context(html, row, today):
    """Exact visible edition identity and explicitly announced roster size."""
    from grossesondes_official_html_edition import (
        festival_visible_content, explicit_ranges, dominant_visible_range)
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if not date.fromisoformat(today) <= start <= end or (end-start).days > 7:
            return None
        brand = key(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
        city = fold(row.get("city") or "")
        if len(brand) < 8 or not city:
            return None
        class MainContent(Page):
            def handle_starttag(self, tag, attrs):
                if tag in ("nav", "aside", "footer"):
                    attrs = list(attrs) + [("hidden", None)]
                super().handle_starttag(tag, attrs)
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return None
        parsed = MainContent()
        parsed.feed(html)
        parsed.close()
        headings = {key(re.sub(r"\b20[2-4]\d\b", "", b["text"]))
                    for b in parsed.blocks if b["tag"] == "h1"}
        if headings != {brand}:
            return None
        visible, _ = festival_visible_content(html)
        ranges = [(first, last) for _, _, first, last in explicit_ranges(visible, start.year)]
        if (dominant_visible_range(ranges) != (start, end)
                or not re.search(r"\b" + re.escape(city) + r"\b", fold(visible))
                or SENSITIVE.search(fold(visible))):
            return None
        counts = {int(n) for n in re.findall(
            r"\b(\d{1,3})\s+(?:groupes|artistes|bands|artists)\b", fold(visible))}
        if len(counts) != 1 or not 2 <= next(iter(counts)) <= 350:
            return None
        return parsed, brand, next(iter(counts))
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return None


def ticket_roster_review_target(html, row, today):
    """A unique visible ticket link, matching the exact edition's brand."""
    from official_ticket_links import provider_for_host
    context = ticket_roster_review_context(html, row, today)
    if context is None:
        return None
    parsed, brand, count = context
    site = row.get("officialSite")
    if not isinstance(site, str) or safe_public_url(site) != site:
        return None
    if provider_for_host(urlsplit(site).hostname):
        return None
    candidates = set()
    for href, label in parsed.links[:300]:
        if not re.fullmatch(r"(?:billetterie|tickets|billets|ticket office|reserver|reservation)", fold(label)):
            continue
        if not isinstance(href, str) or not 0 < len(href) <= 500:
            continue
        try:
            url = urljoin(site, href)
            path = urlsplit(url)
            if (safe_public_url(url) != url or not provider_for_host(path.hostname)
                    or "%" in path.path or ".." in path.path.split("/")):
                continue
            slug = path.path.rstrip("/").rsplit("/", 1)[-1]
            if key(slug) not in (brand, brand + row["startDate"][:4]):
                continue
            candidates.add(url)
        except (ValueError, TypeError):
            continue
    return (next(iter(candidates)), count) if len(candidates) == 1 else None


def review_ticket_roster(html, url, row, today, expected):
    """Review-only visible artist-profile cards; no field is authorized."""
    context = ticket_roster_review_context(html, row, today)
    if context is None:
        return "VENDOR_EDITION_UNPROVEN", 0
    parsed, _, count = context
    if count != expected:
        return "VENDOR_COUNT_CONFLICT", 0
    if not any(fold(b["text"]) in ("lineup", "line up", "programme", "programmation")
               for b in parsed.blocks if b["tag"] in ("h2", "h3")):
        return "VENDOR_ROSTER_SECTION_UNPROVEN", 0
    names = {}
    for href, label in parsed.links[:300]:
        if not isinstance(href, str) or not 0 < len(href) <= 500:
            continue
        try:
            address = urljoin(url, href)
            path = urlsplit(address)
            if safe_public_url(address) != address or path.hostname != urlsplit(url).hostname:
                continue
            match = re.search(r"/(?:artists?|artistes?|bands?|groupes?)/([A-Za-z0-9-]+)/?$", path.path)
            if not match:
                continue
            name = " ".join(label.split())
            identity = key(name)
            if (not 2 <= len(identity) <= 90 or len(name) > 110
                    or identity != key(match[1]) or identity in ("tba", "avenir", "tobeannounced")):
                continue
            names[identity] = name
        except (ValueError, TypeError):
            continue
    return ("EXACT_CARD_COUNT_REVIEW_ONLY" if len(names) == expected
            else "VENDOR_CARD_COUNT_MISMATCH", len(names))


def signed_direct_ticket_targets(published, today):
    """Already signed organizer ticket pages only, never arbitrary vendor links."""
    from official_ticket_links import provider_for_host
    targets = []
    for row in published["festivals"]:
        try:
            site = row["officialSite"]
            start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
            brand = key(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
            if (row.get("bands") not in (None, 0) or row.get("lineup")
                    or not isinstance(row.get("organizer"), str) or not row["organizer"].strip()
                    or not row.get("city") or not 0 <= (start-date.fromisoformat(today)).days <= 30
                    or not 0 <= (end-start).days <= 7 or len(brand) < 8
                    or not isinstance(site, str) or safe_public_url(site) != site
                    or site != row.get("source") or not isinstance(row.get("auditSources"), list)
                    or site not in row["auditSources"]):
                continue
            parts = urlsplit(site)
            if (not provider_for_host(parts.hostname) or "%" in parts.path
                    or ".." in parts.path.split("/")
                    or key(parts.path.rstrip("/").rsplit("/", 1)[-1])
                       not in (brand, brand + str(start.year))):
                continue
            targets.append((site, row))
        except (KeyError, ValueError, TypeError):
            continue
    return sorted(targets, key=lambda pair: (pair[1]["startDate"], pair[0], pair[1]["slug"]))


def review_signed_direct_ticket(html, row, today):
    """Diagnostic only: exact signed event and count of genre-labelled headings."""
    from grossesondes_official_html_edition import festival_visible_content, explicit_ranges
    from datetime import timedelta
    try:
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return "DIRECT_TICKET_UNPROVEN", 0, 0
        class TicketContent(Page):
            def handle_starttag(self, tag, attrs):
                if tag in ("nav", "aside", "footer"):
                    attrs = list(attrs) + [("hidden", None)]
                super().handle_starttag("h3" if tag in ("h4", "h5", "h6") else tag, attrs)
            def handle_endtag(self, tag):
                super().handle_endtag("h3" if tag in ("h4", "h5", "h6") else tag)
        doc = TicketContent()
        doc.feed(html)
        doc.close()
        brand = key(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
        if {key(re.sub(r"\b20[2-4]\d\b", "", b["text"])) for b in doc.blocks
                if b["tag"] == "h1"} != {brand}:
            return "DIRECT_TICKET_UNPROVEN", 0, 0
        visible, _ = festival_visible_content(html)
        words = fold(visible)
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        ranges = {(first, last) for _, _, first, last in explicit_ranges(visible, start.year)}
        days = {start + timedelta(days=i) for i in range((end-start).days+1)}
        cities = [fold(city) for city in row["city"].split("/") if city.strip()]
        if (not date.fromisoformat(today) <= start <= end or not 0 <= (end-start).days <= 7
                or ((start, end) not in ranges and not all((d, d) in ranges for d in days))
                or not cities or not all(re.search(r"\b" + re.escape(city) + r"\b", words) for city in cities)
                or not re.search(r"\b" + re.escape(fold(row["organizer"])) + r"\b", words)
                or SENSITIVE.search(words)):
            return "DIRECT_TICKET_UNPROVEN", 0, 0
        counts = {int(n) for n in re.findall(r"\b(\d{1,3})\s+(?:groupes|artistes|bands|artists)\b", words)}
        if len(counts) != 1 or not 2 <= next(iter(counts)) <= 80:
            return "DIRECT_TICKET_COUNT_UNPROVEN", 0, 0
        expected = next(iter(counts))
        # Explicit roster heading and genre-labelled subheadings only.
        active, names = False, set()
        for block in doc.blocks:
            if block["tag"] not in ("h2", "h3"):
                continue
            if fold(block["text"]) in ("lineup", "line up", "programmation", "programme"):
                active = True
                continue
            if not active:
                continue
            match = re.fullmatch(r"(.{2,110}?)\s*\(([^()]{3,100})\)", block["text"])
            if match and re.search(r"\b(?:metal|rock|punk|hardcore|doom|sludge|grindcore|noise|core|omnicore|popcore)\b", fold(match[2])):
                name = good_artist(match[1])
                if name:
                    names.add(key(name))
            elif block["tag"] == "h2":
                active = False
        return ("DIRECT_TICKET_EXACT_COUNT_REVIEW_ONLY" if len(names) == expected
                else "DIRECT_TICKET_CARD_COUNT_MISMATCH", expected, len(names))
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return "DIRECT_TICKET_UNPROVEN", 0, 0


def good_artist(value):
    name = " ".join(str(value).strip().strip(" :;").split())
    # Preserve official acronyms ending in dot-separated initials
    # (e.g. "Cavalera Chaos A.D.") while trimming sentence punctuation.
    if not re.search(r"(?:\b[A-Za-z]\.){2,}$", name):
        name = name.rstrip(".")
    if (not 2 <= len(key(name)) <= 90 or len(name) > 110 or
            not re.search(r"[A-Za-zÀ-ÿ]", name) or
            re.search(r"[\r\n<>@/\\]", name) or
            re.search(r"\b(?:billetterie|pass|festival|programmation|"
                      r"concert|vente|tarif|groupes|nouveaux)\b", fold(name))):
        return None
    return name


def counted_inline_artists(value):
    """A visible announcement with an explicit count and an inline roster.

    Do not turn ordinary promotional prose into artist names. Require the
    entire paragraph to be a roster announcement, an exact declared count,
    distinct valid names and a bounded list. The caller must still bind the
    source to the signed edition.
    """
    if not isinstance(value, str) or not 8 <= len(value) <= 2500:
        return []
    counts = {"deux": 2, "trois": 3, "quatre": 4, "quatres": 4,
              "cinq": 5, "six": 6, "sept": 7, "huit": 8,
              "neuf": 9, "dix": 10, "onze": 11, "douze": 12}
    match = re.fullmatch(
        r"(?:vous\s+(?:d[ée]couvrirez|retrouverez)\s+|au programme\s*:\s*)"
        r"(\d{1,2}|" + "|".join(counts) + r")\s+"
        r"(?:nouveaux\s+)?(?:groupes|artistes)\s*:\s*(.+)",
        value, re.I)
    if not match:
        return []
    token = match.group(1).lower()
    count = int(token) if token.isdigit() else counts[token]
    if not 2 <= count <= 60:
        return []
    parts = re.split(r"\s*,\s*|\s+et\s+(?=[^,]{2,110}$)", match.group(2),
                     flags=re.I)
    if len(parts) != count or any(
            re.search(r"[;:!?]|\.(?:\s+|$)(?=\S)", part)
            for part in parts):
        return []
    # HTML may split the final punctuation from a bold roster into a
    # separate text node ("Artist ."). Preserve the actual artist spelling.
    names = [good_artist(re.sub(r"\s+\.$", ".", part.strip()))
             for part in parts]
    if not all(names) or len({key(name) for name in names}) != count:
        return []
    return names


def existing_signed_partial_ticket_url(row):
    """Previously published primary ticket evidence, never a new vendor URL.

    The exact event slug, organizer, already signed partial roster and
    prior audit attribution nominate a recheck, not permission to publish.
    """
    from official_ticket_links import provider_for_host
    try:
        site, source = row["officialSite"], row["source"]
        brand = key(re.split(r"\b20[2-4]\d\b", row["name"], maxsplit=1)[0])
        if (len(brand) < 8 or not partial_lineup_pending(row)
                or row.get("cancelled") is True
                or row.get("status") in (CANCELLED, POSTPONED)
                or not isinstance(row.get("auditSources"), list)
                or site not in row["auditSources"] or source not in row["auditSources"]
                or source == site or safe_public_url(source) != source
                or not provider_for_host(urlsplit(source).hostname)
                or not isinstance(row.get("organizer"), str) or not row["organizer"].strip()):
            return None
        path = urlsplit(source).path.rstrip("/").rsplit("/", 1)[-1]
        if "%" in path or key(path) not in {brand, brand + row["startDate"][:4]}:
            return None
        return source
    except (KeyError, ValueError, TypeError):
        return None


def linked_signed_ticket_roster_url(root, row):
    """Reuse an already signed organizer ticket source linked by its site."""
    from official_ticket_links import provider_for_host
    try:
        site, source = row["officialSite"], row["source"]
        brand = key(re.split(r"\b20[2-4]\d\b", row["name"], maxsplit=1)[0])
        if (len(brand) < 8 or not isinstance(row.get("auditSources"), list)
                or source not in row["auditSources"] or source == site
                or safe_public_url(source) != source
                or not provider_for_host(urlsplit(source).hostname)
                or not isinstance(row.get("organizer"), str) or not row["organizer"].strip()
                or not isinstance(row.get("lineup"), list) or not row["lineup"]
                or type(row.get("bands")) is not int or row["bands"] != len(row["lineup"])):
            return None
        candidates = set()
        for href, label in root.links[:300]:
            if (not isinstance(href, str)
                    or not re.fullmatch(r"(?:tickets?|billetterie|billets|reserver|reservation)",
                                        fold(label))):
                continue
            url = urljoin(site, href)
            if safe_public_url(url) == url and provider_for_host(urlsplit(url).hostname):
                candidates.add(url)
        path = urlsplit(source).path.rstrip("/").rsplit("/", 1)[-1]
        if (candidates != {source} or "%" in path
                or key(path) not in {brand, brand + row["startDate"][:4]}):
            return None
        return source
    except (KeyError, ValueError, TypeError):
        return None


def counted_signed_ticket_roster(html, row, today):
    """Full flat roster in the signed ticket description, not a daily schedule.

    Require the current edition's named heading, exact date sentence and city,
    organizer, declared total, and one complete delimiter-separated roster
    containing every previously signed artist. No new artist registry,
    inferred daily billing or arbitrary text after the list.
    """
    from grossesondes_reviewed_venue_city import blocks
    from grossesondes_official_html_edition import explicit_ranges
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        brand = key(re.split(r"\b20[2-4]\d\b", row["name"], maxsplit=1)[0])
        city, organizer = fold(row["city"]), fold(row["organizer"])
        if (not date.fromisoformat(today) <= start <= end or (end-start).days > 7
                or len(brand) < 8 or not city or not organizer):
            return []
        parsed = page(html)
        headings = {key(re.sub(r"\b20[2-4]\d\b", "", b["text"]))
                    for b in parsed.blocks if b["tag"] == "h1"}
        if headings != {brand}:
            return []
        lines = blocks(html)
        words = fold(" ".join(lines))
        if (not lines or SENSITIVE.search(words)
                or not re.search(r"\b" + re.escape(organizer) + r"\b", words)):
            return []
        # The description must identify the event, city and exact advertised
        # days together. An overnight ticketing end time is not a third day.
        date_claims = []
        for line in lines:
            if brand not in key(line) or not re.search(
                    r"\b" + re.escape(city) + r"\b", fold(line)):
                continue
            date_claims.extend((a, b) for _, _, a, b in explicit_ranges(line, start.year))
        if set(date_claims) != {(start, end)}:
            return []
        counts = {int(n) for n in re.findall(
            r"\b(\d{1,3})\s+(?:groupes|artistes|bands|artists)\b", words)}
        if len(counts) != 1:
            return []
        expected = next(iter(counts))
        old = row["lineup"]
        if (not isinstance(old, list) or not old or len(old) != row["bands"]
                or not len(old) < expected <= 350):
            return []
        old_keys = {key(n) for n in old}
        if len(old_keys) != len(old):
            return []
        candidates = []
        # A visible paragraph can contain a BR-separated list. Inspect the
        # bounded existing paragraph blocks as well as a BR-aware view.
        class RosterLines(VisibleParagraphs):
            def handle_starttag(self, tag, attrs):
                if tag in ("nav", "footer", "aside") or dict(attrs).get("role") == "contentinfo":
                    attrs = list(attrs) + [("hidden", "")]
                if tag == "br" and not self.hidden():
                    self.parts.append(self.SEP)
                super().handle_starttag(tag, attrs)
        reader = RosterLines()
        reader.feed(html)
        reader.close()
        lines += [" ".join(x.split()) for x in " ".join(reader.parts).split(reader.SEP)
                  if x.strip()]
        for line in lines:
            if not 8 <= len(line) <= 40000:
                continue
            line = re.sub(r"^(?:line[ -]*up|programmation|affiche)\s*:\s*", "", line, flags=re.I)
            for delimiter in (r"\s+/\s+", r"\s+[-–—]\s+"):
                parts = re.split(delimiter, line)
                if len(parts) != expected:
                    continue
                names = [good_artist(part) for part in parts]
                if (not all(names) or any(re.search(r"[:;!?]", n) for n in names)
                        or any(key(n) in {"tba", "avenir", "tobeannounced"} for n in names)):
                    continue
                keys = {key(n) for n in names}
                if len(keys) == expected and old_keys <= keys:
                    candidates.append(names)
        if not candidates or len({frozenset(key(n) for n in x) for x in candidates}) != 1:
            return []
        return candidates[0]
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return []


def listed_artists(blocks):
    names, active = [], False
    for i, b in enumerate(blocks):
        text = fold(b["text"])
        if b["tag"].startswith("h"):
            # Some official current-edition lineups use a location heading
            # ("Ils seront à Carhaix") instead of "groupes annoncés".
            # The caller already binds these blocks to the signed edition,
            # and headings stop the list at the next unrelated section.
            roster_heading = re.fullmatch(
                r"(?:ils|elles) seront a [a-z0-9 ]{3,90}", text)
            active = bool(roster_heading or (
                GENRE_LIST.search(text) and
                (ANNOUNCE.search(text) or "groupes" in text)))
        if b["tag"] == "li" and active:
            found = good_artist(b["lead"] or b["text"])
            if found:
                names.append(found)
        if b["tag"] == "p":
            names.extend(counted_inline_artists(b["text"]))
        if b["tag"] != "p" or not (GENRE_LIST.search(text)
                                  and re.search(r"\b(?:nouveaux|nouvelles|"
                                                r"groupes attendus|groupes annonces)\b", text)
                                  and ":" in b["text"] and i + 1 < len(blocks)):
            continue
        nxt = blocks[i + 1]
        if nxt["tag"] != "p" or not 5 <= len(nxt["text"]) <= 2500 or nxt["text"].count(",") < 2:
            continue
        parts = re.split(r"\s*,\s*|\s+et\s+(?=[^,]{2,85}\.?$)", nxt["text"])
        if 3 <= len(parts) <= 60:
            valid = [good_artist(p) for p in parts]
            if all(valid):
                names.extend(valid)
    unique, result = set(), []
    for name in names:
        k = key(name)
        if k not in unique:
            unique.add(k)
            result.append(name)
    return result




def linked_year_labelled_biographies(url, html, row, today, *, root, root_ok,
                                    diagnostic=None):
    """Add explicitly billed artists from a current-year official programme page.

    The dated navigation label on the signed home and the visible programme
    heading must agree. A legacy year in the URL is not content evidence.
    Only genre-labelled headings with their own biographies count; mentions
    in the prose do not. This is additive, not a claim of a complete lineup.
    """
    diagnostic = {} if diagnostic is None else diagnostic
    diagnostic.update(outcome="NOT_ELIGIBLE", artist_labels=0)
    def reject(reason):
        diagnostic["outcome"] = reason
        return []
    try:
        site = row["officialSite"]
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (not root_ok or safe_public_url(url) != url or url == site
                or urlsplit(url).hostname != urlsplit(site).hostname
                or not date.fromisoformat(today) <= start <= end
                or start.year != end.year or (end-start).days > 7
                or row.get("cancelled") is True
                or row.get("status") in (CANCELLED, POSTPONED)
                or not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000):
            return []
        year = str(start.year)
        label = re.compile(r"(?:artistes|artists|groupes|bands|programmation|programme|line up|lineup) " + year)
        # Exact visible, current-edition navigation label; never infer a
        # destination from the URL or permit a conflicting archive label.
        labels = {fold(text) for href, text in root.links[:300]
                  if isinstance(href, str) and urljoin(site, href) == url and text.strip()}
        if not labels or not any(label.fullmatch(x) for x in labels):
            return reject("CURRENT_NAVIGATION_UNPROVEN")
        if any(re.search(r"\b20[2-4]\d\b", x) and not label.fullmatch(x) for x in labels):
            return reject("NAVIGATION_YEAR_CONFLICT")
        from grossesondes_counted_biography_roster import BioBlocks, GENRE
        from grossesondes_structured_edition import no_same_edition_jsonld_contradiction
        if not no_same_edition_jsonld_contradiction(html, row["name"], start, end):
            return reject("STRUCTURED_EDITION_CONFLICT")
        blocks = BioBlocks()
        blocks.feed(html)
        blocks.close()
        if blocks.active is not None:
            return reject("UNCLOSED_BLOCK")
        visible = [(tag, " ".join(lines)) for tag, lines in blocks.blocks]
        headings = [(i, text) for i, (tag, text) in enumerate(visible)
                    if tag.startswith("h") and label.fullmatch(fold(text))]
        if len(headings) != 1:
            return reject("CURRENT_PROGRAMME_TITLE_UNPROVEN")
        anchor = headings[0][0]
        if any(re.fullmatch(r"(?:artistes|artists|groupes|bands|programmation|programme|line up|lineup) 20[2-4]\d", fold(text))
               and not label.fullmatch(fold(text)) for tag, text in visible if tag.startswith("h")):
            return reject("PROGRAMME_YEAR_CONFLICT")
        # A visible, exact festival brand in the scoped page establishes the
        # identity beyond a generic "Artistes 2027" title.
        brand = fold(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
        if len(brand.replace(" ", "")) < 8:
            return reject("BRAND_UNPROVEN")
        section = visible[anchor+1:]
        names, seen, pending = [], set(), None
        brand_seen = False
        for tag, text in section:
            plain = fold(text)
            if tag.startswith("h"):
                if pending is not None:
                    return reject("BIOGRAPHY_UNPROVEN")
                if SENSITIVE.search(plain):
                    return reject("SENSITIVE_HEADING")
                # Explicit announcement of later artists is not a bill.
                if re.fullmatch(r"(?:la suite de la programmation|prochaines annonces|plus d artistes) (?:tres )?(?:prochainement|a venir)", plain) or plain.startswith("suivez nous sur nos reseaux sociaux"):
                    continue
                match = re.fullmatch(r"(.{2,110}?)\s*\(([^()]{2,60})\)\s*[-–—]\s*(.{2,100})", text)
                if match is None:
                    if names:
                        break
                    continue
                name = good_artist(match[1])
                country = match[2].strip()
                # No free-text date, stage or promotional label as country.
                if (not name or not re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ /'’\-]{1,59}", country)
                        or not GENRE.search(fold(match[3]))
                        or key(name) in seen):
                    return reject("ARTIST_HEADING_UNPROVEN")
                pending = name
            elif tag == "p":
                if SENSITIVE.search(plain):
                    return reject("SENSITIVE_PROGRAMME_TEXT")
                if re.search(r"(?<![a-z0-9])" + re.escape(brand) + r"(?![a-z0-9])", plain):
                    brand_seen = True
                if pending is not None and len(plain) >= 30:
                    names.append(pending)
                    seen.add(key(pending))
                    pending = None
        if pending is not None or not brand_seen or not 2 <= len(names) <= 350:
            return reject("BIOGRAPHY_OR_BRAND_UNPROVEN")
        diagnostic.update(outcome="PROVEN_ADDITIVE_ROSTER", artist_labels=len(names))
        return names
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return reject("VISIBLE_PROGRAMME_PARSE_REJECTED")


def linked_artist_grid(url, html, row, today):
    """Extract visible, individually linked artist cards on an edition grid.

    A generic same-origin programme route, visible brand/year and every
    calendar day (including correct weekday) are required. The card's own
    visible label must agree with its individual artist-profile URL.
    No artist roster, venue or festival-specific collector is configured.
    """
    from datetime import timedelta
    from grossesondes_official_html_edition import festival_visible_content
    try:
        site = row["officialSite"]
        if (safe_public_url(url) != url or urlsplit(url).hostname != urlsplit(site).hostname
                or not re.search(r"/(?:lineup|line-up|programmation|programme|program|artists|artistes)/?$",
                                 urlsplit(url).path, re.I)):
            return []
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if start < date.fromisoformat(today) or start.year != end.year or not 0 <= (end-start).days <= 7:
            return []
        visible, _ = festival_visible_content(html)
        visible = fold(visible)
        brand = fold(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
        if (len(brand.replace(" ", "")) < 5
                or not re.search(r"(?<![a-z0-9])" + re.escape(brand) + r"\s+" + str(start.year) + r"\b", visible)
                or SENSITIVE.search(visible)):
            return []
        if not re.search(r"\b(?:line up|lineup|programmation|programme|program)\b", visible):
            return []
        weekdays = dict(WEEKDAY_2027_LABELS, monday=0, tuesday=1,
                        wednesday=2, thursday=3, friday=4, saturday=5, sunday=6)
        day_pattern = re.compile(r"\b(" + "|".join(weekdays) +
                                 r")\s+(\d{1,2})(?:er)?\s+(" + MONTH_NAMES + r")\b")
        days = set()
        for match in day_pattern.finditer(visible):
            day = date(start.year, OFFICIAL_MONTHS[match[3]], int(match[2]))
            if day.weekday() != weekdays[match[1]] or not start <= day <= end:
                return []
            days.add(day)
        if days != {start + timedelta(days=i) for i in range((end-start).days+1)}:
            return []
        class Cards(VisibleText):
            def __init__(self):
                super().__init__()
                self.anchor = None
                self.cards = []
            def handle_starttag(self, tag, attrs):
                if tag in ("nav", "footer", "aside", "header"):
                    attrs = list(attrs) + [("hidden", None)]
                super().handle_starttag(tag, attrs)
                if tag == "a" and not self.hidden():
                    self.anchor = [dict(attrs).get("href"), []]
            def handle_data(self, data):
                super().handle_data(data)
                if self.anchor is not None and not self.hidden():
                    self.anchor[1].append(data)
            def handle_endtag(self, tag):
                if tag == "a" and self.anchor is not None:
                    self.cards.append(self.anchor)
                    self.anchor = None
                super().handle_endtag(tag)
        parser = Cards()
        parser.feed(html)
        parser.close()
        found = {}
        grid_path = urlsplit(url).path.rstrip("/")
        # Some programmes nest profiles under the grid itself. Only a
        # visible day belonging to the verified calendar may prefix a name.
        profile = re.compile(re.escape(grid_path) + r"/([a-zA-Z0-9-]+)/?$")
        for href, parts in parser.cards:
            if not isinstance(href, str) or len(href) > 500 or any(c in href for c in ("%", "#", "?", "\\")):
                continue
            address = urljoin(url, href)
            path = urlsplit(address)
            if (path.hostname != urlsplit(site).hostname or safe_public_url(address) != address
                    or ".." in path.path.split("/")):
                continue
            match = re.search(r"/(?:artist|artists|artiste|artistes|band|bands|groupe|groupes)/([a-zA-Z0-9-]+)/?$", path.path)
            label = " ".join(" ".join(parts).split())
            artist_label = label
            if not match:
                match = profile.fullmatch(path.path)
                dated = re.fullmatch(r"([A-Za-z]+) ([0-9]{1,2}) (.+)", label)
                if (not match or not dated or not any(
                        d.weekday() == weekdays.get(dated[1].casefold())
                        and d.day == int(dated[2]) for d in days)):
                    continue
                artist_label = dated[3]
            name = good_artist(artist_label)
            if (not name or key(name) != key(match[1])
                    or key(name) in ("veryspecialguest", "specialguest", "tba", "tobeannounced", "aconfirmer", "invite") 
                    or not re.search(r"(?<![a-z0-9])" + re.escape(fold(label)) + r"(?![a-z0-9])", visible)):
                continue
            found.setdefault(key(name), name)
            if len(found) > 600:
                return []
        return list(found.values()) if len(found) >= 2 else []
    except (ValueError, TypeError, KeyError, UnicodeError):
        return []


class _ArtistProfileContent(Page):
    """Exclude global navigation/footer from programme and profile evidence."""
    def handle_starttag(self, tag, attrs):
        if tag in ("nav", "footer", "aside", "header", "address"):
            attrs = list(attrs) + [("hidden", None)]
        super().handle_starttag(tag, attrs)


def individual_artist_profile_candidates(url, html, row):
    """Visible programme heading and individually named same-host links."""
    try:
        site = row["officialSite"]
        if (safe_public_url(url) != url or urlsplit(url).hostname != urlsplit(site).hostname
                or not re.search(r"/(?:lineup|line-up|programmation|programme|program|artists|artistes)/?$",
                                 urlsplit(url).path, re.I)
                or not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000):
            return []
        parsed = _ArtistProfileContent()
        parsed.feed(html)
        parsed.close()
        if not any(b["tag"] == "h1" and fold(b["text"]) in
                   ("programmation", "programme", "line up", "lineup", "artists", "artistes")
                   for b in parsed.blocks):
            return []
        found = {}
        for raw, label in parsed.links:
            name = good_artist(label)
            if (not name or not isinstance(raw, str) or len(raw) > 500
                    or any(c in raw for c in ("%", "\\", "#", "?"))
                    or ".." in urlsplit(raw).path.split("/")):
                continue
            target = urljoin(url, raw)
            parts = urlsplit(target)
            if (safe_public_url(target) != target or
                    parts.hostname != urlsplit(site).hostname or target in (site, url)):
                continue
            match = re.fullmatch(r"/([a-zA-Z0-9-]+)/?", parts.path)
            if not match:
                continue
            slug = match[1]
            # CMS duplicate-slug suffix is not part of the artist name.
            if key(slug) != key(name) and key(re.sub(r"-[2-9]\d*$", "", slug)) != key(name):
                continue
            if key(name) in ("merch", "contact", "accueil", "billetterie", "partenaires",
                             "tickets", "infospratiques", "facebook", "instagram", "spotify"):
                continue
            if target in found and key(found[target]) != key(name):
                return []
            found.setdefault(target, name)
        return list(found.items()) if len(found) <= 120 else []
    except (ValueError, TypeError, KeyError, UnicodeError):
        return []


_PROFILE_WEEKDAYS = {"lun": 0, "mar": 1, "mer": 2, "jeu": 3,
                     "ven": 4, "sam": 5, "dim": 6}
_PROFILE_RANGE = re.compile(
    r"(" + "|".join(_PROFILE_WEEKDAYS) + r")\.\s*(\d{1,2})\.(\d{1,2})"
    r"\s*>\s*(" + "|".join(_PROFILE_WEEKDAYS) +
    r")\.\s*(\d{1,2})\.(\d{1,2})\.(20[2-4]\d)")


def individual_artist_profile_proof(html, name, row, intervals):
    """Match a repeated artist H1 and a named edition/calendar heading pair.

    Only prove festival-level participation, never a particular performance
    day, biography claim, genre or GPS. A global warm-up period is eligible
    only if the caller separately proved the split in this same run.
    """
    try:
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return False
        brand = fold(re.sub(r"\s+20[2-4]\d$", "", row["name"]))
        if len(brand.replace(" ", "")) < 8 or not intervals:
            return False
        parsed = _ArtistProfileContent()
        parsed.feed(html)
        parsed.close()
        headings = [b for b in parsed.blocks if b["tag"] in ("h1", "h2", "h3")]
        titles = [b["text"] for b in headings if b["tag"] == "h1"]
        if len(titles) < 2 or any(key(t) != key(name) for t in titles):
            return False
        if not headings or headings[0]["tag"] != "h1":
            return False
        if SENSITIVE.search(fold(" ".join(b["text"] for b in parsed.blocks))):
            return False
        edition = re.compile(re.escape(brand) + r"\s+\d{1,3}")
        seen = set()
        for i, b in enumerate(headings[:-1]):
            if b["tag"] != "h2" or not edition.fullmatch(fold(b["text"])):
                continue
            # Explicit numbered-edition marker, not a year or arbitrary ID.
            if not re.search(r"#\s*\d{1,3}\s*$", b["text"]):
                return False
            nxt = headings[i+1]
            if nxt["tag"] != "h2":
                return False
            m = _PROFILE_RANGE.fullmatch(official_date_fold(nxt["text"]))
            if not m:
                return False
            year = int(m[7])
            start = date(year, int(m[3]), int(m[2]))
            end = date(year, int(m[6]), int(m[5]))
            if (start.weekday() != _PROFILE_WEEKDAYS[m[1]]
                    or end.weekday() != _PROFILE_WEEKDAYS[m[4]]
                    or (start, end) not in intervals):
                return False
            seen.add((start, end))
        return len(seen) == 1
    except (ValueError, TypeError, KeyError, UnicodeError):
        return False


def artist_profile_calendar_intervals(html_pages, row, today, *, diagnostic=None):
    """Allow a global period only with freshly corroborated main dates."""
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if not date.fromisoformat(today) <= start <= end or start.year != end.year:
            return set()
        main = (start, end)
        parent = {"name": re.sub(r"\s+20[2-4]\d$", "", row["name"])}
        intervals, observations = {main}, set()
        for _, html in html_pages:
            visible = official_date(html, parent, start.year)
            structured = official_structured_date(html, parent, start.year)
            weekdays = weekday_labelled_official_dates(html, row, start.year)
            if matching_official_jsonld_present(html, parent, start.year) and structured != main:
                evening_diagnostic = {}
                evening = signed_evening_structured_date(html, row, diagnostic=evening_diagnostic)
                missing_end_diagnostic = {}
                missing_end = (signed_single_day_missing_structured_end(
                    html, row, diagnostic=missing_end_diagnostic)
                    if structured is None and not evening else None)
                if evening or missing_end:
                    structured = evening or missing_end
                elif structured is None:
                    if diagnostic is not None:
                        diagnostic.update(reason="STRUCTURED_CALENDAR_UNPROVEN",
                                          evening=evening_diagnostic,
                                          missing_end=missing_end_diagnostic)
                    return set()
                elif diagnostic is not None:
                    diagnostic.update(reason="STRUCTURED_RANGE_CONFLICT",
                                      evening=evening_diagnostic)
            split = explicitly_split_warmup_dates(html, parent, start.year)
            if split:
                if split[0] != main or (structured and structured != main):
                    return set()
                intervals.add(split[1])
            observations.update(d for d in (visible, structured, weekdays) if d)
        if len(intervals) > 2 or any(
                observed not in intervals and not (
                    observed[0] == observed[1] and start <= observed[0] <= end)
                for observed in observations):
            return set()
        return intervals
    except (ValueError, TypeError, KeyError, UnicodeError):
        return set()


def daily_programme_artists(doc, html, row, today):
    """A complete printed day-by-day programme with explicit concert billing.

    A single official signed domain is enough, but not a bare year or an
    undated list. Require brand in the actual page title, the visible
    programme year and the complete ordered calendar with correct weekdays.
    Only explicit CONCERTS: ... | SALLE ... blocks supply names; exhibitions,
    films, venue labels, unrelated news and sponsor names never do.
    """
    from grossesondes_official_html_edition import festival_visible_content
    from datetime import timedelta
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (start < date.fromisoformat(today) or start.year != end.year
                or not 1 <= (end - start).days <= 7):
            return []
        title = _EditionTitle()
        title.feed(html)
        title.close()
        brand = fold(re.sub(r"\b20[2-4]\d\b", "", row["name"]))
        if len(brand.replace(" ", "")) < 8 or not re.search(
                r"(?<![a-z0-9])" + re.escape(brand) + r"(?![a-z0-9])",
                fold(" ".join(title.parts))):
            return []
        visible, _ = festival_visible_content(html)
        visible = fold(visible)
        years = set(re.findall(r"\bprogramm(?:e|ation)\s+(20[2-4]\d)\b", visible))
        if (years and years != {str(start.year)}) or SENSITIVE.search(visible):
            return []
        blocks = doc.relevant()
        day_pattern = re.compile(
            r"(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\s+"
            r"(\d{1,2})(?:er)?\s+(" + "|".join(OFFICIAL_MONTHS) +
            r")(?:\s+(20[2-4]\d))?")
        days, names, active = [], [], False
        opening_year_proof = False
        for block in blocks:
            normalized = fold(block["text"])
            if block["tag"] in ("h1", "h2", "h3"):
                match = day_pattern.fullmatch(normalized)
                if match:
                    day = date(start.year, OFFICIAL_MONTHS[match[3]], int(match[2]))
                    if (match[4] not in (None, str(start.year))
                            or day.weekday() != WEEKDAY_2027_LABELS[match[1]]
                            or not start <= day <= end or normalized not in visible):
                        return []
                    days.append(day)
                    active = True
                    continue
                active = False
            if not active or block["tag"] != "p" or normalized not in visible:
                continue
            # A dated opening announcement on the first day is equally
            # explicit year proof when the programme title is navigation.
            if days == [start]:
                from grossesondes_official_html_edition import explicit_ranges
                opening_year_proof |= any(
                    begin == finish == start for _, _, begin, finish
                    in explicit_ranges(re.sub(r"\b1er\b", "1", normalized), start.year))
            # Only the explicit concert portion of a mixed daily paragraph.
            billing = re.search(
                r"(?:^|\s)concerts?\s*:\s*([^|]{2,1200})\s*\|\s*"
                r"(?:salle|sc[eè]ne|lieu)\s+[^|]{1,120}$",
                block["text"], re.I)
            if not billing:
                continue
            parts = re.split(r"\s+[†‡•·]\s+", billing[1].strip())
            if not 2 <= len(parts) <= 30:
                continue
            valid = [good_artist(part) for part in parts]
            if (not all(valid) or any(re.search(r"[:;!?]", part) for part in parts)
                    or len({key(n) for n in valid}) != len(valid)):
                continue
            names.extend(valid)
        expected = [start + timedelta(days=i) for i in range((end-start).days + 1)]
        if (days != expected or len(names) > 80
                or not (years == {str(start.year)} or opening_year_proof)):
            return []
        return list({key(n): n for n in names}.values())
    except (KeyError, ValueError, TypeError, UnicodeError):
        return []



def reviewed_ticket_daily_artists(url, html, row, today):
    """Read an explicit counted, day-labelled roster from a reviewed box office.

    The signed event URL and the fresh edition dates authorize this reader.
    Day headings and the declared total bound the roster; no artist registry,
    historical names, guessed dates or extra network requests are involved.
    Return only the flat roster supported by the existing public schema.
    """
    from grossesondes_reviewed_venue_city import blocks
    from grossesondes_official_html_edition import visible_official_edition
    from grossesondes_structured_edition import no_same_edition_jsonld_contradiction

    if not reviewed_box_office(row) or url != row.get("officialSite"):
        return []
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (start < date.fromisoformat(today) or not 1 <= (end-start).days <= 7
                or not visible_official_edition(html, row["name"], start, end)
                or not no_same_edition_jsonld_contradiction(html, row["name"], start, end)):
            return []
        visible = "\n".join(blocks(html))
        if SENSITIVE.search(fold(visible)):
            return []
        headings = list(re.finditer(
            r"(?im)^[ \t]*(?:line[ -]*up|programmation)[ \t]*:[ \t]*", visible))
        if len(headings) != 1:
            return []
        heading = headings[0]
        counts = {int(n) for n in re.findall(
            r"\b(?:line up|lineup|programmation)\s+de\s+(\d{1,2})\s+(?:artistes|groupes)\b",
            fold(visible[:heading.start()]))}
        if len(counts) != 1 or not 2 <= next(iter(counts)) <= 80:
            return []
        section = re.split(
            r"\b(?:tarifs?|billetterie|horaires|infos pratiques)\s*:",
            visible[heading.end():], maxsplit=1, flags=re.I)[0].strip()
        day_pattern = re.compile(
            r"\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\s+"
            r"(\d{1,2})(?:er)?\s+([^\W\d_]+)(?:\s+(20\d{2}))?\s*:", re.I)
        markers = list(day_pattern.finditer(section))
        if not markers or section[:markers[0].start()].strip():
            return []
        days, names = [], []
        for i, marker in enumerate(markers):
            day = date(start.year, OFFICIAL_MONTHS[fold(marker[3])], int(marker[2]))
            if (marker[4] not in (None, str(start.year))
                    or day.weekday() != WEEKDAY_2027_LABELS[fold(marker[1])]
                    or not start <= day <= end or (days and day <= days[-1])):
                return []
            days.append(day)
            stop = markers[i+1].start() if i+1 < len(markers) else len(section)
            billing = section[marker.end():stop].strip()
            parts = re.split(r"\s+\+\s+", billing)
            if not 1 <= len(parts) <= 40 or any(
                    re.search(r"[\n:;!?]", part) for part in parts):
                return []
            valid = [good_artist(part) for part in parts]
            if not all(valid) or len({key(n) for n in valid}) != len(valid):
                return []
            names.extend(valid)
        # A partial daily announcement is useful if it accounts for the
        # announced artist count; never infer that absent days share it.
        unique = list({key(n): n for n in names}.values())
        return unique if len(unique) == next(iter(counts)) else []
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return []


def season_scoped_first_names(doc, html, row, today):
    """Read a locally labelled first-names list, not another seasonal edition.

    The official title must independently prove the signed exact dates/city.
    A separate visible season/year label immediately before the roster heading
    binds the list to that edition. Stop at the next non-list block; navigation,
    historical cards and another season's names never authorize this route.
    """
    if not exact_edition_city(html, row):
        return []
    try:
        start = date.fromisoformat(row["startDate"])
        if start < date.fromisoformat(today):
            return []
        title = _EditionTitle()
        title.feed(html)
        title.close()
        seasons = set(re.findall(
            rf"\b(ete|hiver|printemps|automne)\s+{start.year}\b",
            fold(" ".join(title.parts))))
    except (KeyError, ValueError, TypeError):
        return []
    description = current_edition_description(html, row)
    if description is not None:
        seasons.add(description['season'])
    if len(seasons) != 1:
        return []
    label = next(iter(seasons)) + " " + str(start.year)
    names = []
    blocks = doc.blocks
    for i, heading in enumerate(blocks):
        if (i == 0 or heading["tag"] not in ("h2", "h3")
                or heading["scope"] not in ("main", "article")
                or fold(heading["text"]) not in (
                    "les premiers noms", "premiers noms",
                    "les premiers artistes", "premiers artistes",
                    "les premiers groupes", "premiers groupes")):
            continue
        previous = blocks[i - 1]
        if (previous["tag"] != "p" or previous["scope"] != heading["scope"]
                or fold(previous["text"]) != label):
            continue
        for item in blocks[i + 1:]:
            if item["tag"] != "li" or item["scope"] != heading["scope"]:
                break
            if SENSITIVE.search(fold(item["text"])):
                continue
            name = good_artist(re.sub(r"\s*[↗→]\s*$", "",
                                      item["lead"] or item["text"]))
            if name:
                names.append(name)
    return names



class _SeasonTicketCards(VisibleText):
    """Read visible first-party image alt and status within one section/list item."""
    def __init__(self):
        super().__init__()
        self.sections = []
        self.active = []
        self.cards = []
        self.labels = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        tags = [t for t, _ in self.stack]
        if (self.hidden() or "main" not in tags
                or any(t in tags for t in ("nav", "header", "footer", "aside"))):
            return
        if tag == "section":
            section = {"labels": [], "cards": []}
            self.sections.append(section)
            self.active.append((len(self.stack), section))
        if not self.active:
            return
        section = self.active[-1][1]
        if tag == "p" and not self.cards:
            self.labels.append((len(self.stack), section, []))
        if tag == "li":
            self.cards.append((len(self.stack), section, [], []))
        if tag == "img" and self.cards and self.cards[-1][1] is section:
            attributes = dict(attrs)
            if ("hidden" in attributes or attributes.get("aria-hidden") == "true"
                    or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                 attributes.get("style") or "", re.I)):
                return
            alt = attributes.get("alt")
            # Unlike OCR, this is a literal organizer-authored accessible label.
            if isinstance(alt, str) and 0 < len(alt) <= 180:
                self.cards[-1][3].append(alt)

    def handle_data(self, data):
        if (not self.hidden() and
                not any(t in ("nav", "header", "footer", "aside") for t, _ in self.stack)):
            if self.cards:
                self.cards[-1][2].append(data)
            if self.labels:
                self.labels[-1][2].append(data)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        depth = len(self.stack)
        while self.labels and self.labels[-1][0] > depth:
            _, section, values = self.labels.pop()
            section["labels"].append(fold(" ".join(values)))
        while self.cards and self.cards[-1][0] > depth:
            _, section, values, alts = self.cards.pop()
            section["cards"].append((" ".join(values), alts))
        while self.active and self.active[-1][0] > depth:
            self.active.pop()


def seasonal_ticket_card_offers(html, row, today):
    """All explicitly priced and status-labelled tiers of the signed season.

    Unknown status, incomplete price cards and inconsistent duplicate tiers
    defer the entire section. Never pair a price from another list item with
    a status, infer a duration from a festival's dates or advertise a sold
    out tier as available. Only exact signed first-party editions qualify.
    """
    if not exact_edition_city(html, row):
        return {}
    try:
        start = date.fromisoformat(row["startDate"])
        if start < date.fromisoformat(today):
            return {}
        title = _EditionTitle()
        title.feed(html)
        title.close()
        seasons = set(re.findall(
            rf"\b(ete|hiver|printemps|automne)\s+{start.year}\b",
            fold(" ".join(title.parts))))
        description = current_edition_description(html, row)
        if description:
            seasons.add(description["season"])
        if len(seasons) != 1:
            return {}
        label = next(iter(seasons)) + " " + str(start.year)
        parser = _SeasonTicketCards()
        parser.feed(html)
        parser.close()
    except (KeyError, TypeError, ValueError, UnicodeError):
        return {}
    offers = {}
    for section in parser.sections:
        labels = set(section["labels"])
        if not labels.intersection({"billetterie " + label, "les pass " + label,
                                    "tarifs " + label}):
            continue
        season_labels = {m.group() for text in labels for m in re.finditer(
            r"\b(?:ete|hiver|printemps|automne)\s+20[2-4]\d\b", text)}
        if season_labels != {label}:
            continue
        local = {}
        for raw, alts in section["cards"]:
            candidates = [re.fullmatch(
                r"Pass\s+([1-7])\s+jours?\s+([^:;€]{1,65}?)\s*:\s*"
                r"(\d{2,4}(?:[,.]\d{2})?)\s*€\.?", alt.strip(), re.I)
                for alt in alts]
            matched = [m for m in candidates if m]
            if not matched:
                # A paid festival card without a priced accessible label is
                # incomplete. A separate free camping card is not a price tier.
                if re.search(r"\bfestival\b", fold(raw)):
                    return {}
                continue
            if len(matched) != 1:
                return {}
            m = matched[0]
            duration, tier, price = int(m[1]), m[2].strip(), m[3].replace(".", ",")
            visible = fold(raw)
            if (not re.search(r"\b" + re.escape(fold(tier)) + r"\b", visible)
                    or re.search(r"\b(?:disponibilite actualisation|bientot disponible)\b", visible)):
                return {}
            statuses = set(re.findall(
                r"\bdisponibilite\s+(disponible|epuise|complet|sold out)\b", visible))
            statuses = {"disponible" if value == "disponible" else "épuisé"
                        for value in statuses}
            if len(statuses) != 1:
                return {}
            offer_key = (duration, fold(tier))
            value = (tier, price + " €", next(iter(statuses)))
            if offer_key in local and local[offer_key] != value:
                return {}
            local[offer_key] = value
        for k, v in local.items():
            if k in offers and offers[k] != v:
                return {}
            offers[k] = v
    return offers


def seasonal_ticket_summary(offers):
    if not offers:
        return None
    summary = " ; ".join(
        f"Pass {days} jour{'s' if days > 1 else ''} — {tier} : {price} ({status})"
        for (days, _), (tier, price, status) in sorted(offers.items()))
    summary += (" — billetterie officielle ouverte"
                if any(v[2] == "disponible" for v in offers.values())
                else " — formules affichées épuisées")
    return summary if len(summary) <= 350 else None


def parsed_seasonal_ticket_summary(value):
    """Recognize only the canonical, fully status-labelled tier summary."""
    if not isinstance(value, str) or len(value) > 350:
        return {}
    body, separator, suffix = value.rpartition(" — ")
    if not separator or suffix not in (
            "billetterie officielle ouverte", "formules affichées épuisées"):
        return {}
    offers = {}
    for item in body.split(" ; "):
        m = re.fullmatch(
            r"Pass ([1-7]) jours? — ([^:;€]{1,65}?) : "
            r"(\d{2,4}(?:,\d{2})? €) \((disponible|épuisé)\)", item)
        if not m:
            return {}
        days, tier, price, status = int(m[1]), m[2], m[3], m[4]
        k = (days, fold(tier))
        if k in offers:
            return {}
        offers[k] = (tier, price, status)
    return offers if seasonal_ticket_summary(offers) == value else {}


def advertised_passes(blocks):
    found = {}
    # Explicit, visible ticket-card offers take precedence over generic
    # article snippets. On live festival pages an old Early Bird tier can
    # read "sold out" beside a CURRENT "tarif normal ... en vente" tier
    # of that same 4-day category. Never veto the newer priced offer
    # merely because a DIFFERENT tier is exhausted.
    for card in blocks:
        if card.get("tag") != "li" or not isinstance(card.get("text"), str):
            continue
        raw = card["text"]
        categories = {int(x.group(1)) for x in PASS.finditer(fold(raw))}
        if len(categories) != 1:
            continue
        prices = list(PRICE.finditer(raw))
        for idx, match in reversed(list(enumerate(prices))):
            following = raw[match.end():min(
                match.end() + 115,
                prices[idx + 1].start() if idx + 1 < len(prices)
                else len(raw))]
            status = fold(following)
            if (re.search(r"\b(?:en vente|ouverte|ouvert|disponible)\b", status)
                    and not re.search(r"\b(?:epuise|sold out|complet)\b", status)):
                found[next(iter(categories))] = (
                    match.group(1).replace(".", ",") + " €")
                break

    # Full official announcements are also first-party price evidence:
    # "Pass 4J est désormais disponible au tarif normal de 239 €"
    # remains true even if ANOTHER tier (Early Bird) is labelled SOLD OUT.
    for block in blocks:
        if not isinstance(block.get("text"), str):
            continue
        for current in NORMAL_PRICE_AVAILABLE.finditer(block["text"]):
            found[int(current.group(1))] = (
                current.group(2).replace(".", ",") + " €")

    text = [b["text"] for b in blocks]
    for i, block in enumerate(text):
        # An article may say "Pass 4J: 239 €; Pass 1J also on sale".
        # Its 4J amount is NOT a 1J price. Only use this fallback if the
        # local block names exactly one pass category. Explicit bound offers
        # above remain usable even in multi-category announcements.
        categories = list(PASS.finditer(fold(block)))
        if len({match.group(1) for match in categories}) != 1:
            continue
        for category in categories:
            if int(category.group(1)) in found:
                continue
            # The price and sale status may be in distinct consecutive
            # blocks. Stop BEFORE another pass category, never borrow its
            # price for a different pass.
            pieces = [block]
            for sibling in text[i + 1:i + 4]:
                if PASS.search(fold(sibling)):
                    break
                pieces.append(sibling)
            near = " ".join(pieces)[:480]
            price = PRICE.search(near)
            if price is None:
                continue
            norm = fold(near)
            if not re.search(r"\b(?:en vente|ouverte|ouvert|disponible)\b", norm):
                continue
            if re.search(r"\b(?:epuise|sold out|complet)\b", norm):
                continue
            found[int(category.group(1))] = price.group(1).replace(".", ",") + " €"
    return found


def matches_edition(doc, row, today, *, root_ok):
    try:
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        if not start <= end or start < date.fromisoformat(today):
            return False
    except (KeyError, TypeError, ValueError):
        return False
    visible = fold(" ".join(b["text"] for b in doc.relevant()))
    if SENSITIVE.search(visible):
        return False
    brand = [w for w in fold(row.get("name", "")).split()
             if len(w) >= 5 and w not in
             ("festival", "festivals", "metal", "rock", "open", "music", "edition")]
    named = any(re.search(r"\b" + re.escape(w) + r"\b", visible)
                for w in brand)
    has_year = re.search(r"\b" + str(start.year) + r"\b", visible) is not None
    if named and has_year:
        return True
    # A first-party news item may refer to "18e édition" and the exact
    # published weekend without repeating the brand/year. Its signed home
    # MUST explicitly name the actual year and edition first.
    days = str(start.day) + " au " + str(end.day)
    return bool(root_ok and "edition" in visible and
                start.month == end.month and days in visible)


def home_matches_edition(doc, row, today):
    """Festival home may have 2026 news <article> before 2027 <main>.

    A news teaser must not hide the signed current edition's own homepage
    section. A cross-edition article itself is still independently checked.
    """
    if matches_edition(doc, row, today, root_ok=False):
        return True
    main_only = Page()
    main_only.blocks = [b for b in doc.blocks if b["scope"] == "main"]
    return bool(main_only.blocks and
                matches_edition(main_only, row, today, root_ok=False))


def current_visible_artist_card_roster(html, row, today):
    """Additive evidence on the signed, current-edition organizer page.

    Exact visible date/identity and a dated programme scope are required;
    the card reader itself is not a publication authority. No links or image
    URLs are fetched by this route. The existing Publisher applies the delta.
    """
    try:
        start = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        known = row.get("lineup")
        if (start < date.fromisoformat(today) or start > end
                or start.year != end.year
                or not isinstance(known, list) or not known
                or type(row.get("bands")) is not int
                or row["bands"] != len(known)
                or row.get("cancelled") is True
                or row.get("status") in (CANCELLED, POSTPONED)
                or not visible_official_edition(html, row["name"], start, end)):
            return []
        parent = {"name": re.sub(r"\s+20[2-4]\d$", "", row["name"])}
        if (matching_official_jsonld_present(html, parent, start.year)
                and official_structured_date(html, parent, start.year) != (start, end)):
            return []
        observed = read_artist_cards(html, known, edition_year=start.year)
        return [name for item in observed
                if (name := good_artist(item["name"]))]
    except (ValueError, KeyError, TypeError, RecursionError):
        return []


def reconciled_signed_roster_metadata(row, *, counts_only=False):
    """Normalize exact stale roster assertions using the already signed roster.

    No new source, artist, date, place, price or verification timestamp is
    established here. Preserve bespoke editorial prose unless it matches
    the explicit historical count/list and declared-total templates.
    """
    if not isinstance(row, dict) or row.get("cancelled") is True or row.get("status") in (CANCELLED, POSTPONED):
        return {}
    names, count = row.get("lineup"), row.get("bands")
    if (not isinstance(names, list) or not names or type(count) is not int
            or not 1 <= count <= 350 or count != len(names)
            or not all(isinstance(n, str) and key(n) for n in names)):
        return {}
    confirmed = {key(n) for n in names}
    if len(confirmed) != count:
        return {}
    if (not isinstance(row.get("auditSources"), list)
            or not isinstance(row.get("source"), str)
            or row["source"] not in row["auditSources"]):
        return {}
    # Regenerate only the exact standalone sentence emitted below. Keep
    # historical prose, quoted counts and unrelated numbers unchanged.
    changes = {}
    notes = row.get("notes")
    status = row.get("verificationStatus")
    if isinstance(notes, str) and len(notes) <= 16000:
        template = re.compile(
            r"(?:^|(?<=[.!?] ))([1-9][0-9]{0,2}) artistes nommément confirmés "
            r"dans la programmation publiée\.(?=\s|$)")
        matches = list(template.finditer(notes))
        if (len(matches) == 1 and "Programmation non annoncée." not in notes
                and notes.count("artistes nommément confirmés dans la programmation publiée.") == 1):
            start, end = matches[0].span(1)
            if notes[start:end] != str(count):
                changes["notes"] = notes[:start] + str(count) + notes[end:]
            if isinstance(status, str):
                suffix = re.search(r" ; ([1-9][0-9]{0,2}) artistes annoncés\Z", status)
                if suffix and suffix[1] != str(count):
                    changes["verificationStatus"] = status[:suffix.start(1)] + str(count) + status[suffix.end(1):]
        # A first confirmed lineup supersedes this exact edition-specific
        # assertion only. Keep the dated price and venue evidence intact.
        year = str(row.get("startDate", ""))[:4]
        if (not matches and re.fullmatch(r"20[2-4]\d", year)
                and str(row.get("endDate", "")).startswith(year + "-")
                and "Programmation non annoncée." not in notes):
            empty = re.compile(r"(?:^|(?<=[.!?] ))Aucun artiste " + year
                               + r" confirmé sur les sources consultées\.(?=\s|$)")
            if len(empty.findall(notes)) == 1:
                changes["notes"] = empty.sub(
                    f"{count} artistes nommément confirmés dans la programmation publiée.", notes)
    if counts_only:
        return changes
    reported = row.get("reportedLineupUnconfirmed")
    resolved = []
    if isinstance(reported, list) and all(isinstance(n, str) and key(n) for n in reported):
        resolved = [n for n in reported if key(n) in confirmed]
        remaining = [n for n in reported if key(n) not in confirmed]
        if resolved:
            changes["reportedLineupUnconfirmed"] = remaining
    notes = row.get("notes")
    if not isinstance(notes, str) or len(notes) > 16000:
        return changes
    # A formerly empty roster may retain an exact standalone editorial
    # sentence. Reconcile only that sentence from the signed names; do not
    # claim that the lineup is complete or alter price/location evidence.
    empty_note = re.compile(r"(?<!\S)Programmation non annoncée\.(?=\s|$)")
    if len(list(empty_note.finditer(notes))) == 1:
        changes["notes"] = empty_note.sub(
            f"{count} artistes nommément confirmés dans la programmation publiée.", notes)
    status = row.get("verificationStatus")
    if (isinstance(status, str) and
            status.endswith(" ; programmation à venir") and
            "notes" in changes):
        changes["verificationStatus"] = (
            status.removesuffix(" ; programmation à venir")
            + f" ; {count} artistes annoncés")
    # Match the entire old count/list assertion, not a random count in a
    # venue description or tariff. Every historical name must still be signed.
    listing = re.search(
        r"\bet (\d{1,3}) groupes nommément listés \(([^()\n]{2,8000})\)\.",
        notes)
    total = re.search(
        r"La billetterie annonce (\d{1,3}) groupes à terme, "
        r"la programmation reste donc PARTIELLE\.", notes)
    if not listing or not total or int(total[1]) != count:
        return changes
    old_count = int(listing[1])
    old_keys = {key(n.strip()) for n in listing[2].split(",")}
    if not 0 < old_count < count or len(old_keys) != old_count or not old_keys <= confirmed:
        return changes
    if len(list(re.finditer(re.escape(listing[0]), notes))) != 1 or len(list(re.finditer(re.escape(total[0]), notes))) != 1:
        return changes
    fresh = notes.replace(listing[0],
        f"et {count} groupes nommément confirmés dans la programmation publiée.")
    fresh = fresh.replace(total[0],
        f"Le nombre annoncé de {count} groupes est atteint dans la programmation publiée.")
    status = row.get("verificationStatus")
    confidence = row.get("sourceConfidence")
    if isinstance(status, str):
        status = status.replace(f"{old_count} artistes confirmés sur billetterie",
                                f"{count} artistes confirmés sur billetterie")
    if isinstance(confidence, str):
        confidence = confidence.replace(f"programmation partielle de {old_count} groupes",
                                        f"programmation de {count} groupes confirmés")
    for name in resolved:
        # Only the obsolete artist-specific historical caveat is removed.
        # Keep the original secondary-source attribution for ticket prices.
        fresh = re.sub(
            r"(?<!\S)" + re.escape(name) +
            r" figure dans l’annonce du média [^;\n]{1,140} du \d{2}/\d{2}/20\d{2}"
            r" mais pas dans les " + str(old_count) +
            r" noms listés sur la description [^;\n]{1,100} consultée : "
            r"contribution rapportée par source secondaire, à recouper sur un support officiel\. ",
            "", fresh, count=1, flags=re.I)
        if isinstance(status, str):
            status = re.sub(r", " + re.escape(name) + r" rapporté par média(?= ;)",
                            "", status, count=1, flags=re.I)
        if isinstance(confidence, str):
            confidence = re.sub(r"(?<= pour )" + re.escape(name) +
                                r" et tarif Early Bird\b", "le tarif Early Bird",
                                confidence, count=1, flags=re.I)
    for field, value in (("notes", fresh), ("verificationStatus", status),
                         ("sourceConfidence", confidence)):
        if isinstance(value, str) and value != row.get(field):
            changes[field] = value
    return changes


def partial_lineup_pending(row):
    """Scheduling hint only: an explicit incomplete roster in signed metadata.

    Do not equate every small festival with an unfinished programme. A
    known announced total, once reached, supersedes a stale partial note.
    Nothing here authorizes a field change.
    """
    names, count = row.get("lineup"), row.get("bands")
    if (not isinstance(names, list) or not names or type(count) is not int
            or count != len(names)):
        return False
    words = fold(" ".join(str(row.get(field) or "") for field in
                         ("notes", "verificationStatus", "sourceConfidence")))
    totals = {int(n) for n in re.findall(
        r"\b(\d{1,3})\s+(?:groupes|artistes)\s+(?:a terme|au total|attendus)\b",
        words)}
    if len(totals) == 1:
        return count < next(iter(totals)) <= 350
    return bool(re.search(
        r"\b(?:programmation|affiche)\s+(?:reste\s+)?(?:donc\s+)?"
        r"(?:potentiellement\s+)?(?:partielle|incomplete|a completer|"
        r"susceptible\s+d\s+etre\s+completee)\b|"
        r"\bpremiers?\s+(?:noms|groupes|artistes)\b", words))


def signed_rotation(published, today, limit=MAX_HOSTS, tick=None,
                    browser_sites=(), *, alternate_order=False,
                    rotate_within_batch=False, prioritize_partial=False):
    if (not isinstance(published, dict) or published.get("schema") != 1 or
            type(limit) is not int or not 0 <= limit <= 60):
        raise ValueError("Invalid signed source rotation")
    grouped = {}
    for row in published["festivals"]:
        url = row.get("officialSite")
        if (not isinstance(url, str) or safe_public_url(url) != url or
                (classify(url) in ("TICKETING", "SOCIAL", "MEDIA", "THIRD_PARTY")
                 and not reviewed_box_office(row))):
            continue
        try:
            start = row.get("startDate")
            if start is None and row.get("endDate") is None:
                # Recheck signed year-specific future editions awaiting dates.
                m = re.fullmatch(r".+\s+(20[2-4]\d)", row.get("name") or "")
                if (not m or not str(row.get("slug", "")).endswith("-" + m[1])
                        or not date.fromisoformat(today).year <= int(m[1])
                               <= date.fromisoformat(today).year + 2):
                    continue
            elif date.fromisoformat(start) < date.fromisoformat(today):
                continue
        except (ValueError, TypeError, KeyError):
            continue
        grouped.setdefault(url, []).append(row)
    urls = sorted(grouped, key=lambda u: sha256(u.encode()).hexdigest())
    if not urls or not limit:
        return []
    # All slots are reached even when total source count is divisible by 8.
    batch = (date.fromisoformat(today).toordinal() * 2 if tick is None else tick)
    priority = [u for u in urls if prioritize_partial and any(
        partial_lineup_pending(row) for row in grouped[u])]
    ordinary = [u for u in urls if u not in priority]
    def pick(pool, budget, *, wrap):
        if not pool or budget <= 0:
            return []
        width = min(len(pool), budget)
        offset = batch % ceil(len(pool) / width) * width
        chosen = pool[offset:offset + width]
        if wrap and len(chosen) < width:
            chosen += pool[:width - len(chosen)]
        return chosen
    if priority and limit >= 4:
        # Keep distinct, exhaustive round-robin pools. No extra HTTP sites;
        # at most a quarter of the ordinary budget is preferential, with
        # spare slots lent to the other pool.
        reserve = min(len(priority), max(1, limit // 4))
        regular_budget = min(len(ordinary), limit - reserve)
        priority_budget = min(len(priority), limit - regular_budget)
        selected = (pick(priority, priority_budget, wrap=True)
                    + pick(ordinary, regular_budget, wrap=True))
    else:
        selected = pick(urls, limit, wrap=limit >= 24)
    # Chromium and HTTPS use different rotations. Process the successfully
    # rendered signed roots in THIS cycle, even when outside the raw batch.
    # The regular raw rotation is untouched; browser-only links and unknown
    # domains cannot create extra targets. At most eight roots are added.
    browser_extra = [url for url in urls
                     if url in browser_sites and url not in selected][:8]
    selected += browser_extra[:max(0, 60 - len(selected))]
    # OCR uses a smaller browser budget than the raw batch. Reverse each
    # complete rotation so the tail is not permanently starved.
    if alternate_order and (batch // ceil(len(urls) / limit)) % 2:
        selected.reverse()
    if rotate_within_batch and selected:
        # Each complete rotation advances the first source in this batch.
        # Preserve membership; a small shared image budget must not always
        # be consumed by the same first origins. A retry is deterministic.
        shift = (batch // ceil(len(urls) / limit)) % len(selected)
        selected = selected[shift:] + selected[:shift]
    return [(url, grouped[url]) for url in selected]


class _OfficialImageEditionIdentity(HTMLParser):
    """Read visible first-party image alt text; no external image fetch."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.alts = []

    def handle_starttag(self, tag, attrs):
        if tag != "img" or len(self.alts) >= 50:
            return
        props = dict(attrs)
        if ("hidden" in props or props.get("aria-hidden") == "true"
                or re.search(r"display\s*:\s*none", props.get("style") or "", re.I)):
            return
        value = props.get("alt")
        if isinstance(value, str) and 8 <= len(value) <= 180:
            self.alts.append(value)


WEEKDAY_2027_LABELS = {
    "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
    "vendredi": 4, "samedi": 5, "dimanche": 6,
}
WEEKDAY_NAMES = "|".join(WEEKDAY_2027_LABELS)
MONTH_NAMES = "|".join(sorted(OFFICIAL_MONTHS, key=len, reverse=True))
WEEKDAY_DATE_SEQUENCE = re.compile(
    r"(?<![a-z0-9])((?:(?:" + WEEKDAY_NAMES +
    r")\s+\d{1,2}\s+){2,7})(" + MONTH_NAMES + r")\s+(20[2-4]\d)\b"
)


def explicitly_split_warmup_dates(html, parent, year):
    """Prove a main festival interval separately from its one-day warm-up.

    Require one visible paragraph with the signed brand, explicit edition
    year, overall range, separately labelled warm-up and counted festival
    days. No year, month, weekday, duration or unrelated date is guessed.
    Returns (main interval, overall interval) or None.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    words = re.findall(r"[a-z0-9]+", fold(parent.get("name", "")))
    if len("".join(words)) < 8:
        return None
    brand = re.compile(r"(?<![a-z0-9])" + r"[\W_]+".join(
        map(re.escape, words)) + r"(?![a-z0-9])")
    # Keep the new route intentionally narrow: one preceding warm-up
    # day, followed by two explicitly counted and weekday-labelled days.
    split = re.compile(
        r"\bdu\s+(\d{1,2})\s+au\s+(\d{1,2})\s+(" + MONTH_NAMES +
        r")\s+(20[2-4]\d)\b[^.!?;]{0,160}?\bavec\s+(?:une\s+)?"
        r"(?:soiree\s+)?warm[\s-]*up\s+(?:le\s+)?(" + WEEKDAY_NAMES +
        r")\s+(\d{1,2})\s+(" + MONTH_NAMES + r")\s+et\s+"
        r"(?:2|deux)\s+jours\s+de\s+festival\s+(?:le\s+)?(" +
        WEEKDAY_NAMES + r")\s+(\d{1,2})\s+et\s+(?:le\s+)?(" +
        WEEKDAY_NAMES + r")\s+(\d{1,2})\s+(" + MONTH_NAMES + r")\b")
    parser = VisibleParagraphs()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    matches, named_ranges = set(), set()
    for raw in " ".join(parser.parts).split(VisibleParagraphs.SEP):
        if not 0 < len(raw) <= 1600:
            continue
        block = " ".join(official_date_fold(raw).split())
        if not brand.search(block):
            continue
        years = set(re.findall(r"\b20[2-4]\d\b", block))
        if str(year) not in years:
            continue
        if years != {str(year)} or OFFICIAL_CANCELLATION.search(block):
            return None
        named_ranges.update((a, b) for _, _, a, b in
                            current_visible_ranges(block, year))
        for m in split.finditer(block):
            if not re.search(brand.pattern + r"\s+(?:aura lieu|se tiendra|se deroulera)\s*$",
                             block[:m.start()]):
                continue
            if (int(m[4]) != year or m[3] != m[7] or m[3] != m[12]):
                return None
            try:
                month = OFFICIAL_MONTHS[m[3]]
                begin, end, warm, first, last = (
                    date(year, month, int(m[i])) for i in (1, 2, 6, 9, 11))
            except (ValueError, KeyError):
                return None
            if (begin != warm or end != last
                    or first.toordinal() != warm.toordinal() + 1
                    or last.toordinal() != first.toordinal() + 1
                    or any(d.weekday() != WEEKDAY_2027_LABELS[label]
                           for d, label in ((warm, m[5]), (first, m[8]),
                                            (last, m[10])))):
                return None
            matches.add(((first, last), (begin, end)))
    if len(matches) != 1:
        return None
    main, overall = next(iter(matches))
    # Other current-edition named calendar statements must corroborate
    # this proof. Never reinterpret an independently conflicting range.
    if any(interval not in (main, overall) and not (
            interval[0] == interval[1] and
            overall[0] <= interval[0] <= overall[1])
           for interval in named_ranges):
        return None
    return main, overall


def reconcile_official_date_ranges(ranges):
    """One fully dated range may contain corroborating single-day mentions.

    A page can say "Friday 27, Saturday 28, Sunday 29 August" while a
    second conservative parser recognizes only "29 August". That is not
    a contradiction. However, two distinct multi-day intervals, disjoint
    dates and partly overlapping ranges must not silently be reconciled.
    """
    unique = set(ranges)
    if not unique:
        return None
    candidates = [
        interval for interval in unique
        if all(other == interval or (
            other[0] == other[1]
            and interval[0] <= other[0] <= interval[1])
            for other in unique)
    ]
    return candidates[0] if len(candidates) == 1 else None


def undated_official_evidence_diagnostic(html, row, year):
    """Report safe proof flags for an undated signed official site.

    Never return scraped text or HTML, and never grant publication authority:
    the existing independent source validators remain decisive.
    """
    flags = {
        "raw_year_token": False,
        "visible_year_token": False,
        "visible_weekday_sequence": False,
        "title_matches_identity": False,
        "current_edition_logo_alt": False,
    }
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return flags
    title = _EditionTitle()
    images = _OfficialImageEditionIdentity()
    body = VisibleText()
    try:
        title.feed(html)
        title.close()
        images.feed(html)
        images.close()
        body.feed(html)
        body.close()
    except (ValueError, TypeError, UnicodeError):
        return flags
    brand = fold(re.sub(r"\b20[2-4]\d\b", "", row.get("name", "")))
    if len(key(brand)) < 8:
        return flags
    expression = re.compile(
        r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, brand.split()))
        + r"(?![a-z0-9])"
    )
    title_words = fold(" ".join(title.parts))
    visible = fold(" ".join(body.parts))
    flags["raw_year_token"] = bool(re.search(
        r"(?<!\d)" + str(year) + r"(?!\d)", html))
    flags["visible_year_token"] = bool(re.search(
        r"\b" + str(year) + r"\b", visible))
    flags["visible_weekday_sequence"] = any(
        match.group(3) == str(year)
        for match in WEEKDAY_DATE_SEQUENCE.finditer(visible)
    )
    flags["title_matches_identity"] = bool(expression.search(title_words))
    flags["current_edition_logo_alt"] = any(
        expression.search(fold(alt))
        and set(re.findall(r"\b20[2-4]\d\b", fold(alt))) == {str(year)}
        for alt in images.alts
    )
    return flags


def weekday_labelled_official_dates(html, row, year):
    """Bind explicit weekday/day sequences to the registered festival title.

    Some official festivals print VENDREDI 27 SAMEDI 28 DIMANCHE 29 AOUT 2027
    without a numeric range. Do not borrow days from an unrelated organizer
    event, infer an end date, or trust a mismatching weekday/year.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    title = _EditionTitle()
    images = _OfficialImageEditionIdentity()
    body = VisibleText()
    try:
        title.feed(html)
        title.close()
        images.feed(html)
        images.close()
        body.feed(html)
        body.close()
    except (ValueError, TypeError, UnicodeError):
        return None
    title_words = fold(" ".join(title.parts))
    brand = fold(re.sub(r"\b20[2-4]\d\b", "", row.get("name", "")))
    if len(key(brand)) < 8:
        return None
    expected_brand = re.compile(
        r"(?<![a-z0-9])" +
        r"\s+".join(map(re.escape, brand.split())) + r"(?![a-z0-9])"
    )
    title_brand = bool(expected_brand.search(title_words))
    image_brand = any(
        expected_brand.search(fold(alt))
        and set(re.findall(r"\b20[2-4]\d\b", fold(alt))) == {str(year)}
        for alt in images.alts
    )
    # An explicit contradictory year in the first-party title is a veto,
    # even when an image logo contains the requested edition year.
    title_years = set(re.findall(r"\b20[2-4]\d\b", title_words))
    if ((title_years and title_years != {str(year)})
            or not (title_brand or image_brand)):
        return None
    visible = fold(" ".join(body.parts))
    if OFFICIAL_CANCELLATION.search(visible):
        return None
    matches = set()
    for match in WEEKDAY_DATE_SEQUENCE.finditer(visible):
        if int(match.group(3)) != year:
            continue
        month = OFFICIAL_MONTHS.get(match.group(2))
        if month is None:
            continue
        labels = re.findall(r"(" + WEEKDAY_NAMES + r")\s+(\d{1,2})",
                            match.group(1))
        if not 2 <= len(labels) <= 7:
            return None
        try:
            dates = [date(year, month, int(day)) for _, day in labels]
        except ValueError:
            return None
        if (any(day.weekday() != WEEKDAY_2027_LABELS[label]
                for (label, _), day in zip(labels, dates))
                or any(right.toordinal() != left.toordinal() + 1
                       for left, right in zip(dates, dates[1:]))):
            return None
        matches.add((dates[0], dates[-1]))
    return next(iter(matches)) if len(matches) == 1 else None

def multivenue_department_from_access(html, row, city, fetch, *, diagnostic=None):
    """Disambiguate a proven commune using a named participating venue.

    The signed professional event must prove its exact dates and same town
    across multiple venues. Read the current event page and bounded access
    links of this same HTTPS host. Accept a postal address under the venue's
    own heading ONLY if the current
    event explicitly names that venue in its stages list. No generic organizer
    address, venue selection, guessed postal code or cross-host referral.
    The code is a metropolitan department selector, not geographic proof;
    the independent government commune resolver must still prove uniqueness.
    """
    from grossesondes_openagenda_linked_edition import PROFESSIONAL_PUBLIC_CONFIDENCE
    diagnostic = diagnostic if isinstance(diagnostic, dict) else {}
    diagnostic["multivenue_postcode"] = "signed_multivenue_identity_unproven"
    site = row.get("officialSite")
    if (row.get("sourceConfidence") != PROFESSIONAL_PUBLIC_CONFIDENCE
            or row.get("source") != site or safe_public_url(site) != site
            or normal_city(_city_from_multivenue_edition(html, row)) != normal_city(city)):
        return None

    class MainBody(VisibleParagraphs):
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer", "aside", "header"):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)

    class VenueHeadings(VisibleInstitutionHeadings):
        def __init__(self, same_event_page=False):
            super().__init__()
            self.same_event_page = same_event_page

        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "aside", "header") or (
                    tag == "footer" and not self.same_event_page):
                attrs = list(attrs) + [("hidden", None)]
            # The actual participating venue often identifies its own
            # address under an h3/h4 in the signed event's contact section.
            # Do not extend this exception to unrelated access-page footers.
            if self.same_event_page and tag in ("h3", "h4", "h5", "h6"):
                tag = "h2"
            super().handle_starttag(tag, attrs)

        def handle_endtag(self, tag):
            if self.same_event_page and tag in ("h3", "h4", "h5", "h6"):
                tag = "h2"
            super().handle_endtag(tag)

    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        body = MainBody()
        body.feed(html)
        body.close()
        stage_lists = []
        for raw in " ".join(body.parts).split(body.SEP):
            if not 0 < len(raw) <= 1600:
                continue
            # HTML indentation, line wrapping and nested inline tags are
            # not part of the venue's identity or the printed date.
            raw = " ".join(raw.split())
            # Preserve printed separators (&, comma, dash) for the calendar
            # grammar. The word-only fold turns "6 & 7" into "6 7".
            paragraph = official_date_fold(raw)
            dates = {(a,b) for _,_,a,b in current_visible_ranges(paragraph, start.year)}
            if dates != {(start, end)}:
                continue
            # A bounded, affirmative list of the current participating stages.
            # Fold used here strips punctuation; split the original sentence
            # first so an unrelated next sentence cannot donate a venue name.
            for sentence in re.split(r"[.!?;]", raw):
                match = re.search(r"\b(?:scènes|scenes|salles)\s+(?:de|du|des)\s+(.+)",
                                  sentence, re.I)
                if match:
                    stage_lists.append(" " + " ".join(fold(match[1]).split()) + " ")
        if not stage_lists:
            diagnostic["multivenue_postcode"] = "dated_stage_list_absent"
            return None
        found = {}
        matched_headings = 0
        usable_sections = 0
        # The already fetched signed event can itself carry the address
        # under a participating venue's own heading. Also check the bounded
        # access pages, so conflicting department evidence still vetoes.
        for link in [site] + official_access_links(html, site):
            try:
                access = html if link == site else fetch(link)
                if not isinstance(access, str) or not 0 < len(access) <= 650_000:
                    continue
                parser = VenueHeadings(same_event_page=(link == site))
                parser.feed(access)
                parser.close()
                for i, heading in enumerate(parser.headings):
                    name = " ".join(fold(heading).split())
                    if len(name.replace(" ", "")) < 6 or not any(
                            " " + name + " " in s for s in stage_lists):
                        continue
                    matched_headings += 1
                    begin = parser.heading_starts[i]
                    finish = (parser.heading_starts[i+1] if i+1 < len(parser.headings)
                              else len(parser.parts))
                    section = " ".join(" ".join(parser.parts[begin:finish]).split())
                    if not 0 < len(section) <= 2200:
                        continue
                    usable_sections += 1
                    city_pattern = r"[\W_]+".join(map(re.escape, fold(city).split()))
                    # Require an actual street address, followed closely by
                    # the exact printed postcode and commune. No phone number.
                    matches = re.findall(
                        r"\b\d{1,4}\s+(?:rue|avenue|boulevard|place|route|"
                        r"allee|chemin|impasse|quai|cours|passage)\b"
                        r"(?:\s+[a-z0-9]+){1,14}?\s+(\d{5})\s+"
                        + city_pattern + r"\b", fold(section))
                    for postal in matches:
                        dep = postal[:2]
                        if 1 <= int(dep) <= 95 and dep != "20":
                            found.setdefault(dep, link)
            except (OSError, ValueError, TypeError, UnicodeError, KeyError):
                continue
        diagnostic["multivenue_postcode"] = (
            "unique_named_venue_department" if len(found) == 1 else
            "conflicting_named_venue_departments" if len(found) > 1 else
            "named_venue_heading_absent" if not matched_headings else
            "named_venue_section_unusable" if not usable_sections else
            "named_venue_postcode_absent")
        return next(iter(found.items())) if len(found) == 1 else None
    except (OSError, ValueError, TypeError, UnicodeError, KeyError):
        diagnostic["multivenue_postcode"] = "parsing_failed"
        return None


def linkless_rendered_roster(raw, rendered, row, today):
    """A current visible root roster needs no navigation link.

    Only admit an exact single-edition roster, never prices or other fields.
    Raw contradiction and hidden or old rendered dates remain vetoes.
    """
    from grossesondes_official_html_edition import visible_official_edition
    from grossesondes_external_poster_review import linked_surface_status
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if start < date.fromisoformat(today) or end < start or start.year != end.year:
            return []
        if (not isinstance(rendered, str)
                or not 0 < len(rendered.encode("utf-8")) <= 650_000
                or not visible_official_edition(rendered, row["name"], start, end)
                or linked_surface_status(rendered, row) != "LINK_EXACT_DATES"
                or linked_surface_status(raw, row) == "LINK_EDITION_CONFLICT"):
            return []
        parsed = page(rendered, rendered=True)
        if explicit_statuses(parsed.blocks, row):
            return []
        main = [b for b in parsed.blocks if b["scope"] == "main"]
        return listed_artists(main) if main else []
    except (ValueError, TypeError, KeyError, UnicodeError):
        return []


def independently_read_posters(site, row, html, rendered, reader, budget, *, linked_html=(),
                               rate_limited_hosts=None, external_reader=None,
                               external_proofs=None):
    """Fresh bounded image reads from a current first-party page, not private OCR.

    Raw and rendered HTML may both contribute discovery but neither an image
    filename nor an OCR cache supplies field authority. Require exact page
    and poster edition evidence, no contradictory current dates, explicit
    high-confidence artist/pass labels and consistent image claims.
    """
    from grossesondes_official_html_edition import visible_official_edition
    from grossesondes_official_poster_ocr import structured_poster_candidates
    if rate_limited_hosts is not None and site in rate_limited_hosts:
        return [], None, []
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        raw_text = VisibleText()
        raw_text.feed(html)
        raw_text.close()
        raw_words = fold(" ".join(raw_text.parts))
        ranges = {(a, b) for _, _, a, b in current_visible_ranges(raw_words, start.year)}
        if ranges - {(start, end)} or OFFICIAL_CANCELLATION.search(raw_words):
            return [], None, []
    except (ValueError, TypeError, KeyError, UnicodeError):
        return [], None, []
    candidates = []
    # Only follow links independently extracted from the signed root by
    # linked_pages, and already fetched in this same Publisher run.
    allowed = set(linked_pages(site, page(html)))
    if isinstance(rendered, str):
        try:
            allowed.update(linked_pages(site, page(rendered, rendered=True)))
        except (ValueError, TypeError, UnicodeError):
            rendered = None
    surfaces = [(site, html), (site, rendered)]
    surfaces.extend((url, content) for url, content in linked_html
                    if url in allowed)
    for page_url, source in surfaces:
        if (not isinstance(source, str)
                or not 0 < len(source.encode("utf-8")) <= 650_000
                or not visible_official_edition(source, row["name"], start, end)):
            continue
        for url in current_official_poster_candidates(source, page_url, row):
            if url not in candidates:
                candidates.append(url)
    # External rasters are a strict fallback, not a competing source.
    # Require a fresh exact raw root and independently exact linked pages.
    # Never import the research cache or contextual-only image nominations.
    external_origins = {}
    if not candidates and external_reader is not None and budget[0] > 0:
        from grossesondes_external_poster_review import (
            candidates as external_candidates, exact_root_dates, linked_surface_status)
        if (visible_official_edition(html, row["name"], start, end)
                and exact_root_dates(page(html), row)
                and linked_surface_status(html, row) == "LINK_EXACT_DATES"):
            raw_allowed = set(linked_pages(site, page(html)))
            raw_surfaces = [(site, html)] + [
                (url, source) for url, source in linked_html
                if url != site and url in raw_allowed]
            for page_url, source in raw_surfaces:
                if (not isinstance(source, str)
                        or not 0 < len(source.encode("utf-8")) <= 650_000
                        or not visible_official_edition(source, row["name"], start, end)
                        or linked_surface_status(source, row) != "LINK_EXACT_DATES"):
                    continue
                for url in external_candidates(source, site, row):
                    external_origins.setdefault(url, set()).add(page_url)
            if len(external_origins) == 1:
                url = next(iter(external_origins))
                if (rate_limited_hosts is None
                        or urlsplit(url).hostname not in rate_limited_hosts):
                    candidates.append(url)
    rosters, offers, sources = [], [], []
    for url in candidates:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        # Never consult an intake cache or accept a private proposal.
        try:
            reading = (external_reader(url) if url in external_origins
                       else reader(site, url, cache={}))
        except OfficialHTTPStatusError as exc:
            reading = {"status": "rate_limited" if exc.status_code == 429 else "http_rejected"}
        except (OSError, ValueError, TypeError, UnicodeError):
            return [], None, []
        if not isinstance(reading, dict):
            return [], None, []
        if reading.get("status") == "rate_limited":
            if rate_limited_hosts is not None:
                rate_limited_hosts.add(site)
                if url in external_origins:
                    rate_limited_hosts.add(urlsplit(url).hostname)
            # Never publish earlier OCR fields from an interrupted check.
            return [], None, []
        if (not isinstance(reading.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", reading["sha256"])):
            continue
        typed = structured_poster_candidates(row, reading)
        names = typed["artists"]
        origin = sorted(external_origins[url])[0] if url in external_origins else url
        valid_names = bool(names and all(good_artist(n) for n in names))
        if valid_names:
            rosters.append((names, origin))
        if typed["passes"]:
            offers.append((typed["passes"], origin))
        if (url in external_origins and external_proofs is not None
                and (valid_names or typed["passes"])):
            external_proofs.append({
                "slug": row["slug"], "official_pages": sorted(external_origins[url]),
                "image_url": url, "sha256": reading["sha256"],
                "artists": valid_names, "passes": bool(typed["passes"]),
                "publication_authorized_by_ocr_alone": False,
            })
    names = []
    if rosters and all({key(n) for n in nameset} == {key(n) for n in rosters[0][0]}
                       for nameset, _ in rosters):
        names = rosters[0][0]
        sources.extend(url for _, url in rosters)
    summary = None
    if offers and all(value == offers[0][0] for value, _ in offers):
        price = "Tarifs annoncés — " + " ; ".join(
            f"Pass {n} jour{'s' if int(n) > 1 else ''} : {amount} €"
            for n, amount in sorted(offers[0][0].items(), key=lambda pair: int(pair[0]), reverse=True))
        if parse_announced_tariffs(price, row):
            summary = price
            sources.extend(url for _, url in offers)
    return names, summary, list(dict.fromkeys(sources))


def apply_independently_verified_updates(
        target, published, today, fetch=fetch_public_html, limit=MAX_HOSTS,
        tick=None, commune_resolver=verified_commune, browser_fetch=None,
        browser_sites=(), poster_reader=None, sitemap_reader=None,
        external_poster_reader=None, calendar_commune_resolver=verified_unique_current_commune):
    """Recheck signed artists/prices and exact first-party city proof.

    A commune marker is only an indicative administrative centre: no precise
    festival entrance is inferred from a former venue or an organizer footer.
    """
    result = deepcopy(target)
    positions = {r["slug"]: i for i, r in enumerate(result["festivals"])}
    report = {"checked_official_hosts": 0, "rechecked_pages": 0,
              "accepted": [], "accepted_changes": [], "unavailable": 0,
              "checked_official_sources": [], "unavailable_official_sources": [],
              "official_edition_diagnostics": [], "browser_recoveries": 0,
              "private_proposal_is_authority": False}
    report["browser_roots_checked"] = 0
    poster_budget = [MAX_PUBLISHER_POSTERS]
    report["fresh_external_poster_proofs"] = []
    ticket_location_budget = 2
    report["ticket_location_checks"] = 0
    ticket_roster_review_budget = 1
    report["ticket_roster_review"] = []
    report["signed_direct_ticket_review"] = []
    report["undated_ticket_calendar_review"] = []
    report["individual_artist_profile_review"] = []
    artist_profile_budget = 4
    rotation = signed_rotation(
        published, today, limit, tick, browser_sites=browser_sites,
        rotate_within_batch=poster_reader is not None or sitemap_reader is not None,
        prioritize_partial=True)
    # Reserve one of every three ticks for unknown-date editions in the
    # actual selected rotation. Coprime to the legacy even/odd vendor lane.
    # Preserve the total single-vendor budget and other ticks' behaviour.
    calendar_lane = (type(tick) is int and tick % 3 == 1 and any(
        row.get("status") == "Dates à venir"
        and row.get("startDate") is None and row.get("endDate") is None
        and not row.get("cancelled")
        for _, rows in rotation for row in rows))
    report["ticket_calendar_reserved_lane"] = calendar_lane
    # One of three slots reserves the existing vendor request for an
    # explicitly incomplete roster with a signed provider source. A bounded
    # round-robin order prevents a single host from consuming every slot.
    partial_sites = []
    from official_ticket_links import provider_for_host
    for site, rows in rotation:
        if any(partial_lineup_pending(row)
               and isinstance(row.get("source"), str)
               and row["source"] != site
               and isinstance(row.get("auditSources"), list)
               and row["source"] in row["auditSources"]
               and provider_for_host(urlsplit(row["source"]).hostname)
               for row in rows):
            partial_sites.append(site)
    # A full scan used to preempt every direct check whenever even one
    # partial linked bill existed. Reserve one morning per three-day cycle
    # for direct listings, without displacing the unknown-date slot.
    tagged = []
    if not calendar_lane and type(tick) is int and tick % 2 == 0:
        tagged = [(u, r, False) for u, r in signed_direct_ticket_targets(published, today)]
        tagged.extend((url, r, True) for r in published["festivals"]
                      if (url := direct_single_day_ticket_url(r, today)))
        tagged.sort(key=lambda item: (item[1]["startDate"], item[0], item[1]["slug"]))
    reserved_direct = bool(tagged) and tick % 6 == 0
    partial_lane = (not calendar_lane and not reserved_direct and bool(partial_sites)
                    and type(tick) is int and (tick % 3 == 2 or limit >= 48))
    report["direct_ticket_reserved_lane"] = reserved_direct
    report["partial_roster_priority_hosts"] = sum(
        any(partial_lineup_pending(row) for row in rows) for _, rows in rotation)
    report["partial_roster_ticket_lane"] = partial_lane
    if partial_lane:
        ordered = sorted(partial_sites)
        shift = (tick // 3) % len(ordered)
        order = ordered[shift:] + ordered[:shift]
        ranks = {site: i for i, site in enumerate(order)}
        rotation.sort(key=lambda pair: ranks.get(pair[0], len(order)))
    # Share the existing one-vendor budget. No extra network budget.
    if not partial_lane and tagged:
        # Count reserved slots, not all mornings. Stepping by three in a
        # three-item queue would otherwise keep selecting the same event.
        # Spare mornings visit the next two positions without extra requests.
        position = tick // 6 + (tick % 6) // 2
        site, row, partial = tagged[position % len(tagged)]
        ticket_roster_review_budget -= 1
        report["rechecked_pages"] += 1
        verdict, expected, cards = "DIRECT_TICKET_FETCH_FAILED", 0, 0
        changed_fields = []
        try:
            html = fetch(site)
            if partial:
                updates = direct_single_day_ticket_update(html, row, today, good_artist)
                pos = positions.get(row["slug"])
                if updates and pos is not None:
                    current = result["festivals"][pos]
                    # Never overwrite concurrent validated changes in a
                    # different lane; only update still-matching fields.
                    if all(current.get(k) == row.get(k) for k in updates):
                        result["festivals"][pos] = {**current, **updates}
                        result["generatedAt"] = today
                        changed_fields = sorted(updates)
                        report["accepted"].append(row["slug"])
                        report["accepted_changes"].append(
                            {"slug": row["slug"], "fields": changed_fields,
                             "artists_added": len(updates.get("lineup", row["lineup"])) - len(row["lineup"])})
                        verdict = "DIRECT_TICKET_FIELDS_RECHECKED"
                    else:
                        verdict = "DIRECT_TICKET_CONFLICT"
                else:
                    verdict = "DIRECT_TICKET_NO_VERIFIED_CHANGE"
            else:
                verdict, expected, cards = review_signed_direct_ticket(html, row, today)
        except OfficialHTTPStatusError as exc:
            if exc.status_code == 429:
                verdict = "DIRECT_TICKET_RATE_LIMITED"
        except (OSError, TimeoutError, ValueError, TypeError, UnicodeError, RecursionError):
            pass
        report["signed_direct_ticket_review"].append({
            "slug": row["slug"], "expected": expected, "cards": cards,
            "outcome": verdict, "publication_authorized": False,
            **({"verified_fields": changed_fields} if partial else {})})
    report["sitemap_checks"] = []
    poster_rate_limited_hosts = set()

    def needs_sitemap(rows):
        return any("bands" in row and row["bands"] in (None, 0) and not row.get("lineup")
                   and row.get("startDate") and row.get("endDate") for row in rows)

    # A large raw scan must not consume both sitemap slots before a linkless
    # Chromium root can be examined. Reserve one slot for each lane when
    # both have signed missing-roster candidates. Each lane keeps the
    # existing rotating order; no additional hosts or network budget.
    browser_candidates = {site for site, rows in rotation
                          if site in browser_sites and needs_sitemap(rows)}
    raw_candidates = {site for site, rows in rotation
                      if site not in browser_sites and needs_sitemap(rows)}
    split_sitemap_budget = bool(browser_candidates and raw_candidates)
    sitemap_budget = {"raw": 1, "browser": 1} if split_sitemap_budget else {"shared": 2}
    # A completely linkless rendered root has no navigable path at all.
    # On alternate half-day passes give these already signed origins a
    # priority turn within the existing browser lane. The other passes
    # preserve ordinary rotation. Do not change the raw slots, fetch more
    # network pages, or expand the two-site sitemap budget.
    report["sitemap_linkless_priority"] = []
    if (split_sitemap_budget and sitemap_reader is not None and browser_fetch is not None
            and type(tick) is int and tick % 2 == 1):
        cached_browser = {}
        original_browser_fetch = browser_fetch
        priority = set()
        for site, _ in rotation:
            if site not in browser_candidates:
                continue
            try:
                html = original_browser_fetch(site)
                if (not isinstance(html, str)
                        or not 0 < len(html.encode("utf-8")) <= 1_400_000):
                    continue
                cached_browser[site] = html
                if not page(html, rendered=True).links:
                    priority.add(site)
            except (OSError, TimeoutError, ValueError, TypeError, KeyError, UnicodeError):
                continue

        def cached_browser_fetch(url):
            if url in cached_browser:
                return cached_browser[url]
            return original_browser_fetch(url)

        browser_fetch = cached_browser_fetch
        if priority:
            # Stable partition only the missing-roster browser candidates.
            # Preserve all other positions and relative order within groups.
            slots = [i for i, (site, _) in enumerate(rotation)
                     if site in browser_candidates]
            reordered = sorted((rotation[i] for i in slots),
                               key=lambda pair: pair[0] not in priority)
            for i, pair in zip(slots, reordered):
                rotation[i] = pair
            report["sitemap_linkless_priority"] = [site for site, _ in reordered
                                                   if site in priority]
    for site, rows in rotation:
        if site in browser_sites:
            report["browser_roots_checked"] += 1
        report["checked_official_hosts"] += 1
        # These URLs are from the previously signed catalogue, never private
        # suggestions. A bounded diagnostics list makes real omissions auditable.
        report["checked_official_sources"].append(site)
        raw_root_available = False
        oversized_root_recovered = False
        raw_root_outcome = "OK"
        try:
            root_html = fetch(site)
            root = page(root_html)
            raw_root_available = True
            report["rechecked_pages"] += 1
        except (OSError, TimeoutError, ValueError, UnicodeError) as exc:
            raw_root_outcome = ("HTTP_" + str(exc.status_code)
                                if isinstance(exc, OfficialHTTPStatusError) else type(exc).__name__)
            # This callback comes ONLY from a separate no-secret job that
            # rendered a signed public officialSite. Never launch Chromium
            # inside the privileged Publisher itself. The HTML remains
            # untrusted and must still pass every edition/field validator.
            try:
                if isinstance(exc, OfficialHTTPStatusError) and exc.status_code == 429:
                    raise ValueError("Official origin rate limited")
                if browser_fetch is None:
                    raise ValueError("No isolated browser proof")
                root_html = browser_fetch(site)
                if (not isinstance(root_html, str)
                        or not 0 < len(root_html.encode("utf-8")) <= 1_400_000):
                    raise ValueError("Invalid browser HTML")
                root = page(root_html, rendered=True)
                report["rechecked_pages"] += 1
                report["browser_recoveries"] += 1
                oversized_root_recovered = isinstance(exc, OfficialHTMLSizeError)
            except (OSError, TimeoutError, ValueError, UnicodeError, TypeError,
                    KeyError):
                report["unavailable"] += 1
                # Do not log untrusted exception text, response HTML, or secrets.
                report["unavailable_official_sources"].append({
                    "url": site, "error_type": type(exc).__name__})
                # A verified 200 that exceeds the byte cap does not invalidate
                # an already signed primary box office. Recheck that exact
                # event independently, using the existing vendor budget.
                # No fallback for rate limits, DNS failures or other errors.
                if (raw_root_outcome == "OfficialHTMLSizeError"
                        and not calendar_lane and ticket_roster_review_budget
                        and (not partial_lane or site in partial_sites)):
                    for old in rows:
                        slug = old["slug"]
                        current = result["festivals"][positions[slug]]
                        ticket_url = existing_signed_partial_ticket_url(old)
                        if not ticket_url or current != old:
                            continue
                        ticket_roster_review_budget -= 1
                        report["rechecked_pages"] += 1
                        names = []
                        try:
                            names = counted_signed_ticket_roster(fetch(ticket_url), old, today)
                        except (OSError, TimeoutError, ValueError, TypeError,
                                UnicodeError, RecursionError):
                            pass
                        previous = {key(n) for n in old["lineup"]}
                        additions = [n for n in names if key(n) not in previous]
                        if additions:
                            current["lineup"] = old["lineup"] + additions
                            current["bands"] = len(current["lineup"])
                            current["lastVerified"] = today
                            report["accepted"].append(slug)
                            report["accepted_changes"].append({
                                "slug": slug, "fields": ["lineup", "bands", "lastVerified"],
                                "artists_added": len(additions)})
                        report["ticket_roster_review"].append({
                            "slug": slug, "expected": len(names), "cards": len(names),
                            "outcome": ("SIGNED_COUNTED_ROSTER_OVERSIZED_ROOT" if additions
                                        else "SIGNED_ROSTER_UNPROVEN"),
                            "publication_authorized": bool(additions)})
                        break
                continue
        pages = [(site, root)]
        # Store only independently fetched, safely linked first-party HTML;
        # a future date may appear in official news rather than on the home.
        html_pages = [(site, root_html)]
        # Retain the validated full document (not the synthetic scope views).
        # Never send an admitted isolated DOM back through the raw HTTPS cap.
        full_documents = [root]
        # On a current-edition homepage, old news cards may be nested in
        # <article> while the live ticket categories are in <main>. Inspect
        # both as separate first-party content scopes, not one mixed roster.
        main_only = Page()
        main_only.blocks = [b for b in root.blocks if b["scope"] == "main"]
        if main_only.blocks:
            pages.append((site, main_only))
        # The current-edition H1 logo can be outside <main>, while old news
        # teasers are <article> inside it. The article-first selection then
        # hides the official 2027 heading and the live ticket categories.
        # Recompose visible non-article blocks of the SAME signed homepage.
        current_home = Page()
        current_home.blocks = [
            dict(b, scope="main") for b in root.blocks
            if b["scope"] != "article"
        ]
        if current_home.blocks:
            pages.append((site, current_home))
        selected_links = linked_pages(site, root, prefer_programme=True)
        linkless_rendered = None
        # An HTTP 200 can be only the JavaScript shell. Reuse the current
        # secretless browser evidence for a signed origin when the raw root
        # exposes no relevant links. Keep raw evidence for contradiction
        # checks and never manufacture a programme URL.
        if (raw_root_available and not selected_links and browser_fetch is not None
                and site in browser_sites):
            try:
                rendered_root = browser_fetch(site)
                rendered_doc = page(rendered_root, rendered=True)
                rendered_links = linked_pages(site, rendered_doc, prefer_programme=True)
                if rendered_links:
                    selected_links = rendered_links
                    pages.append((site, rendered_doc))
                    html_pages.append((site, rendered_root))
                    full_documents.append(rendered_doc)
                    report["browser_recoveries"] += 1
                    report["rechecked_pages"] += 1
                elif len(rows) == 1 and rendered_root != root_html:
                    # Keep linkless DOM separately: only the strict roster
                    # fallback below can consume it, not general fields.
                    linkless_rendered = rendered_root
            except (OSError, TimeoutError, ValueError, UnicodeError, TypeError, KeyError):
                pass
        linked_fetch_errors = []
        for link in selected_links:
            try:
                try:
                    linked_html = fetch(link)
                    linked_doc = page(linked_html)
                except (OSError, TimeoutError, ValueError, UnicodeError) as exc:
                    if isinstance(exc, OfficialHTTPStatusError) and exc.status_code == 429:
                        poster_rate_limited_hosts.add(site)
                        linked_fetch_errors.append({"url": link, "error": "HTTP_429"})
                        break
                    if browser_fetch is None:
                        raise
                    # Only same-origin links proven by the parsed home DOM;
                    # the loader separately checks their exact provenance.
                    linked_html = browser_fetch(link)
                    linked_doc = page(linked_html, rendered=True)
                pages.append((link, linked_doc))
                html_pages.append((link, linked_html))
                full_documents.append(linked_doc)
                report["rechecked_pages"] += 1
            except (OSError, TimeoutError, ValueError, UnicodeError, TypeError) as exc:
                linked_fetch_errors.append({"url": link, "error": type(exc).__name__})
                continue
        # A sitemap is discovery only. Fetch its programme pages independently
        # through the usual pinned HTTPS transport, not through private leads.
        # An access, ticket or announcement link must not starve programme
        # discovery. Preserve the same bounded budget and avoid a second
        # search when a dedicated programme route is already selected.
        from official_programme_sitemap import PROGRAMME
        has_programme_route = any(PROGRAMME.search(urlsplit(link).path)
                                  for link in selected_links)
        sitemap_pages = []
        sitemap_lane = ("browser" if site in browser_sites else "raw") if split_sitemap_budget else "shared"
        if (sitemap_reader is not None and (raw_root_available or oversized_root_recovered)
                and not has_programme_route
                and site not in poster_rate_limited_hosts and sitemap_budget[sitemap_lane] > 0
                and needs_sitemap(rows)):
            from official_programme_sitemap import discover_programme_urls
            sitemap_budget[sitemap_lane] -= 1
            discovery_diagnostic = {}
            # Alternate the fixed root XML with an explicitly declared
            # robots.txt sitemap only for the otherwise linkless oversized
            # browser lane. Both paths keep two total discovery reads.
            robots_first = (oversized_root_recovered
                            and site in report["sitemap_linkless_priority"]
                            and type(tick) is int and (tick // 2) % 2 == 1)
            # This lane runs only on ticks congruent to 3 modulo 4.
            # Advance by one per eligible pass to cover even-sized lists too.
            discovery_tick = tick // 4 if robots_first else date.fromisoformat(today).toordinal()
            urls = discover_programme_urls(site, fetch=sitemap_reader,
                                           tick=discovery_tick,
                                           diagnostic=discovery_diagnostic,
                                           robots_first=robots_first)
            # A successful robots read without a nominated sitemap leaves
            # one discovery request. Reuse a signed historical audit URL,
            # not an inferred route or an unsigned private suggestion.
            if (robots_first and not urls and
                    discovery_diagnostic.get("outcome") == "ROBOTS_NO_ELIGIBLE_SITEMAP"):
                audit_url = signed_historical_programme_audit(site, rows, today, tick)
                if audit_url:
                    discovery_diagnostic.update(audit_reads=1,
                                                audit_outcome="AUDIT_UNAVAILABLE")
                    try:
                        audit_html = fetch(audit_url)
                        urls = historical_programme_links(audit_url, audit_html)
                        report["rechecked_pages"] += 1
                        # This page supplies navigation only, never field claims.
                        discovery_diagnostic["audit_outcome"] = (
                            "AUDIT_ROUTES_FOUND" if urls else "AUDIT_NO_ROUTES")
                    except OfficialHTTPStatusError as exc:
                        if exc.status_code == 429:
                            poster_rate_limited_hosts.add(site)
                            discovery_diagnostic["audit_outcome"] = "AUDIT_RATE_LIMITED"
                    except (OSError, TimeoutError, ValueError, UnicodeError, TypeError):
                        pass
            diagnostic = {"official_site": site, "programme_urls": len(urls),
                          "pages_fetched": 0, "rosters_qualified": 0,
                          "budget_lane": sitemap_lane,
                          "programme_fetch_errors": [],
                          "discovery": discovery_diagnostic}
            report["sitemap_checks"].append(diagnostic)
            for url in urls:
                try:
                    html = fetch(url)
                    parsed = page(html)
                    sitemap_pages.append((url, html, parsed))
                    diagnostic["pages_fetched"] += 1
                    report["rechecked_pages"] += 1
                except OfficialHTMLSizeError:
                    diagnostic["programme_fetch_errors"].append("OfficialHTMLSizeError")
                    # Only after independent live navigation reproof, and
                    # only for the oversized historical programme path.
                    if (browser_fetch is not None and oversized_root_recovered
                            and discovery_diagnostic.get("audit_outcome") == "AUDIT_ROUTES_FOUND"):
                        try:
                            html = browser_fetch(url)
                            parsed = page(html, rendered=True)
                            sitemap_pages.append((url, html, parsed))
                            diagnostic["pages_fetched"] += 1
                            diagnostic["programme_browser_recoveries"] = (
                                diagnostic.get("programme_browser_recoveries", 0) + 1)
                            report["rechecked_pages"] += 1
                            report["browser_recoveries"] += 1
                        except (OSError, TimeoutError, ValueError, TypeError, KeyError, UnicodeError):
                            pass
                except OfficialHTTPStatusError as exc:
                    diagnostic["programme_fetch_errors"].append("HTTP_" + str(exc.status_code))
                    if exc.status_code == 429:
                        poster_rate_limited_hosts.add(site)
                        sitemap_pages.clear()
                        break
                except (OSError, TimeoutError, ValueError, UnicodeError, TypeError) as exc:
                    # No discovered address or exception text enters the log.
                    diagnostic["programme_fetch_errors"].append(type(exc).__name__)
                    continue
        for old in rows:
            slug = old["slug"]
            new = result["festivals"][positions[slug]]
            # An independently staged ticket-availability update is not a
            # competing date/lineup/price edit. Permit the OFFICIAL scanner
            # to enrich its signed edition in the SAME run; all earlier stage
            # changes are separately validated by safe_target before this
            # second, independently sourced delta is admitted.
            prior_fields = {f for f in set(old) | set(new)
                            if (f in old) != (f in new)
                            or old.get(f) != new.get(f)}
            if prior_fields - {"ticketAvailability"}:
                if len(report["official_edition_diagnostics"]) < 75:
                    report["official_edition_diagnostics"].append({
                        "slug": slug, "official_site": site,
                        "reason": "different_from_current_signed_edition"})
                continue
            before_official = deepcopy(new)
            # An explicit edition status is independent of the normal
            # edition matcher, which correctly refuses cancelled editions.
            # Conflicting first-party statements are held, never guessed.
            status_sources = {}
            for url, doc in pages:
                for status in explicit_statuses(doc.blocks, old):
                    status_sources.setdefault(status, set()).add(url)
            if status_sources.keys() & {CANCELLED, POSTPONED}:
                if len(status_sources) != 1:
                    continue
                status = next(iter(status_sources))
                updated = apply_status(new, status)
                if updated is None:
                    continue
                previous = old.get("auditSources")
                previous = list(previous) if isinstance(previous, list) else []
                used = previous + sorted(status_sources[status] - set(previous))
                if len(used) > 20:
                    continue
                updated["auditSources"] = used
                updated["lastVerified"] = today
                result["festivals"][positions[slug]] = updated
                report["accepted"].append(slug)
                report["accepted_changes"].append({
                    "slug": slug, "fields": sorted(k for k in set(new) | set(updated)
                        if (k in new) != (k in updated) or new.get(k) != updated.get(k)),
                    "artists_added": 0})
                continue
            # A later stale artist/ticket page cannot resurrect a closed
            # edition. Reinstatement and newly confirmed dates need their
            # own explicitly verified transition.
            if old.get("cancelled") is True or old.get("status") in (CANCELLED, POSTPONED):
                continue
            root_ok = (home_matches_edition(root, old, today)
                       or matches_edition(current_home, old, today,
                                          root_ok=False))
            claims, prices, sources = [], {}, []
            biography_diagnostic = {"outcome": "NOT_ATTEMPTED"}
            linked_biography_diagnostics = []
            for url, doc in pages:
                if not matches_edition(doc, old, today, root_ok=root_ok):
                    continue
                names = listed_artists(doc.relevant())
                offers = advertised_passes(doc.relevant())
                if names or offers:
                    claims += names
                    prices.update(offers)
                    sources.append(url)
            # A page can explicitly separate winter and summer rosters.
            # This additional route independently binds the list to the
            # exact signed edition rather than accepting brand/year alone.
            for (url, html), parsed_doc in zip(html_pages, full_documents, strict=True):
                seasonal_names = season_scoped_first_names(
                    parsed_doc, html, old, today)
                if seasonal_names:
                    claims.extend(seasonal_names)
                    sources.append(url)
                daily_names = daily_programme_artists(parsed_doc, html, old, today)
                if daily_names:
                    claims.extend(daily_names)
                    sources.append(url)
                ticket_names = reviewed_ticket_daily_artists(url, html, old, today)
                if ticket_names:
                    claims.extend(ticket_names)
                    sources.append(url)
                grid_names = linked_artist_grid(url, html, old, today)
                if grid_names:
                    claims.extend(grid_names)
                    sources.append(url)
                if url != site and raw_root_available and url in selected_links:
                    linked_diagnostic = {}
                    linked_names = linked_year_labelled_biographies(
                        url, html, old, today, root=root, root_ok=root_ok,
                        diagnostic=linked_diagnostic)
                    linked_biography_diagnostics.append(linked_diagnostic)
                    if linked_names:
                        claims.extend(linked_names)
                        sources.extend((site, url))
                # Reuse the already fetched signed homepage. No additional
                # requests, no private proposal or external listening proof.
                if url == site and raw_root_available:
                    card_names = current_visible_artist_card_roster(html, old, today)
                    if card_names:
                        claims.extend(card_names)
                        sources.append(url)
                    bio_names = counted_biography_roster(
                        html, old, today, good_artist, diagnostic=biography_diagnostic)
                    if bio_names:
                        claims.extend(bio_names)
                        sources.append(url)
            # Bounded first-party profile admission. Each new name needs a
            # fresh individual proof in this run. Preserve all signed names;
            # on later cycles spend the budget only on still-unknown artists.
            signed_names = old.get("lineup")
            roster_compatible = (
                (signed_names is None and old.get("bands") is None)
                or (isinstance(signed_names, list)
                    and all(isinstance(n, str) for n in signed_names)
                    and type(old.get("bands")) is int
                    and old["bands"] == len(signed_names)))
            if (not claims and roster_compatible and artist_profile_budget
                    and site not in poster_rate_limited_hosts
                    and old.get("startDate") and old.get("endDate")):
                intervals = artist_profile_calendar_intervals(html_pages, old, today)
                candidates = {}
                signed_keys = {key(n) for n in (signed_names or [])}
                for url, html in html_pages:
                    for target, name in individual_artist_profile_candidates(url, html, old):
                        candidates.setdefault(target, (name, url))
                remaining = {target: (name, programme_url)
                             for target, (name, programme_url) in candidates.items()
                             if key(name) not in signed_keys}
                if intervals and remaining:
                    ordered = sorted(remaining)
                    offset = (tick if type(tick) is int else date.fromisoformat(today).toordinal())
                    offset = (offset * 4) % len(ordered)
                    ordered = ordered[offset:] + ordered[:offset]
                    proven, checks, admitted = [], [], []
                    for target in ordered[:artist_profile_budget]:
                        artist_profile_budget -= 1
                        report["rechecked_pages"] += 1
                        name, programme_url = remaining[target]
                        outcome = "PROFILE_UNPROVEN"
                        try:
                            if individual_artist_profile_proof(
                                    fetch(target), name, old, intervals):
                                proven.append({"name": name, "source": target})
                                outcome = "PROFILE_PROVEN"
                        except OfficialHTTPStatusError as exc:
                            outcome = "HTTP_" + str(exc.status_code)
                            if exc.status_code == 429:
                                poster_rate_limited_hosts.add(site)
                                proven.clear()
                        except (OSError, TimeoutError, ValueError, UnicodeError,
                                TypeError, KeyError, RecursionError):
                            outcome = "PROFILE_FETCH_FAILED"
                        checks.append({"name": name, "source": target, "outcome": outcome})
                        if site in poster_rate_limited_hosts:
                            break
                    # Keep the actual individual proof and programme link
                    # in the bounded audit list. A global warm-up interval
                    # additionally needs the fresh first-party split source.
                    parent = {"name": re.sub(r"\s+20[2-4]\d$", "", old["name"])}
                    year = date.fromisoformat(old["startDate"]).year
                    split_sources = [url for url, html in html_pages
                                     if explicitly_split_warmup_dates(html, parent, year)]
                    previous = old.get("auditSources")
                    audit = {u for u in previous if isinstance(u, str)} if isinstance(previous, list) else set()
                    for proof in proven:
                        name, target = proof["name"], proof["source"]
                        required = [remaining[target][1], target, *split_sources]
                        if key(name) in signed_keys or len(audit | set(sources) | set(required)) > 20:
                            continue
                        claims.append(name)
                        sources.extend(required)
                        admitted.append(name)
                        signed_keys.add(key(name))
                        audit.update(required)
                    report["individual_artist_profile_review"].append({
                        "slug": slug, "candidates": len(candidates),
                        "already_signed": len(candidates) - len(remaining),
                        "attempted": len(checks), "checks": checks,
                        "unattempted": len(remaining) - len(checks),
                        "proven": proven, "admitted": admitted,
                        "publication_authorized": bool(admitted),
                    })
            if (sitemap_pages and "bands" in old and old["bands"] in (None, 0)
                    and not old.get("lineup")):
                # Sitemap-discovered pages may prove only an artist roster.
                # Never let them change prices, dates, status or geo fields.
                # A conflicting status or two different full grids vetoes
                # the fallback, rather than merging different programmes.
                if not any(explicit_statuses(parsed.blocks, old)
                           for _, _, parsed in sitemap_pages):
                    grids = [(url, linked_artist_grid(url, html, old, today))
                             for url, html, _ in sitemap_pages]
                    grids = [(url, names) for url, names in grids if names]
                    if grids and len({frozenset(key(n) for n in names)
                                      for _, names in grids}) == 1:
                        claims.extend(grids[0][1])
                        sources.extend(url for url, _ in grids)
                        diagnostic["rosters_qualified"] += 1
            if (not claims and linkless_rendered is not None
                    and "bands" in old and old["bands"] in (None, 0)
                    and not old.get("lineup") and site not in poster_rate_limited_hosts):
                names = linkless_rendered_roster(root_html, linkless_rendered, old, today)
                if names:
                    claims.extend(names)
                    sources.append(site)
                    report["browser_recoveries"] += 1
                    report["rechecked_pages"] += 1
            # Separate complete, explicitly labelled price tiers from the
            # legacy one-price-per-duration parser. Do not reconcile conflicting
            # page snapshots or replace an unrelated existing price summary.
            seasonal_offers, seasonal_sources = {}, []
            seasonal_conflict = False
            for url, html in html_pages:
                offers = seasonal_ticket_card_offers(html, old, today)
                if not offers:
                    continue
                if any(k in seasonal_offers and seasonal_offers[k] != v
                       for k, v in offers.items()):
                    seasonal_conflict = True
                seasonal_offers.update(offers)
                seasonal_sources.append(url)
            # A successful raw HTTPS response can still contain only the
            # site's loading placeholder for dynamic ticket availability.
            # Read the isolated same-root browser evidence in that case only,
            # not as a way to override a contradictory concrete raw status.
            rendered_ticket_offers = False
            raw_visible = VisibleText()
            raw_visible.feed(root_html)
            raw_visible.close()
            raw_words = fold(" ".join(raw_visible.parts))
            if (not seasonal_offers and not seasonal_conflict and not prices
                    and (old.get("price") is None or
                         parsed_seasonal_ticket_summary(old.get("price")))
                    and browser_fetch is not None and site in browser_sites
                    and exact_edition_city(root_html, old)
                    and re.search(r"\bdisponibilite actualisation\b", raw_words)
                    and not re.search(
                        r"\bdisponibilite (?:disponible|epuise|complet|sold out)\b",
                        raw_words)):
                try:
                    rendered = browser_fetch(site)
                    if (not isinstance(rendered, str)
                            or not 0 < len(rendered.encode("utf-8")) <= 650_000):
                        raise ValueError("Invalid rendered ticket evidence")
                    if rendered != root_html:
                        offers = seasonal_ticket_card_offers(rendered, old, today)
                        if offers:
                            seasonal_offers = offers
                            seasonal_sources.append(site)
                            rendered_ticket_offers = True
                except (OSError, TimeoutError, ValueError, UnicodeError, TypeError, KeyError):
                    pass
            tier_summary = (seasonal_ticket_summary(seasonal_offers)
                            if not seasonal_conflict else None)
            poster_names, poster_price, poster_sources = [], None, []
            if (poster_reader is not None and poster_budget[0] > 0
                    and raw_root_available
                    and (not claims or old.get("price") is None)
                    and isinstance(old.get("startDate"), str)
                    and isinstance(old.get("endDate"), str)):
                rendered = None
                if browser_fetch is not None and site in browser_sites:
                    try:
                        rendered = browser_fetch(site)
                    except (OSError, TimeoutError, ValueError, UnicodeError, TypeError, KeyError):
                        pass
                poster_names, poster_price, poster_sources = independently_read_posters(
                    site, old, root_html, rendered, poster_reader, poster_budget,
                    linked_html=html_pages[1:], rate_limited_hosts=poster_rate_limited_hosts,
                    external_reader=external_poster_reader,
                    external_proofs=report["fresh_external_poster_proofs"])
                # Existing verified HTML roster takes precedence; never merge
                # conflicting snapshots or displace its explicit billing.
                if poster_names and not claims:
                    claims.extend(poster_names)
                    sources.extend(poster_sources)
            # Review-only: prove the new cross-origin roster contract on
            # live public bytes before enabling any publication. At most one
            # additional vendor fetch per pass, never a guessed URL.
            if (not calendar_lane and not claims and raw_root_available and ticket_roster_review_budget
                    and old.get("bands") in (None, 0) and not old.get("lineup")
                    and site not in poster_rate_limited_hosts):
                review = ticket_roster_review_target(root_html, old, today)
                if review:
                    vendor_url, expected = review
                    ticket_roster_review_budget -= 1
                    report["rechecked_pages"] += 1
                    verdict, cards = "VENDOR_FETCH_FAILED", 0
                    try:
                        verdict, cards = review_ticket_roster(
                            fetch(vendor_url), vendor_url, old, today, expected)
                    except OfficialHTTPStatusError as exc:
                        if exc.status_code == 429:
                            poster_rate_limited_hosts.add(site)
                            verdict = "VENDOR_RATE_LIMITED"
                    except (OSError, TimeoutError, ValueError, TypeError, UnicodeError, RecursionError):
                        pass
                    report["ticket_roster_review"].append({
                        "slug": slug, "expected": expected, "cards": cards,
                        "outcome": verdict, "publication_authorized": False})
            # Existing partial lineups deserve the same bounded vendor check
            # as empty lineups. The linked, signed source is independently
            # fetched here; private observations are not publication proof.
            current_keys = {key(n) for n in (old.get("lineup") or [])
                            if isinstance(n, str)}
            if (not calendar_lane and ticket_roster_review_budget
                    and (raw_root_available or oversized_root_recovered)
                    and not any(key(n) not in current_keys for n in claims)
                    and not status_sources
                    and site not in poster_rate_limited_hosts
                    and (not partial_lane or site in partial_sites)):
                ticket_url = linked_signed_ticket_roster_url(root, old)
                if not ticket_url and oversized_root_recovered:
                    ticket_url = existing_signed_partial_ticket_url(old)
                # A signed organizer-specific ticket URL can carry a newer
                # edition than its stale homepage. The provider path and
                # exact current-edition paragraph are independently checked.
                if not ticket_url and partial_lineup_pending(old):
                    ticket_url = signed_daily_ticket_url(old)
                if ticket_url:
                    ticket_roster_review_budget -= 1
                    report["rechecked_pages"] += 1
                    names = []
                    roster_kind = "SIGNED_COUNTED_ROSTER"
                    ticket_diagnostic = {"fetch": "NOT_ATTEMPTED", "daily": {}}
                    try:
                        ticket_html = fetch(ticket_url)
                        ticket_diagnostic["fetch"] = "OK"
                        names = counted_signed_ticket_roster(ticket_html, old, today)
                        if not names and signed_daily_ticket_url(old) == ticket_url:
                            names = signed_daily_ticket_roster(
                                ticket_html, old, today, good_artist,
                                diagnostic=ticket_diagnostic["daily"])
                            roster_kind = "SIGNED_DAILY_ROSTER"
                    except OfficialHTMLSizeError:
                        ticket_diagnostic["fetch"] = "HTML_SIZE_LIMIT"
                    except OfficialHTTPStatusError as exc:
                        ticket_diagnostic["fetch"] = "HTTP_" + str(exc.status_code)
                    except (OSError, TimeoutError, ValueError, TypeError,
                            UnicodeError, RecursionError) as exc:
                        ticket_diagnostic["fetch"] = type(exc).__name__
                    if names and not {key(n) for n in claims} <= {key(n) for n in names}:
                        names = []
                        ticket_diagnostic["outcome"] = "CONFLICT_WITH_OTHER_OFFICIAL_CLAIMS"
                    if names:
                        claims.extend(names)
                        sources.extend([site, ticket_url])
                    report["ticket_roster_review"].append({
                        "slug": slug, "expected": len(names), "cards": len(names),
                        "outcome": roster_kind if names else "SIGNED_ROSTER_UNPROVEN",
                        "diagnostic": ticket_diagnostic,
                        "publication_authorized": bool(names)})
            current_lineup = old.get("lineup")
            current_lineup = current_lineup if isinstance(current_lineup, list) else []
            cleaned_lineup = verified_artist_alias_cleanup(current_lineup, claims)
            new_names, seen = [], {
                key(n) for n in current_lineup if isinstance(n, str)
            }
            for n in claims:
                # A long artist billing is the same solo act only for an
                # explicit "celebrating the songs of" performance qualifier.
                equivalent = (key(n) in seen or
                              any(fold(n).startswith(fold(old_name) +
                                      " celebrating the songs of ")
                                  for old_name in current_lineup
                                  if isinstance(old_name, str)))
                if not equivalent:
                    seen.add(key(n))
                    new_names.append(n)
            fields = []
            if ((new_names or cleaned_lineup != current_lineup)
                    and (old.get("lineup") is None or isinstance(old.get("lineup"), list))
                    and (old.get("bands") is None or
                         (isinstance(old.get("lineup"), list)
                          and type(old.get("bands")) is int
                          and old["bands"] == len(current_lineup)))):
                new["lineup"] = cleaned_lineup + new_names
                new["bands"] = len(new["lineup"])
                fields.extend(("lineup", "bands"))
                fresh_roster_note = municipal_lineup_note(new)
                if fresh_roster_note != new.get("notes"):
                    new["notes"] = fresh_roster_note
                    fields.append("notes")
            dated_grids = {}
            for url, html in html_pages:
                summary = dated_ticket_table_summary(html, old, today)
                if summary:
                    dated_grids[url] = summary
            old_grid = parse_dated_ticket_summary(old.get("price"))
            grid_values = set(dated_grids.values())
            if len(grid_values) == 1 and not seasonal_offers and not prices:
                grid = next(iter(grid_values))
                parsed_grid = parse_dated_ticket_summary(grid)
                if (parsed_grid and grid != old.get("price")
                        and (old.get("price") is None or
                             (old_grid and set(old_grid[1]) <= set(parsed_grid[1])))):
                    new["price"] = grid
                    fields.append("price")
                    sources.extend(dated_grids)
            previous_tiers = parsed_seasonal_ticket_summary(old.get("price"))
            previous_announced = parse_announced_tariffs(old.get("price"), old)
            announced = {}
            for url, html in html_pages:
                summary = (reviewed_category_tariffs(url, html, old, today)
                           or announced_tariffs(html, old, today, exact_edition_city))
                if summary:
                    announced[url] = summary
            if (len(set(announced.values())) == 1 and not prices
                    and not seasonal_offers and not seasonal_conflict and not dated_grids):
                summary = next(iter(announced.values()))
                parsed = parse_announced_tariffs(summary, old)
                if (parsed and summary != old.get("price")
                        and (old.get("price") is None or
                             (previous_announced and set(previous_announced[0]) <= set(parsed[0])
                              and previous_announced[1] in (None, parsed[1])))):
                    new["price"] = summary
                    fields.append("price")
                    sources.extend(announced)

            # A yearless first-party ticket page can quote the exact main
            # pass only when the independently fetched current calendar
            # proves the main festival and its separately priced warm-up.
            if (old.get("price") is None and new.get("price") is None
                    and not prices and not seasonal_offers and not seasonal_conflict
                    and not dated_grids and not announced and raw_root_available):
                intervals = artist_profile_calendar_intervals(html_pages, old, today)
                if len(intervals) == 2:
                    year = date.fromisoformat(old["startDate"]).year
                    parent = {"name": re.sub(r"\s+20[2-4]\d$", "", old["name"])}
                    split_sources = [url for url, html in html_pages
                                     if explicitly_split_warmup_dates(html, parent, year)]
                    ticket_summaries = {}
                    for url, html in html_pages:
                        if (url != site and urlsplit(url).hostname == urlsplit(site).hostname
                                and re.search(r"/(?:billetterie|tickets|ticketing)/?$",
                                              urlsplit(url).path, re.I)):
                            summary = linked_split_calendar_tariffs(html, old, today)
                            if summary and parse_announced_tariffs(summary, old):
                                ticket_summaries[url] = summary
                    previous = old.get("auditSources") or []
                    if (split_sources and len(set(ticket_summaries.values())) == 1
                            and len(set(previous) | set(sources) | set(split_sources)
                                    | set(ticket_summaries)) <= 20):
                        new["price"] = next(iter(ticket_summaries.values()))
                        fields.append("price")
                        sources.extend(split_sources)
                        sources.extend(ticket_summaries)

            if prices and not seasonal_offers and not previous_tiers and not old_grid and not dated_grids and not previous_announced and not announced:
                summary = " ; ".join(
                    f"Pass {n} jour{'s' if n > 1 else ''} : {prices[n]}"
                    for n in sorted(prices, reverse=True))
                summary += " — billetterie officielle ouverte"
                old_price = old.get("price")
                if ((old_price is None or
                     (isinstance(old_price, str) and any(
                         f"pass {n} jour" in fold(old_price) for n in prices))) and
                        old_price != summary):
                    new["price"] = summary
                    fields.append("price")
            if (tier_summary is not None and tier_summary != old.get("price")
                    and (old.get("price") is None or
                         (previous_tiers and set(previous_tiers) <= set(seasonal_offers)))
                    and not prices and not dated_grids):
                new["price"] = tier_summary
                fields.append("price")
                sources.extend(seasonal_sources)
            # An advertised poster amount is not evidence of sale availability.
            # Only fill a missing price when no current HTML price route exists.
            if (poster_price and old.get("price") is None and new.get("price") is None
                    and not prices and not seasonal_offers and not seasonal_conflict
                    and not dated_grids and not announced):
                new["price"] = poster_price
                fields.append("price")
                sources.extend(poster_sources)
            commune_diagnostic = "not_eligible"
            ticket_location_diagnostic = {"outcome": "NOT_ATTEMPTED"}
            municipal_diagnostic = {}
            # The signed current-edition title may explicitly name the town.
            # Publisher re-fetches the site itself, then independently resolves
            # that exact commune through the fixed government geocoding API.
            # Neither private leads nor a previously used venue are authority.
            if (old.get("lat") is None and old.get("lon") is None
                    and old.get("showOnMap") is not True
                    and old.get("futureVenueConfirmed") is not True
                    and old.get("geoVerification") is None
                    and old.get("geoPrecision") is None):
                # A title with signed brand, EXACT dates and one town is its
                # own first-party edition proof. The site's news teaser may
                # omit the year, so root_ok cannot be an additional gate.
                # A current edition's town may be proved only by a
                # same-host linked official ticket/news page. Reject any
                # disagreement between independently parsed current-year
                # claims; do not borrow last year's venue or winter dates.
                claims_city = []
                # A reviewed current-edition announcement is an eligible
                # first-party route even when hosted by its own box office.
                # A supplementary event address page is fixed by the reviewed
                # registry, not selected from private state or arbitrary links.
                if raw_root_available and reviewed_venue_route(old):
                    def read_reviewed_location(url):
                        report["rechecked_pages"] += 1
                        return fetch(url)
                    try:
                        reviewed_claim = reviewed_current_city(old, root_html, read_reviewed_location)
                    except (OSError, TimeoutError, ValueError, UnicodeError, TypeError):
                        reviewed_claim = None
                    if reviewed_claim:
                        claims_city.append(reviewed_claim)
                for linked_url, html in html_pages:
                    claim = exact_edition_city(html, old)
                    if claim is None and linked_url == site:
                        claim = signed_municipal_venue_city(
                            html, old, today, fetch, diagnostic=municipal_diagnostic)
                    if claim is None and linked_url != site:
                        city = current_official_ticket_city(html, old)
                        if city:
                            claim = {"slug": slug, "city": city, "source": site}
                    if claim is None and linked_url != site and root_ok:
                        access = current_official_access_city(root_html, html, old, today)
                        if access:
                            city, postcode = access
                            claim = {"slug": slug, "city": city, "source": site,
                                     "venue_source": linked_url, "access_postcode": postcode}
                    if claim is not None:
                        claims_city.append(claim)
                # Postal access evidence is an independent current-edition
                # claim. Do not ignore disagreements with other city routes.
                postal_access_diagnostics = []
                calendar_diagnostic = {}
                if artist_profile_calendar_intervals(
                        html_pages, old, today, diagnostic=calendar_diagnostic):
                    for linked_url, html in html_pages:
                        access_diagnostic = {}
                        postal_claim = current_edition_postal_access(
                            html, old, today, diagnostic=access_diagnostic)
                        postal_access_diagnostics.append(access_diagnostic)
                        if postal_claim:
                            city, postal = postal_claim
                            claims_city.append({
                                "slug": slug, "city": city, "source": site,
                                "venue_source": linked_url, "access_postcode": postal})
                else:
                    postal_access_diagnostics.append({"outcome": "CALENDAR_GATE_REJECTED",
                                                      **calendar_diagnostic})
                municipal_diagnostic["postal_access"] = postal_access_diagnostics
                # Reuse the exact direct-edition contract for published
                # festivals, including daily programmes + official ticket
                # pages. Only this run's already fetched, same-origin pages
                # may supply proof; never trust the signed city alone.
                from grossesondes_first_party_direct_edition import (
                    PUBLISHED_CONFIDENCE as DIRECT_CONFIDENCE,
                    verify_first_party_claims,
                )
                if old.get("sourceConfidence") == DIRECT_CONFIDENCE:
                    fetched_pages = dict(html_pages)
                    def same_run_page(url):
                        if url not in fetched_pages:
                            raise OSError("No current official page in bounded batch")
                        return fetched_pages[url]
                    direct = verify_first_party_claims(
                        site, old["name"], today, fetch=same_run_page)
                    if (direct and tuple(direct[0]) ==
                            (old.get("startDate"), old.get("endDate"))
                            and direct[1]):
                        claims_city.append({"slug": slug, "city": direct[1],
                                            "source": site})
                # Only independently fetched raw first-party evidence can
                # authorize an exact structured offer link. Keep browser-only
                # markup, private leads and generic vendor anchors excluded.
                if (not claims_city and raw_root_available and ticket_location_budget > 0
                        and old.get("startDate") and old.get("endDate")):
                    from ticket_provider_probe import independently_linked_location
                    def read_ticket_location(url):
                        nonlocal ticket_location_budget
                        if url == site:
                            return root_html  # fetched by this Publisher run
                        if ticket_location_budget <= 0:
                            raise OSError("Ticket location budget exhausted")
                        ticket_location_budget -= 1
                        report["ticket_location_checks"] += 1
                        report["rechecked_pages"] += 1
                        return fetch(url)
                    ticket_proof = independently_linked_location(
                        old, today, fetch=read_ticket_location,
                        diagnostic=ticket_location_diagnostic)
                    if ticket_proof:
                        location = ticket_proof["edition_location_review_only"]
                        postal = location["postalCode"]
                        dept = postal[:2]
                        # Initial route handles unambiguous mainland postal
                        # departments only. Corsica and overseas need their
                        # separate administrative concordance, never guessed.
                        if (dept not in ("00", "20", "97", "98", "99")
                                and re.fullmatch(r"[0-9]{2}", dept)
                                and old.get("department") in (None, "", dept)):
                            claims_city.append({
                                "slug": slug, "city": location["city"], "source": site,
                                "ticket_source": ticket_proof["ticket_url"],
                                "ticket_postal": postal, "ticket_department": dept,
                                "access_postcode": postal})
                # A separately rendered signed root can nominate a vendor for
                # review, only if its unique destination also occurs literally
                # in the fresh raw root. No browser-only URL is fetched.
                if (not claims_city and raw_root_available and ticket_location_budget > 0
                        and ticket_location_diagnostic.get("outcome") == "NO_EDITION_LINK"
                        and browser_fetch is not None and site in browser_sites
                        and site not in poster_rate_limited_hosts):
                    rendered_review = {}
                    ticket_location_diagnostic["rendered_calendar_review"] = rendered_review
                    def read_calendar_vendor(url):
                        nonlocal ticket_location_budget
                        ticket_location_budget -= 1
                        report["ticket_location_checks"] += 1
                        report["rechecked_pages"] += 1
                        return fetch(url)
                    try:
                        rendered = browser_fetch(site)
                        proof = rendered_ticket_calendar_review(
                            root_html, rendered, old, today,
                            fetch=read_calendar_vendor, diagnostic=rendered_review)
                        if proof:
                            # Check the rendered root too for an explicit current-edition
                            # cancellation or date conflict before accepting its nomination.
                            current_rendered = page(rendered, rendered=True)
                            visible = VisibleText()
                            visible.feed(rendered)
                            visible.close()
                            first = date.fromisoformat(old["startDate"])
                            last = date.fromisoformat(old["endDate"])
                            # Date grammar needs punctuation: the word-only fold
                            # turns "13 - 14 - 15 | AOUT | 2027" into a false
                            # single-day claim on the 15th. Keep separators.
                            intervals = {(a, b) for _, _, a, b in current_visible_ranges(
                                official_date_fold(" ".join(visible.parts)), first.year)}
                            if (explicit_statuses(current_rendered.blocks, old)
                                    or (intervals and intervals != {(first, last)})):
                                rendered_review["admin_outcome"] = "CURRENT_EDITION_CONFLICT"
                            else:
                                claims_city.append({"slug": slug, "city": proof["city"],
                                    "source": site, "calendar_ticket_source": proof["ticket_source"]})
                    except (OSError, TimeoutError, ValueError, UnicodeError, TypeError, KeyError):
                        rendered_review.setdefault("outcome", "RENDERED_EVIDENCE_UNAVAILABLE")
                distinct_cities = {
                    normal_city(c["city"]) for c in claims_city}
                commune_diagnostic = ("no_current_city_proof" if not distinct_cities
                                      else "conflicting_current_cities" if len(distinct_cities) > 1
                                      else "city_claim_not_accepted")
                postal_claims = {c["access_postcode"] for c in claims_city
                                 if c.get("access_postcode")}
                claim = (next((c for c in claims_city if c.get("access_postcode")),
                              claims_city[0])
                         if len(distinct_cities) == 1 and len(postal_claims) <= 1
                         else None)
                reviewed_departments = {c["reviewed_department"] for c in claims_city
                                        if c.get("reviewed_department")}
                if len(reviewed_departments) > 1 or (
                        reviewed_departments and old.get("department")
                        and old["department"] not in reviewed_departments) or (
                        reviewed_departments and any(
                            postal[:2] not in reviewed_departments for postal in postal_claims)):
                    claim = None
                    commune_diagnostic = "conflicting_current_departments"
                if len(postal_claims) > 1:
                    commune_diagnostic = "conflicting_current_postcodes"
                if (claim and claim.get("source") == site
                        and claim.get("slug") == slug
                        and (not old.get("city")
                             or normal_city(old["city"]) == normal_city(claim["city"]))):
                    try:
                        if claim.get("calendar_ticket_source"):
                            commune = calendar_commune_resolver(claim["city"], old.get("department"))
                        else:
                            commune = commune_resolver(
                                claim["city"], claim.get("ticket_department") or
                                next(iter(reviewed_departments), None) or old.get("department") or
                                (claim.get("access_postcode") or "")[:2] or None)
                    except (OSError, TimeoutError, ValueError, UnicodeError):
                        commune = None
                    commune_diagnostic = ("admin_resolution_returned" if commune
                                          else "admin_resolution_unavailable_or_ambiguous")
                    if (not commune and not claim.get("ticket_source")
                            and not claim.get("calendar_ticket_source")
                            and old.get("department") in (None, "")):
                        # Only after the current event has proved its city:
                        # use one explicitly named venue's official postal
                        # address to disambiguate, never to choose a venue pin.
                        access_calls = 0
                        def read_access(url):
                            nonlocal access_calls
                            access_calls += 1
                            return fetch(url)
                        extra = multivenue_department_from_access(
                            root_html, old, claim["city"], read_access,
                            diagnostic=municipal_diagnostic)
                        report["rechecked_pages"] += access_calls
                        if extra:
                            department, access_url = extra
                            municipal_diagnostic["multivenue_postcode"] = "department_selected_admin_pending"
                            try:
                                resolved = commune_resolver(claim["city"], department)
                                if (resolved and isinstance(resolved.get("codeInsee"), str)
                                        and resolved["codeInsee"].startswith(department)):
                                    commune = resolved
                                    claim["venue_source"] = access_url
                                    commune_diagnostic = "admin_resolution_returned_from_named_venue_postcode"
                                    municipal_diagnostic["multivenue_postcode"] = "admin_resolution_returned"
                                else:
                                    municipal_diagnostic["multivenue_postcode"] = "department_selected_admin_unresolved"
                            except (OSError, TimeoutError, ValueError, UnicodeError):
                                municipal_diagnostic["multivenue_postcode"] = "department_selected_admin_fetch_failed"
                    # A postal town is independently resolved; reject a
                    # mismatched mainland administrative department.
                    access_postcode = claim.get("access_postcode")
                    if (commune and access_postcode
                            and not access_postcode.startswith(("20", "97", "98"))
                            and not str(commune.get("codeInsee", "")).startswith(access_postcode[:2])):
                        commune = None
                        commune_diagnostic = "access_postcode_conflict"
                    if (commune and reviewed_departments
                            and not any(str(commune.get("codeInsee", "")).startswith(dep)
                                        for dep in reviewed_departments)):
                        commune = None
                        commune_diagnostic = "reviewed_department_conflict"
                    if (commune and claim.get("ticket_source")
                            and (historical_proof(commune)
                                 or not str(commune.get("codeInsee", "")).startswith(
                                     claim["ticket_department"]))):
                        commune = None
                        commune_diagnostic = "ticket_department_or_historical_conflict"
                    if (commune and normal_city(commune.get("city")) == normal_city(claim["city"])
                            and type(commune.get("lat")) in (float, int)
                            and type(commune.get("lon")) in (float, int)
                            and isinstance(commune.get("codeInsee"), str)
                            and isinstance(commune.get("geoSource"), str)):
                        new.update({
                            "city": commune["city"],
                            "lat": commune["lat"], "lon": commune["lon"],
                            "geoCity": commune.get("geoCity", commune["city"]),
                            "geoPrecision": "commune",
                            "geoInsee": commune["codeInsee"],
                            "geoSource": commune["geoSource"],
                            "showOnMap": True,
                            "geoVerification": {
                                "proofMode": ("current-edition-commune-billetweb-calendar.v1"
                                              if claim.get("calendar_ticket_source") else
                                              "current-edition-commune-linked-ticket.v1"
                                              if claim.get("ticket_source") else
                                              "current-edition-commune-direct-official.v1"),
                                "firstObserved": today,
                                "verifiedAt": today,
                                "officialSite": site,
                                "markerMeaning": "centre_indicatif_de_commune",
                                **({"ticketSource": claim["ticket_source"],
                                    "ticketPostalCode": claim["ticket_postal"]}
                                   if claim.get("ticket_source") else {}),
                                **({"ticketSource": claim["calendar_ticket_source"]}
                                   if claim.get("calendar_ticket_source") else {}),
                                **historical_proof(commune),
                            },
                        })
                        if claim.get("calendar_ticket_source"):
                            from grossesondes_admin_marker import valid_commune_marker_identity
                            if not valid_commune_marker_identity(new):
                                # Fail closed without losing unrelated independently proven fields.
                                for field in COMMUNE_FIELDS:
                                    if field in old:
                                        new[field] = deepcopy(old[field])
                                    else:
                                        new.pop(field, None)
                                commune_diagnostic = "calendar_marker_guard_rejected"
                            else:
                                rendered_review["admin_outcome"] = "EXACT_CURRENT_COMMUNE"
                                fields.extend(sorted(COMMUNE_FIELDS))
                                sources.append(site)
                        else:
                            fields.extend(sorted(COMMUNE_FIELDS))
                            sources.append(site)
                        if claim.get("venue_source"):
                            sources.append(claim["venue_source"])
            # A published, SIGNED future-edition city is already an accepted
            # municipality, but not proof of this year's exact entrance.
            # When the same official homepage independently reaffirms the
            # exact future weekend, the government's unique administrative
            # centre can become an APPROXIMATE marker (never copied venue GPS).
            # This is a *city* fallback only; don't infer the town from an
            # archive, a private discovery hint or unlabelled other-event text.
            # An organizer may still display its previous edition while a
            # named official programming partner has announced the next one.
            # Recheck ONLY the already signed, role-qualified producer URL;
            # an event card must prove the exact city + dates in ONE section.
            programmer_proven, programmer_url = False, None
            if (not root_ok and old.get("lat") is None
                    and old.get("lon") is None
                    and isinstance(old.get("city"), str)
                    and isinstance(old.get("department"), str)
                    and old.get("startDate") and old.get("endDate")):
                programmer_url = signed_programmer_city_url(old)
                if programmer_url:
                    try:
                        # A contradictory current-year organizer announcement
                        # is a veto, even if the partner page looks correct.
                        visible_home = VisibleText()
                        visible_home.feed(root_html)
                        visible_home.close()
                        first = date.fromisoformat(old["startDate"])
                        second = date.fromisoformat(old["endDate"])
                        current_home_intervals = {
                            (a, b) for _, _, a, b in current_visible_ranges(
                                fold(" ".join(visible_home.parts)), first.year)}
                        if not current_home_intervals or current_home_intervals == {
                                (first, second)}:
                            html = fetch(programmer_url)
                            report["rechecked_pages"] += 1
                            programmer_proven = signed_programmer_current_city(
                                html, old)
                    except (OSError, TimeoutError, ValueError, UnicodeError):
                        programmer_proven = False
            if ((root_ok or programmer_proven)
                    and isinstance(old.get("city"), str) and old["city"].strip()
                    and isinstance(old.get("department"), str)
                    and re.fullmatch(r"(?:\d{2,3}|2[AB])",
                                     old["department"].upper())
                    and old.get("startDate") is not None
                    and old.get("endDate") is not None
                    and old.get("lat") is None and old.get("lon") is None
                    and new.get("lat") is None and new.get("lon") is None
                    and new.get("showOnMap") is not True
                    and old.get("futureVenueConfirmed") is not True
                    and new.get("geoVerification") is None
                    and new.get("geoPrecision") is None):
                try:
                    begin = date.fromisoformat(old["startDate"])
                    end = date.fromisoformat(old["endDate"])
                    first_party = VisibleText()
                    first_party.feed(root_html)
                    first_party.close()
                    current_words = " ".join(
                        fold(" ".join(first_party.parts)).split())
                    intervals = {
                        (a, b) for _from, _to, a, b
                        in current_visible_ranges(current_words, begin.year)
                    }
                    # Reject multiple competing event weekends: one signed
                    # municipality cannot rescue ambiguous first-party dates.
                    exact_current_weekend = (
                        begin >= date.fromisoformat(today)
                        and begin.year == end.year
                        and (intervals == {(begin, end)}
                             or (programmer_proven and not intervals))
                        and not OFFICIAL_CANCELLATION.search(current_words))
                except (TypeError, ValueError, UnicodeError, KeyError):
                    exact_current_weekend = False
                if exact_current_weekend:
                    try:
                        commune = commune_resolver(
                            old["city"], old["department"])
                    except (OSError, TimeoutError, ValueError, UnicodeError):
                        commune = None
                    if (commune
                            and normal_city(commune.get("city"))
                                == normal_city(old["city"])
                            and type(commune.get("lat")) in (float, int)
                            and type(commune.get("lon")) in (float, int)
                            and isinstance(commune.get("codeInsee"), str)
                            and isinstance(commune.get("geoSource"), str)):
                        new.update({
                            "city": commune["city"],
                            "lat": commune["lat"], "lon": commune["lon"],
                            "geoCity": commune.get("geoCity", commune["city"]),
                            "geoPrecision": "commune",
                            "geoInsee": commune["codeInsee"],
                            "geoSource": commune["geoSource"],
                            "showOnMap": True,
                            "geoVerification": {
                                "proofMode": "signed-city-current-edition-centre.v1",
                                "firstObserved": today,
                                "verifiedAt": today,
                                "officialSite": site,
                                "markerMeaning": "centre_indicatif_de_commune",
                                **historical_proof(commune),
                            },
                        })
                        fields.extend(sorted(COMMUNE_FIELDS))
                        sources.append(programmer_url if programmer_proven else site)
            # An already signed future edition without dates is rechecked
            # directly on the registered first-party homepage. Do not infer
            # a multi-day festival from an isolated opening date.
            if old.get("startDate") is None and old.get("endDate") is None:
                m = re.fullmatch(r"(.+)\s+(20[2-4]\d)", old.get("name") or "")
                if m and str(old.get("slug", "")).endswith("-" + m[2]):
                    parent = {"name": m[1]}
                    year = int(m[2])
                    proposed_ranges, verified_urls = set(), []
                    undated_page_proof = []
                    contradicted = False
                    for official_url, official_html in html_pages:
                        visible = official_date(official_html, parent, year)
                        jsonld = official_structured_date(official_html, parent, year)
                        weekdays = weekday_labelled_official_dates(
                            official_html, old, year)
                        matching_jsonld = matching_official_jsonld_present(
                            official_html, parent, year)
                        split_dates = explicitly_split_warmup_dates(
                            official_html, parent, year)
                        undated_page_proof.append({
                            "page_role": ("registered_home" if official_url == site
                                          else "same_host_link"),
                            **undated_official_evidence_diagnostic(
                                official_html, old, year),
                            "visible_date_validator": visible is not None,
                            "structured_date_validator": jsonld is not None,
                            "weekday_date_validator": weekdays is not None,
                            "explicit_warmup_split_validator": split_dates is not None,
                            "visible_date_single_day": bool(
                                visible and visible[0] == visible[1]),
                            "weekday_date_spans_days": bool(
                                weekdays and weekdays[1] > weekdays[0]),
                            "date_readings_differ": bool(
                                visible and weekdays and visible != weekdays),
                            "matching_jsonld_invalid": bool(
                                matching_jsonld and jsonld is None),
                        })
                        # A full date range and one of its constituent
                        # days agree. Two distinct multi-day ranges never do.
                        if matching_jsonld and jsonld is None:
                            contradicted = True
                            break
                        found = [d for d in (visible, jsonld, weekdays)
                                 if d is not None]
                        if split_dates:
                            main, overall = split_dates
                            # Only this same paragraph explicitly proves that
                            # the overall period includes an ancillary day.
                            # Structured and other contradictory readings
                            # retain their existing veto.
                            if (jsonld is not None and jsonld != main
                                    or any(d not in (main, overall) and not (
                                        d[0] == d[1] and main[0] <= d[0] <= main[1])
                                           for d in found)):
                                contradicted = True
                                break
                            found = [main]
                        if found:
                            proposed_ranges.update(found)
                            verified_urls.append(official_url)
                    # Reconcile only nested single days, across all first-party
                    # pages. Never invent a missing end date or pick between
                    # incompatible calendar announcements.
                    dates = (reconcile_official_date_ranges(proposed_ranges)
                             if not contradicted else None)
                    if (dates is None and not contradicted and not proposed_ranges
                            and raw_root_available
                            and site not in poster_rate_limited_hosts):
                        from undated_ticket_calendar_review import (
                            undated_vendor_targets, reciprocal_vendor_date_review,
                        )
                        organizer_evidence, evidence_rendered = root_html, False
                        targets = undated_vendor_targets(old, root_html, today)
                        # Raw ambiguity is a veto, not an excuse to choose
                        # a more convenient rendered link. Only a genuinely
                        # empty raw result may use this secretless snapshot.
                        if (targets == set() and browser_fetch is not None
                                and site in browser_sites):
                            try:
                                rendered = browser_fetch(site)
                                rendered_targets = undated_vendor_targets(
                                    old, rendered, today, rendered=True)
                                if rendered_targets is not None:
                                    targets = rendered_targets
                                    organizer_evidence, evidence_rendered = rendered, True
                            except (OSError, TimeoutError, ValueError, UnicodeError,
                                    TypeError, KeyError, RecursionError):
                                pass
                        vendor = (next(iter(targets))
                                  if targets is not None and len(targets) == 1 else None)
                        if not vendor or not ticket_roster_review_budget:
                            report["undated_ticket_calendar_review"].append({
                                "slug": slug,
                                "outcome": ("VENDOR_BUDGET_EXHAUSTED" if vendor
                                            else "AMBIGUOUS_VISIBLE_VENDOR_LINKS"
                                            if targets and len(targets) > 1
                                            else "NO_UNIQUE_VISIBLE_VENDOR_LINK"),
                                "organizer_evidence": "rendered" if evidence_rendered else "raw",
                                "publication_authorized": False,
                            })
                        else:
                            ticket_roster_review_budget -= 1
                            report["rechecked_pages"] += 1
                            proof, outcome = None, "VENDOR_CALENDAR_UNPROVEN"
                            try:
                                proof = reciprocal_vendor_date_review(
                                    old, organizer_evidence, vendor, fetch(vendor), today,
                                    rendered_organizer=evidence_rendered)
                            except OfficialHTTPStatusError as exc:
                                outcome = "VENDOR_HTTP_" + str(exc.status_code)
                                if exc.status_code == 429:
                                    poster_rate_limited_hosts.add(site)
                            except (OSError, TimeoutError, ValueError, UnicodeError,
                                    TypeError, KeyError, RecursionError):
                                outcome = "VENDOR_FETCH_FAILED"
                            report["undated_ticket_calendar_review"].append({
                                "slug": slug,
                                "outcome": "RECIPROCAL_CALENDAR_PROOF" if proof else outcome,
                                "organizer_evidence": "rendered" if evidence_rendered else "raw",
                                "publication_authorized": False,
                                **({"proof": proof} if proof else {}),
                            })
                    if (dates and dates[0] > date.fromisoformat(today)
                            and dates[1] > dates[0]
                            and (dates[1] - dates[0]).days <= 7):
                        new["startDate"], new["endDate"] = (
                            dates[0].isoformat(), dates[1].isoformat())
                        new["days"] = str((dates[1] - dates[0]).days + 1)
                        new["dateRangeIsContinuous"] = True
                        new["status"] = "Annoncé"
                        new["verificationStatus"] = (
                            "Dates confirmées sur le site officiel")
                        fields.extend(("startDate", "endDate", "days",
                                       "dateRangeIsContinuous", "status",
                                       "verificationStatus"))
                        sources.extend(verified_urls)
            # A previously verified edition may still carry an obsolete
            # "end date unknown" note from its earlier undated publication.
            # Do not mutate text from intuition: re-read the exact multi-day
            # range from the signed official host in this same Publisher run.
            fresh_notes = clean_obsolete_date_notes(old.get("notes"))
            if (fresh_notes != old.get("notes") and
                    isinstance(old.get("startDate"), str) and
                    isinstance(old.get("endDate"), str)):
                try:
                    signed_range = (date.fromisoformat(old["startDate"]),
                                    date.fromisoformat(old["endDate"]))
                except ValueError:
                    signed_range = None
                if signed_range and signed_range[0] < signed_range[1]:
                    edition_year = signed_range[0].year
                    parent_name = re.sub(
                        r"\s+20[2-4]\d$", "", str(old.get("name") or ""))
                    parent_name = {"name": parent_name}
                    ranges, official_date_urls = set(), []
                    contradicted = False
                    for official_url, official_html in html_pages:
                        visible = official_date(
                            official_html, parent_name, edition_year)
                        structured = official_structured_date(
                            official_html, parent_name, edition_year)
                        weekdays = weekday_labelled_official_dates(
                            official_html, old, edition_year)
                        if (matching_official_jsonld_present(
                                official_html, parent_name, edition_year)
                                and structured is None):
                            contradicted = True
                            break
                        valid = [d for d in (visible, structured, weekdays)
                                 if d is not None]
                        split_dates = explicitly_split_warmup_dates(
                            official_html, parent_name, edition_year)
                        if split_dates:
                            main, overall = split_dates
                            if (structured is not None and structured != main
                                    or any(d not in (main, overall) and not (
                                        d[0] == d[1] and main[0] <= d[0] <= main[1])
                                           for d in valid)):
                                contradicted = True
                                break
                            valid = [main]
                        if valid:
                            ranges.update(valid)
                            official_date_urls.append(official_url)
                    if (not contradicted
                            and reconcile_official_date_ranges(ranges) == signed_range
                            and official_date_urls):
                        new["notes"] = fresh_notes
                        fields.append("notes")
                        sources.extend(official_date_urls)
            # The current edition must prove the full named address before
            # reusing a checked-in Concerts point. A failed match preserves
            # the already published commune pin and unrelated enrichments.
            from grossesondes_shared_concert_venue_geo import shared_venue_fields
            route = reviewed_venue_route(old)
            if (raw_root_available and route and route.get("locationUrl")
                    and old.get("geoPrecision") == "commune"
                    and old.get("venue") is None):
                def shared_location_read(url):
                    report["rechecked_pages"] += 1
                    return fetch(url)
                try:
                    claim = reviewed_current_city(old, root_html, shared_location_read)
                    shared = shared_venue_fields(old, claim, today)
                except (OSError, TimeoutError, ValueError, UnicodeError, TypeError):
                    shared = None
                if shared and len(set(old.get("auditSources") or []) | set(sources)
                                  | {site, route["locationUrl"]}) <= 20:
                    new.update(shared)
                    fields.extend(k for k in shared if k not in fields)
                    sources.extend((site, route["locationUrl"]))
            # Already-published indicative commune markers may gain a venue
            # heading after fresh independent municipal origin/edition checks.
            from grossesondes_openagenda_linked_edition import MUNICIPAL_PUBLIC_CONFIDENCE
            geo = old.get("geoVerification")
            if (old.get("sourceConfidence") == MUNICIPAL_PUBLIC_CONFIDENCE
                    and old.get("venue") is None
                    and old.get("geoPrecision") == "commune"
                    and old.get("showOnMap") is True
                    and isinstance(geo, dict)
                    and geo.get("proofMode") == "current-edition-commune-direct-official.v1"
                    and geo.get("markerMeaning") == "centre_indicatif_de_commune"):
                claim = signed_municipal_venue_city(
                    root_html, old, today, fetch, diagnostic=municipal_diagnostic)
                if (claim and normal_city(old.get("city")) == normal_city(claim["city"])
                        and valid_municipal_venue_label(claim.get("venue_name"))):
                    new["venue"] = claim["venue_name"]
                    fields.append("venue")
                    sources.extend((site, claim["venue_source"]))
                    note = municipal_venue_note(new)
                    if note != new.get("notes"):
                        new["notes"] = note
                        if "notes" not in fields:
                            fields.append("notes")
            # Reconcile old ticket-status prose only after the signed
            # current edition has been freshly checked on its own homepage.
            # This runs even when the canonical price is already correct.
            if root_ok and prices:
                fresh_ticket_notes = reconcile_obsolete_ticket_notes(
                    new.get("notes"), prices, root.blocks, root_html)
                if fresh_ticket_notes != new.get("notes"):
                    new["notes"] = fresh_ticket_notes
                    if "notes" not in fields:
                        fields.append("notes")
                    sources.append(site)
            # Only reconcile this historical template after the earlier
            # date, lineup and commune updates are already signed. The
            # warm-up remains prose, never an extra main festival date.
            reconciled_notes = reconciled_split_edition_notes(old)
            if ("notes" not in fields and reconciled_notes != old.get("notes")
                    and raw_root_available):
                intervals = artist_profile_calendar_intervals(html_pages, old, today)
                if len(intervals) == 2:
                    year = date.fromisoformat(old["startDate"]).year
                    parent = {"name": re.sub(r"\s+20[2-4]\d$", "", old["name"])}
                    split_sources = [url for url, html in html_pages
                                     if explicitly_split_warmup_dates(html, parent, year)]
                    previous = old.get("auditSources") or []
                    if (split_sources and len(set(previous) | set(sources)
                                             | set(split_sources)) <= 20):
                        new["notes"] = reconciled_notes
                        fields.append("notes")
                        sources.extend(split_sources)
            if len(report["official_edition_diagnostics"]) < 75:
                literal_button_targets, literal_button_pages = set(), []
                if (old.get("lat") is None and old.get("lon") is None
                        and old.get("startDate") and old.get("endDate")):
                    for slot, (url, html) in enumerate(html_pages):
                        button_diagnostic = {"page_slot": slot, "root": url == site}
                        literal_button_targets.update(literal_reservation_button_leads(
                            html, diagnostic=button_diagnostic))
                        literal_button_pages.append(button_diagnostic)
                report["official_edition_diagnostics"].append({
                    "slug": slug, "official_site": site,
                    "raw_root_outcome": raw_root_outcome,
                    "homepage_matches_signed_edition": root_ok,
                    "linked_pages_selected": selected_links,
                    "linked_fetch_errors": linked_fetch_errors,
                    "linked_pages_fetched": len({url for url, _ in html_pages} - {site}),
                    "official_poster_candidates_review_only": (
                        current_official_poster_candidates(root_html, site, old)
                        if root_ok else []),
                    "fresh_poster_artist_count": len(poster_names),
                    "fresh_poster_tariff_found": poster_price is not None,
                    "artist_names_claimed": len(claims),
                    "artist_names_new": len(new_names),
                    "biography_roster_diagnostic": biography_diagnostic,
                    "linked_biography_diagnostics": linked_biography_diagnostics,
                    "open_pass_categories_found": sorted(prices),
                    "seasonal_ticket_tiers_found": len(seasonal_offers),
                    "seasonal_ticket_conflict": seasonal_conflict,
                    "seasonal_ticket_rendered_proof": rendered_ticket_offers,
                    "ticket_location_diagnostic": ticket_location_diagnostic,
                    # No target URL is exported or used as publication evidence.
                    "literal_reservation_button_targets_review_only": len(literal_button_targets),
                    "literal_reservation_button_page_diagnostics": literal_button_pages,
                    "commune_diagnostic": ("accepted" if "geoVerification" in fields
                                           else commune_diagnostic),
                    "municipal_venue_diagnostic": municipal_diagnostic.get("municipal_venue"),
                    "multivenue_postcode_diagnostic": municipal_diagnostic.get("multivenue_postcode"),
                    "postal_access_diagnostic": municipal_diagnostic.get("postal_access"),
                    "fields_proposed": list(fields),
                    "ticket_note_proof": ({
                        "old_note_outdated": (
                            expected_ticket_notes_after_official_sale(
                                old["notes"], prices[4]) != old["notes"]),
                        "visible_html_sold_out": (
                            _current_official_early_bird_sold_out(
                                _ticket_visible_words_from_html(root_html))),
                        "parsed_blocks_sold_out": (
                            _current_official_early_bird_sold_out(fold(" ".join(
                                b["text"] for b in root.blocks)))),
                    } if root_ok and 4 in prices and
                    isinstance(old.get("notes"), str) and
                    "early bird" in fold(old["notes"]) else None),
                    **({"undated_page_proof": undated_page_proof}
                       if old.get("startDate") is None and
                          old.get("endDate") is None and
                          isinstance(old.get("name"), str) and
                          re.fullmatch(r".+\s+20[2-4]\d", old["name"])
                       else {}),
                    "reason": ("proven_update" if fields
                               else "no_changed_fields_from_official_evidence"),
                })
            if not fields:
                # Metadata-only normalization of already signed evidence.
                # Preserve lastVerified and auditSources: no fresh GPS claim.
                metadata = (reconciled_reviewed_venue_metadata(old)
                            or reconciled_archive_commune_metadata(old)) if raw_root_available else None
                if metadata and not prior_fields:
                    new.update(metadata)
                    report["accepted"].append(slug)
                    report["accepted_changes"].append({
                        "slug": slug, "fields": sorted(metadata), "artists_added": 0})
                continue
            if isinstance(old.get("lastVerified"), str):
                new["lastVerified"] = today
                fields.append("lastVerified")
            previous_urls = old.get("auditSources")
            used = [u for u in previous_urls if isinstance(u, str)] if isinstance(previous_urls, list) else []
            for source in sources:
                if source not in used:
                    used.append(source)
            new["auditSources"] = used[:20]
            fields.append("auditSources")
            if any((f in before_official) != (f in new)
                   or before_official.get(f) != new.get(f)
                   for f in set(before_official) | set(new)
                   if f not in CHANGEABLE):
                raise ValueError("Unproven mutation of festival fields")
            report["accepted"].append(slug)
            report["accepted_changes"].append({
                "slug": slug, "fields": fields,
                "artists_added": len(new_names) if "lineup" in fields else 0})
    # Refresh counts on verified additions as well as unchanged signed rows.
    # Preserve text already updated independently by a different proof.
    roster_updates = {entry["slug"]: entry for entry in report["accepted_changes"]
                      if "lineup" in entry["fields"]}
    report["signed_roster_metadata_normalized"] = []
    for old in published["festivals"]:
        slug = old["slug"]
        current = result["festivals"][positions[slug]]
        if slug in roster_updates and all(
                current.get(k) == old.get(k) for k in ("notes", "verificationStatus")):
            counts = reconciled_signed_roster_metadata(current, counts_only=True)
            current.update(counts)
            roster_updates[slug]["fields"].extend(sorted(counts))
        if current != old or slug in report["accepted"]:
            continue
        changes = reconciled_signed_roster_metadata(old)
        if not changes:
            continue
        current.update(changes)
        report["accepted"].append(slug)
        report["accepted_changes"].append({
            "slug": slug, "fields": sorted(changes), "artists_added": 0})
        report["signed_roster_metadata_normalized"].append(slug)
    report["fresh_poster_images_read"] = MAX_PUBLISHER_POSTERS - poster_budget[0]
    if report["accepted"]:
        result["generatedAt"] = today
    return result, report
