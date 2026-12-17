"""Strict organizer-page JSON-LD offer links for festival ticket review only.

The organizer's registered officialSite is the sole provenance. Provider URLs
only enter a private lead report: they NEVER establish stock, ticket prices or
publication permission. This reader makes no HTTP requests.
"""
from urllib.parse import urljoin, urlsplit

from official_ticket_links import provider_for_host
from structured_evidence import StructuredData, event_date, event_objects, root_name

SENSITIVE = {"eventcancelled", "eventpostponed", "eventrescheduled"}


def structured_offer_links(html, organizer_url, edition, permitted_url, limit=6):
    """Accept an offer.url only when the event name and date range are exact."""
    if (not isinstance(html, str) or len(html) > 650_000
            or not permitted_url(organizer_url) or not isinstance(edition, dict)
            or not 1 <= limit <= 12):
        return []
    start = event_date(edition.get("startDate"))
    end = event_date(edition.get("endDate")) or start
    target = root_name(edition.get("name", ""))
    if not start or not end or end < start or len(target) < 5:
        return []

    parser = StructuredData()
    parser.feed(html)
    seen, result = set(), []
    inspected = 0
    for document in parser.documents[:25]:
        for event in event_objects(document):
            inspected += 1
            if inspected > 100:
                return []
            if root_name(event.get("name", "")) != target:
                continue
            first = event_date(event.get("startDate"))
            last = event_date(event.get("endDate")) or first
            if first != start or last != end:
                continue
            status = str(event.get("eventStatus") or "").rsplit("/", 1)[-1].casefold()
            if status in SENSITIVE:
                continue
            offers = event.get("offers", [])
            if isinstance(offers, dict):
                offers = [offers]
            if not isinstance(offers, list) or len(offers) > 40:
                continue
            for offer in offers:
                if not isinstance(offer, dict):
                    continue
                raw = offer.get("url")
                if not isinstance(raw, str) or not 0 < len(raw) <= 2048:
                    continue
                if any(ord(character) < 32 for character in raw):
                    continue
                try:
                    candidate = urljoin(organizer_url, raw.strip())
                    parsed = urlsplit(candidate)
                    vendor = provider_for_host(parsed.hostname)
                except (TypeError, ValueError):
                    continue
                if not vendor or not permitted_url(candidate):
                    continue
                clean = parsed._replace(query="", fragment="").geturl()
                if not permitted_url(clean) or parsed.path in ("", "/") or clean in seen:
                    continue
                seen.add(clean)
                result.append({
                    "ticket_url": clean,
                    "provider": vendor,
                    "verification_status": "LINK_ONLY",
                    "publication_authorized": False,
                    "link_origin": "schema_org_offer_url",
                })
                if len(result) >= limit:
                    return result
    return result


def visible_year_ticket_links(html, organizer_url, edition, permitted_url):
    """Explicit current-year ticket label and matching event slug, discovery only.

    The vendor still has to independently prove the full signed date range
    and event identity. Never accept a generic ticket button or hidden link.
    """
    import re
    from source_qualification import Anchors
    from structured_evidence import normalize, artist_key
    if (not isinstance(html, str) or not 0 < len(html) <= 650_000
            or not isinstance(edition, dict) or not permitted_url(organizer_url)):
        return []
    start = event_date(edition.get("startDate"))
    end = event_date(edition.get("endDate"))
    brand = artist_key(root_name(edition.get("name", "")))
    if not start or not end or start.year != end.year or len(brand) < 5:
        return []
    class VisibleTickets(Anchors):
        def handle_starttag(self, tag, attrs):
            style = dict(attrs).get("style") or ""
            if re.search(r"visibility\s*:\s*hidden", style, re.I):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)
    parser = VisibleTickets()
    parser.feed(html)
    parser.close()
    found = set()
    for raw, label, _ in parser.anchors:
        if not re.fullmatch(r"(?:billetterie|tickets|ticket office|billets)\s+" +
                            str(start.year), normalize(label)):
            continue
        if not isinstance(raw, str) or not 0 < len(raw) <= 500:
            continue
        try:
            url = urljoin(organizer_url, raw)
            parts = urlsplit(url)
            slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
            if (not provider_for_host(parts.hostname) or not permitted_url(url)
                    or "%" in parts.path or ".." in parts.path.split("/")
                    or not re.fullmatch(r"[A-Za-z0-9-]+", slug)
                    or artist_key(slug) != brand + str(start.year)):
                continue
            found.add(url)
        except (ValueError, TypeError, UnicodeError):
            continue
    return sorted(found)[:2]



def visible_dated_reservation_links(html, organizer_url, edition, permitted_url):
    """Discover a numbered edition's ticket button after a signed one-day date.

    Not an authorization or an event proof. Only a unique, visible, explicitly
    named current-year event URL on a known seller qualifies; no guessed path,
    shortened URL, private token or other edition. The provider must still
    independently establish the identity, exact dates and location.
    """
    import re
    from source_qualification import Anchors
    from structured_evidence import normalize
    if (not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000
            or not isinstance(edition, dict) or not permitted_url(organizer_url)):
        return []
    start = event_date(edition.get("startDate"))
    end = event_date(edition.get("endDate"))
    if (not start or start != end or edition.get("cancelled") is True
            or edition.get("status") in ("Annulé", "Reporté")):
        return []
    name = edition.get("name")
    if not isinstance(name, str) or not re.fullmatch(r".+ 20[2-4]\d", name):
        return []
    brand = root_name(name)
    if (len(brand.replace(" ", "")) < 8
            or not name.endswith(" " + str(start.year))
            or not str(edition.get("slug", "")).endswith("-" + str(start.year))):
        return []
    months = ("janvier", "fevrier", "mars", "avril", "mai", "juin",
              "juillet", "aout", "septembre", "octobre", "novembre", "decembre")
    date_text = f"{start.day} {months[start.month - 1]} {start.year}"

    class VisibleReservation(Anchors):
        def handle_starttag(self, tag, attrs):
            if (tag in ("nav", "footer", "header", "aside")
                    or re.search(r"visibility\s*:\s*hidden",
                                 dict(attrs).get("style") or "", re.I)):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)

    # Read visible paragraphs separately: the date cannot come from script,
    # metadata or a menu linking to an archived edition.
    from html.parser import HTMLParser
    class Paragraphs(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack, self.parts, self.blocks = [], None, []

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            hidden = (bool(self.stack and self.stack[-1][1]) or
                      tag in ("nav", "footer", "header", "aside", "head", "script",
                              "style", "noscript", "template", "svg", "iframe")
                      or "hidden" in a or a.get("aria-hidden") == "true"
                      or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                   a.get("style") or "", re.I))
            if tag not in Anchors.VOID:
                self.stack.append((tag, bool(hidden)))
            if tag == "p" and not hidden:
                self.parts = []

        def handle_data(self, data):
            if self.parts is not None and not (self.stack and self.stack[-1][1]):
                self.parts.append(data)

        def handle_endtag(self, tag):
            if tag == "p" and self.parts is not None:
                self.blocks.append(normalize(" ".join(self.parts)))
                self.parts = None
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    del self.stack[i:]
                    break
    try:
        p = Paragraphs()
        p.feed(html)
        p.close()
        announcements = [b for b in p.blocks if re.search(
            r"\b(?:preparez vous pour le|rendez vous le|aura lieu le|se tiendra le)\s+"
            + re.escape(date_text) + r"\b", b)]
        if not announcements or any(re.search(
                r"\b(?:annule|annulee|reporte|reportee|cancelled|postponed)\b", b)
                for b in p.blocks):
            return []
        # Every explicitly announced one-day date must agree.
        calendar = set(re.findall(
            r"\b(?:preparez vous pour le|rendez vous le|aura lieu le|se tiendra le)\s+"
            r"(\d{1,2} (?:" + "|".join(months) + r") 20[2-4]\d)\b",
            " ".join(p.blocks)))
        if calendar != {date_text}:
            return []
        a = VisibleReservation()
        a.feed(html)
        a.close()
        found = set()
        for raw, label, _ in a.anchors:
            if normalize(label) not in ("click ici pour reserver", "cliquez ici pour reserver",
                                        "clique ici pour reserver",
                                        "reserver", "reserver vos billets", "reserver votre billet"):
                continue
            if (not isinstance(raw, str) or not 0 < len(raw) <= 500
                    or any(c in raw for c in ("%", "\\", "?", "#"))
                    or ".." in urlsplit(raw).path.split("/")):
                continue
            url = urljoin(organizer_url, raw)
            parts = urlsplit(url)
            slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
            if (not provider_for_host(parts.hostname) or not permitted_url(url)
                    or not re.fullmatch(r"[a-zA-Z0-9-]+", slug)):
                continue
            if re.fullmatch(re.escape(brand) + " " + str(start.year) +
                            r"(?: [1-9]\d{0,2}(?:e|eme) edition)?", normalize(slug)):
                found.add(url)
        return sorted(found)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return []
