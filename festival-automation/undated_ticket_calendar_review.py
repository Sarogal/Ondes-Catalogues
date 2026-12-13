"""Review-only calendar proof for an undated signed festival at its ticket seller.

No patch, price, geography or publication authority. A reciprocal visible
link and exact current-year full-pass title + date label on the same vendor
event URL are required. The caller shares its existing bounded vendor budget.
"""
from datetime import date
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from dns_pinned_https import safe_public_url
from official_ticket_links import provider_for_host
from source_qualification import Anchors


def _words(text):
    return " ".join(re.findall(r"[a-z0-9]+", "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(c))))


def _anchors(html, *, rendered=False):
    limit = 1_400_000 if rendered else 650_000
    if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= limit:
        return []
    class Visible(Anchors):
        def handle_starttag(self, tag, attrs):
            if re.search(r"visibility\s*:\s*hidden",
                         dict(attrs).get("style") or "", re.I):
                attrs = list(attrs) + [("hidden", None)]
            super().handle_starttag(tag, attrs)
    parser = Visible()
    parser.feed(html)
    parser.close()
    return parser.anchors


def _url(base, raw):
    if not isinstance(raw, str) or not 0 < len(raw) <= 500:
        return None
    if any(c in raw for c in ("%", "\\", "#", "?")):
        return None
    if ".." in urlsplit(raw).path.split("/"):
        return None
    url = urljoin(base, raw)
    return url if safe_public_url(url) == url else None


def _identity(edition, today):
    if (not isinstance(edition, dict) or edition.get("status") != "Dates à venir"
            or edition.get("cancelled") is True
            or edition.get("startDate") is not None
            or edition.get("endDate") is not None):
        return None
    name = edition.get("name")
    if not isinstance(name, str):
        return None
    m = re.fullmatch(r"(.+)\s+(20[2-4]\d)", name)
    if not m or not str(edition.get("slug", "")).endswith("-" + m[2]):
        return None
    brand, year = _words(m[1]), int(m[2])
    if len(brand.replace(" ", "")) < 8 or not today.year <= year <= today.year + 2:
        return None
    return brand, year


def undated_vendor_targets(edition, organizer_html, today, *, rendered=False):
    """Distinguish no visible seller from conflicting visible sellers.

    The isolated browser snapshot may be used for review only. Never read
    script state, hidden menu entries, arbitrary third-party or guessed URLs.
    None indicates an invalid input; an empty set means no visible target.
    """
    try:
        if not _identity(edition, date.fromisoformat(today)):
            return None
        site = edition.get("officialSite")
        if (not isinstance(site, str) or safe_public_url(site) != site
                or provider_for_host(urlsplit(site).hostname)):
            return None
        limit = 1_400_000 if rendered else 650_000
        if not isinstance(organizer_html, str) or not 0 < len(organizer_html.encode("utf-8")) <= limit:
            return None
        targets = set()
        for raw, label, _ in _anchors(organizer_html, rendered=rendered):
            if _words(label) not in ("billetterie", "billetterie en ligne",
                                      "billetterie officielle", "tickets",
                                      "ticket office", "acheter des billets"):
                continue
            url = _url(site, raw)
            if (url and provider_for_host(urlsplit(url).hostname)
                    and urlsplit(url).path not in ("", "/")):
                targets.add(url)
        return targets
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


def linked_undated_vendor(edition, organizer_html, today, *, rendered=False):
    targets = undated_vendor_targets(edition, organizer_html, today, rendered=rendered)
    return next(iter(targets)) if targets is not None and len(targets) == 1 else None


WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
DAY = r"(\d{1,2})/(\d{1,2})/(20[2-4]\d)"
RANGE = re.compile(r"du\s+(" + "|".join(WEEKDAYS) + r")\s+" + DAY
                   + r"\s+au\s+(" + "|".join(WEEKDAYS) + r")\s+" + DAY)


def reciprocal_vendor_date_review(edition, organizer_html, vendor_url,
                                  vendor_html, today, *, rendered_organizer=False):
    """Return date evidence for review only, never automatic publication."""
    try:
        now = date.fromisoformat(today)
        identity = _identity(edition, now)
        if (not identity or linked_undated_vendor(
                edition, organizer_html, today, rendered=rendered_organizer) != vendor_url):
            return None
        brand, year = identity
        site = edition["officialSite"]
        anchors = _anchors(vendor_html)
        # Exact registered homepage, not a social link or a similar hostname.
        # A legacy literal HTTP reference is never fetched, redirected, or
        # authorized as a destination. For review only, recognize it when
        # it is exactly the signed HTTPS homepage with only its scheme
        # changed AND the vendor visibly prints a separate HTTPS festival
        # charter URL on the same origin. The signed forward link remains
        # mandatory, as does independent full-pass calendar proof.
        official_refs = [raw for raw, label, _ in anchors
                         if _words(label) in ("site officiel", "official website")]
        if not official_refs:
            return None
        legacy = "http://" + site[len("https://"):]
        if any(_url(vendor_url, raw) != site and raw != legacy
               for raw in official_refs):
            return None
        if not any(_url(vendor_url, raw) == site for raw in official_refs):
            origin = urlsplit(site)
            if origin.path != "/" or not all(raw == legacy for raw in official_refs):
                return None
            if not any(
                    isinstance(raw, str) and raw == label.strip()
                    and _url(vendor_url, raw) == raw
                    and urlsplit(raw).hostname == origin.hostname
                    and urlsplit(raw).path.rstrip("/") in ("/charte", "/charter")
                    for raw, label, _ in anchors):
                return None
        groups = {}
        for raw, label, _ in anchors:
            url = _url(vendor_url, raw)
            if (not url or url == vendor_url or
                    urlsplit(url).hostname != urlsplit(vendor_url).hostname):
                continue
            groups.setdefault(url, []).append(label)
        claims = set()
        title = re.compile(re.escape(brand) + r" " + str(year)
                           + r" pass ([2-8]) jours")
        for url, labels in groups.items():
            durations = {int(m[1]) for label in labels
                         if (m := title.fullmatch(_words(label)))}
            if not durations:
                continue
            if len(durations) != 1:
                return None
            days = next(iter(durations))
            ranges = set()
            for label in labels:
                m = RANGE.fullmatch(" ".join(label.casefold().split()))
                if not m:
                    continue
                start = date(int(m[4]), int(m[3]), int(m[2]))
                end = date(int(m[8]), int(m[7]), int(m[6]))
                if (start.year != year or end.year != year or start <= now
                        or start.weekday() != WEEKDAYS.index(m[1])
                        or end.weekday() != WEEKDAYS.index(m[5])
                        or (end - start).days + 1 != days):
                    return None
                ranges.add((start, end))
            if len(ranges) != 1:
                return None
            start, end = next(iter(ranges))
            claims.add((url, start, end))
        if len(claims) != 1:
            return None
        event_url, start, end = next(iter(claims))
        return {"source_url": site, "ticket_url": vendor_url,
                "event_url": event_url, "startDate": start.isoformat(),
                "endDate": end.isoformat(), "publication_authorized": False,
                "proof_mode": "reciprocal-full-pass-calendar-review.v1"}
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        return None
