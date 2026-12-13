"""Read-only ticket-provider probes; no stock publication is authorized.

Only HTTPS links already discovered on the catalogue's registered organizer
page are eligible. Offers are hints for editorial review, never a trusted
ticketAvailability update.
"""
from datetime import date
import json
import re
from urllib.parse import urlsplit

from official_ticket_links import provider_for_host
from official_ticket_offer_links import (
    structured_offer_links, visible_year_ticket_links, visible_dated_reservation_links,
)
from dns_pinned_https import (
    safe_public_url, fetch_public_html, OfficialHTTPStatusError, OfficialHTMLSizeError,
)
from structured_evidence import StructuredData, event_date, event_objects, root_name, normalize
from ticket_status_watch import categories, schema_term, SENSITIVE


def _valid_prior_day(raw, today_day):
    try:
        day = date.fromisoformat(raw)
    except (TypeError, ValueError):
        return date.min
    return day if day <= today_day else date.min


def checked_vendor_day(record, url, today_day):
    """Read both the legacy single-link state and the per-URL review history."""
    if not isinstance(record, dict):
        return date.min
    urls = record.get("urls")
    if isinstance(urls, dict) and url in urls:
        return _valid_prior_day(urls[url], today_day)
    if record.get("ticket_url") == url:
        return _valid_prior_day(record.get("lastChecked"), today_day)
    return date.min


def select_provider_checks(leads, editions, today, limit=3, last_checked=None):
    """Rotate both festival editions and provider URLs, always review-only.

    One request at most per festival per pass. Within an edition, prefer never
    checked vendor URLs, then oldest attempts. When equally unchecked, exact
    edition-bound JSON-LD offer URLs beat generic HTML anchors. Across editions,
    the festival's last attempted date is used to retain national coverage.
    """
    if last_checked is None:
        last_checked = {}
    if not isinstance(leads, list) or not isinstance(last_checked, dict) or not 1 <= limit <= 6:
        raise ValueError("paramètres invalides")
    today_day = date.fromisoformat(today)
    grouped, seen = {}, set()
    for lead in leads:
        if not isinstance(lead, dict):
            continue
        edition = editions.get(lead.get("slug"))
        if not isinstance(edition, dict) or (edition.get("officialSite") != lead.get("source_url")
                or lead.get("verification_status") != "LINK_ONLY"
                or lead.get("publication_authorized") is not False):
            continue
        url = lead.get("ticket_url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        if provider_for_host(urlsplit(url).hostname) != lead.get("provider"):
            continue
        start = event_date(edition.get("startDate"))
        end = event_date(edition.get("endDate")) or start
        if not start or not end or start > end or end < today_day:
            continue
        # The same canonical URL can appear several times in an organizer's
        # markup. Keep one copy, favoring a precisely edition-bound offer.
        url_key = (lead["slug"], url)
        if url_key in seen:
            other = grouped.get(lead["slug"], [])
            if lead.get("link_origin") == "schema_org_offer_url":
                for index, item in enumerate(other):
                    if item[0]["ticket_url"] == url:
                        other[index] = (lead, edition, start, end)
                        break
            continue
        seen.add(url_key)
        grouped.setdefault(lead["slug"], []).append((lead, edition, start, end))

    ranked = []
    for slug, group in grouped.items():
        record = last_checked.get(slug)
        lead, edition, start, end = min(group, key=lambda item: (
            checked_vendor_day(record, item[0]["ticket_url"], today_day),
            0 if item[0].get("link_origin") == "schema_org_offer_url" else 1,
            item[0]["ticket_url"],
        ))
        attempted = _valid_prior_day(
            record.get("lastChecked") if isinstance(record, dict) else None,
            today_day,
        )
        ranked.append((attempted, end, start, slug, lead, edition))
    # An edition with several links never consumes more than one slot.
    ranked.sort(key=lambda row: (row[0], row[1], row[2], row[3]))
    return [(lead, edition) for _, _, _, _, lead, edition in ranked[:limit]]

def provider_snapshot(html, edition):
    """Find exact event name/dates in vendor JSON-LD; never certify sales."""
    empty = {"result": "UNVERIFIED", "categories_review_only": []}
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return empty
    start = event_date(edition.get("startDate"))
    end = event_date(edition.get("endDate")) or start
    name = root_name(edition.get("name", ""))
    if not start or not end or start > end or not 3 <= len(name) <= 120:
        return empty
    parser = StructuredData()
    parser.feed(html)
    matched = []
    count = 0
    for document in parser.documents[:25]:
        for event in event_objects(document):
            count += 1
            if count > 100:
                return empty
            title = event.get("name")
            if not isinstance(title, str) or root_name(title) != name:
                continue
            start_on_page = event_date(event.get("startDate"))
            end_on_page = event_date(event.get("endDate")) or start_on_page
            if start_on_page != start or end_on_page != end:
                continue
            if schema_term(event.get("eventStatus"), SENSITIVE):
                matched.append({"result": "SENSITIVE_REVIEW", "categories_review_only": []})
                continue
            offers = categories(event)
            if offers is None or len(offers) > 12:
                return {"result": "CONFLICT", "categories_review_only": []}
            matched.append({"result": "EXPLICIT_CATEGORY_HINTS" if offers else "MATCHED_NO_STOCK",
                            "categories_review_only": offers})
    if not matched:
        return empty
    signatures = {json.dumps(row, sort_keys=True, ensure_ascii=False) for row in matched}
    return matched[0] if len(signatures) == 1 else {"result": "CONFLICT", "categories_review_only": []}



def provider_edition_location(html, edition):
    """Review-only exact event location, never the organizer's postal address.

    Called only by the existing bounded vendor rotation. This result is a
    research clue; the Publisher must separately reprove link provenance.
    """
    if (not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000
            or not isinstance(edition, dict)):
        return None
    start = event_date(edition.get("startDate"))
    end = event_date(edition.get("endDate"))
    name = root_name(edition.get("name", ""))
    if not start or not end or start > end or not 5 <= len(name) <= 120:
        return None
    def term(value):
        return str(value).rsplit("/", 1)[-1].casefold()
    def label(value):
        if (not isinstance(value, str) or not 2 <= len(value.strip()) <= 120
                or not re.fullmatch(r"[\wÀ-ÿ .’'\-]+", value, re.UNICODE)
                or not any(c.isalpha() for c in value)):
            return None
        return " ".join(value.split())
    try:
        parser = StructuredData()
        parser.feed(html)
        parser.close()
        found, count = [], 0
        for document in parser.documents[:25]:
            for event in event_objects(document):
                count += 1
                if count > 100:
                    return None
                title = event.get("name")
                if not isinstance(title, str) or root_name(title) != name:
                    continue
                if (event_date(event.get("startDate")) != start
                        or (event_date(event.get("endDate")) or
                            event_date(event.get("startDate"))) != end):
                    continue
                years = set(re.findall(r"\b20[2-4]\d\b", title))
                if years - {str(start.year)} or schema_term(event.get("eventStatus"), SENSITIVE):
                    return None
                place = event.get("location")
                if not isinstance(place, dict) or term(place.get("@type")) != "place":
                    return None
                address = place.get("address")
                if not isinstance(address, dict) or term(address.get("@type")) != "postaladdress":
                    return None
                country = address.get("addressCountry")
                if isinstance(country, dict):
                    country = country.get("name")
                if not isinstance(country, str) or normalize(country) not in ("fr", "france"):
                    return None
                city = label(address.get("addressLocality"))
                venue = label(place.get("name"))
                postcode = address.get("postalCode")
                if (not city or not venue or not isinstance(postcode, str)
                        or not re.fullmatch(r"\d{5}", postcode)):
                    return None
                if edition.get("city") and normalize(edition["city"]) != normalize(city):
                    return None
                found.append({"city": city, "venue": venue, "postalCode": postcode})
        if not found:
            return None
        signatures = {(normalize(x["city"]), normalize(x["venue"]), x["postalCode"])
                      for x in found}
        if len(signatures) != 1:
            return None
        return found[0]
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


def billetweb_calendar_city_review(html, edition, ticket_url):
    """Corroborate a Billetweb calendar and visible event city, review only.

    The caller must independently prove the organizer's outbound link.
    No postal address, venue, GPS, price or publication authority is returned.
    The organizer contact address is deliberately outside event evidence.
    """
    from datetime import datetime
    from html.parser import HTMLParser
    if (not isinstance(html, str) or not isinstance(edition, dict)
            or not isinstance(ticket_url, str)):
        return None
    try:
        if not 0 < len(html.encode("utf-8")) <= 650_000:
            return None
        if safe_public_url(ticket_url) != ticket_url:
            return None
        target = urlsplit(ticket_url)
        site = edition.get("officialSite")
        if (target.hostname not in ("www.billetweb.fr", "billetweb.fr")
                or not site or safe_public_url(site) != site
                or target.query or target.fragment or "%" in target.path
                or not re.fullmatch(r"/[a-zA-Z0-9-]+", target.path)
                or edition.get("cancelled") is True
                or edition.get("status") in ("Annulé", "Reporté")):
            return None
        start = event_date(edition.get("startDate"))
        end = event_date(edition.get("endDate"))
        name = edition.get("name")
        if (not start or not end or start > end or start.year != end.year
                or not isinstance(name, str) or not name.endswith(" " + str(start.year))):
            return None

        class Calendar(HTMLParser):
            VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                    "link", "meta", "param", "source", "track", "wbr"}

            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.stack = []
                self.values = {}
                self.ids = {}
                self.backlinks = []
                self.invalid = False

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                ident = a.get("id")
                classes = set((a.get("class") or "").split())
                inherited = set().union(*(f[1] for f in self.stack))
                hidden = (any(f[2] for f in self.stack)
                          or tag in ("head", "script", "style", "noscript", "template",
                                     "svg", "iframe", "nav", "footer")
                          or "hidden" in a or a.get("aria-hidden") == "true"
                          or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                            a.get("style") or "", re.I)))
                scopes = set()
                for scope in ("event_title_container", "page_block_datetime", "page_block_organizer"):
                    if ident == scope:
                        self.ids[scope] = self.ids.get(scope, 0) + 1
                        if hidden:
                            self.invalid = True
                        scopes.add(scope)
                if tag == "var" and "atc_event" in classes and "page_block_datetime" in inherited:
                    scopes.add("calendar")
                if "event_start_time" in classes:
                    scopes.add("date_text")
                if "organizer_link_container" in classes:
                    scopes.add("organizer_links")
                key = None
                if not hidden:
                    if "event_title_container" in inherited and "event_name" in classes:
                        key = "name"
                    elif "location_summary" in classes:
                        if "event_title_container" in inherited:
                            key = "header_city"
                        elif "page_block_datetime" in inherited:
                            key = "detail_city"
                    elif "date_text" in inherited and "text" in classes:
                        if "event_title_container" in inherited:
                            key = "header_date"
                        elif "page_block_datetime" in inherited:
                            key = "detail_date"
                    elif "calendar" in inherited and tag == "var":
                        fields = classes.intersection({
                            "atc_title", "atc_date_start", "atc_date_end",
                            "atc_timezone", "atc_location", "atc_organizer"})
                        if len(fields) == 1:
                            key = next(iter(fields))
                        elif len(fields) > 1:
                            self.invalid = True
                    elif (tag == "a" and "page_block_organizer" in inherited
                          and "organizer_links" in inherited):
                        self.backlinks.append(a.get("href"))
                if (key or scopes) and len(a) != len(attrs):
                    self.invalid = True
                if tag not in self.VOID:
                    self.stack.append((tag, scopes, hidden, key, []))
                elif key:
                    self.invalid = True

            def handle_startendtag(self, tag, attrs):
                self.handle_starttag(tag, attrs)
                if tag not in self.VOID:
                    self.handle_endtag(tag)

            def handle_data(self, data):
                if not self.stack or self.stack[-1][2]:
                    return
                for _, _, _, key, parts in self.stack:
                    if key:
                        parts.append(data)

            def handle_endtag(self, tag):
                if tag in self.VOID:
                    return
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == tag:
                        for _, _, _, key, parts in self.stack[i:]:
                            if key:
                                self.values.setdefault(key, []).append(" ".join(" ".join(parts).split()))
                        del self.stack[i:]
                        break

        parser = Calendar()
        parser.feed(html)
        parser.close()
        if (parser.invalid or parser.ids != {
                "event_title_container": 1, "page_block_datetime": 1,
                "page_block_organizer": 1}
                or any(len(v) != 1 for v in parser.values.values())
                or site not in parser.backlinks):
            return None
        fields = {k: v[0] for k, v in parser.values.items()}
        expected = {"name", "header_city", "detail_city", "header_date", "detail_date",
                    "atc_title", "atc_date_start", "atc_date_end", "atc_timezone",
                    "atc_location", "atc_organizer"}
        if set(fields) != expected or fields["name"] != fields["atc_title"]:
            return None
        # The signed name may omit a printed numbered-edition suffix only.
        if not re.fullmatch(re.escape(name) + r"(?: #[1-9]\d{0,2})?", fields["name"]):
            return None
        if normalize(target.path[1:]) != normalize(fields["name"]):
            return None
        if fields["atc_timezone"] != "Europe/Paris":
            return None
        raw_dates = [fields["atc_date_start"], fields["atc_date_end"]]
        if not all(re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", v) for v in raw_dates):
            return None
        first, last = (datetime.fromisoformat(v) for v in raw_dates)
        if (first.date() != start or last.date() != end or first > last):
            return None

        # Exact public English header observed in production. Fail closed on
        # any other presentation until separately demonstrated and tested.
        def displayed(dt):
            weekdays = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
            months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
                      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
            return (f"{weekdays[dt.weekday()]} {months[dt.month - 1]} {dt.day}, "
                    f"{dt.year} at {dt.hour % 12 or 12}:{dt.minute:02d} "
                    + ("AM" if dt.hour < 12 else "PM"))
        visible_date = displayed(first) + " to " + displayed(last)
        if fields["header_date"] != visible_date or fields["detail_date"] != visible_date:
            return None
        city_text = fields["atc_location"]
        if fields["header_city"] != city_text or fields["detail_city"] != city_text:
            return None
        match = re.fullmatch(r"([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’ -]{1,79}), France", city_text)
        if not match or not fields["atc_organizer"]:
            return None
        city = match[1]
        if edition.get("city") and normalize(city) != normalize(edition["city"]):
            return None
        if any(re.search(r"\b(?:annule|annulee|reporte|reportee|cancelled|postponed|rescheduled)\b",
                         normalize(v)) for v in fields.values()):
            return None
        return {"city": city, "publication_authorized": False,
                "proof_mode": "billetweb_calendar_visible_city_review.v1"}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


def independently_linked_location(edition, today, *, fetch=fetch_public_html, diagnostic=None):
    """Reprove a vendor location from a signed edition, without trusting leads.

    Caller must supply an already published, signed edition. An exact
    current Event.offers.url or an explicit year-labelled ticket anchor with
    the matching edition slug on its freshly fetched official page is eligible.
    No private URL, guessed vendor path, profile search or saved HTML accepted.
    This contract is still review-only; it grants no publication authority.
    """
    if diagnostic is None:
        diagnostic = {}
    # A caller may reuse a diagnostic object for another independent check.
    for field in ("fetch_failure", "http_status", "dated_reservation_links"):
        diagnostic.pop(field, None)
    diagnostic.update(outcome="INELIGIBLE", structured_links=0, dated_visible_links=0)
    if not isinstance(edition, dict):
        return None
    site = edition.get("officialSite")
    start, end = event_date(edition.get("startDate")), event_date(edition.get("endDate"))
    try:
        day = date.fromisoformat(today)
        if (not site or safe_public_url(site) != site or provider_for_host(urlsplit(site).hostname)
                or not start or not end or not day <= start <= end
                or edition.get("cancelled") is True):
            return None
        diagnostic["outcome"] = "OFFICIAL_FETCH_OR_PARSE_FAILED"
        root = fetch(site)
        # Reject ambiguity rather than choosing one seller arbitrarily.
        links = structured_offer_links(root, site, edition,
                                       lambda url: safe_public_url(url) == url, limit=2)
        visible = visible_year_ticket_links(root, site, edition,
                                            lambda url: safe_public_url(url) == url)
        reservation = visible_dated_reservation_links(
            root, site, edition, lambda url: safe_public_url(url) == url)
        targets = {link["ticket_url"] for link in links} | set(visible) | set(reservation)
        diagnostic.update(structured_links=len(links), dated_visible_links=len(visible))
        if reservation:
            diagnostic["dated_reservation_links"] = len(reservation)
        if len(targets) != 1:
            diagnostic["outcome"] = "NO_EDITION_LINK" if not targets else "AMBIGUOUS_EDITION_LINK"
            return None
        target = next(iter(targets))
        if safe_public_url(target) != target:
            return None
        diagnostic["outcome"] = "VENDOR_FETCH_FAILED"
        # Expose only fixed categories and a validated HTTP status. Never
        # include response text, exception messages, headers or vendor URLs.
        # This is observability, not permission to retry a blocked request
        # or bypass the bounded HTTPS transport.
        try:
            vendor_html = fetch(target)
        except OfficialHTTPStatusError as exc:
            diagnostic["fetch_failure"] = "HTTP_STATUS"
            if type(exc.status_code) is int and 100 <= exc.status_code <= 599:
                diagnostic["http_status"] = exc.status_code
            return None
        except OfficialHTMLSizeError:
            diagnostic["fetch_failure"] = "HTML_SIZE_LIMIT"
            return None
        except TimeoutError:
            diagnostic["fetch_failure"] = "TIMEOUT"
            return None
        except UnicodeError:
            diagnostic["fetch_failure"] = "ENCODING"
            return None
        except OSError:
            diagnostic["fetch_failure"] = "TRANSPORT"
            return None
        except (ValueError, TypeError, KeyError, RecursionError):
            diagnostic["fetch_failure"] = "REJECTED_OR_INVALID_RESPONSE"
            return None
        diagnostic["outcome"] = "VENDOR_EXACT_LOCATION_UNPROVEN"
        location = provider_edition_location(vendor_html, edition)
        if location is None:
            return None
        diagnostic["outcome"] = "EXACT_LOCATION_PROOF"
        return {"source_url": site, "ticket_url": target,
                "edition_location_review_only": location,
                "publication_authorized": False}
    except (OSError, TimeoutError, ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        return None


def provider_conflict_reason(snapshot, official_observation=None):
    """Private safety veto, not a vendor confirmation or ticket proof.

    Only an exact event/date vendor JSON-LD match can trigger a veto.
    HTTP errors, JavaScript-only pages and missing structured stock are
    unknown: none of them mean sold out or in stock.
    """
    if not isinstance(snapshot, dict):
        return None
    result = snapshot.get("result")
    if result == "SENSITIVE_REVIEW":
        return "VENDOR_SENSITIVE_REVIEW"
    if result == "CONFLICT":
        return "VENDOR_STRUCTURED_CONFLICT"
    if result != "EXPLICIT_CATEGORY_HINTS" or not isinstance(official_observation, dict):
        return None
    official = official_observation.get("ticket_categories")
    vendor = snapshot.get("categories_review_only")
    if not isinstance(official, list) or not isinstance(vendor, list):
        return None
    from structured_evidence import normalize
    named = {
        normalize(item["category"]): item["availability"]
        for item in official
        if isinstance(item, dict) and isinstance(item.get("category"), str)
        and isinstance(item.get("availability"), str)
    }
    for item in vendor:
        if not isinstance(item, dict):
            continue
        category, availability = item.get("category"), item.get("availability")
        if not isinstance(category, str) or not isinstance(availability, str):
            continue
        key = normalize(category)
        if key in named and named[key] != availability:
            return "CATEGORY_DISAGREEMENT"
    return None
