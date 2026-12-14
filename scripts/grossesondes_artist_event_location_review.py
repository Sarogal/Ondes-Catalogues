"""Review a single artist event-detail page linked to a signed festival.

Pure parser: no network, trust transfer, GPS, or publication. Caller must
separately qualify the artist identity and obtain the organizer's links
from its own fresh signed origin. An artist's gig time is not a festival time.
"""
from datetime import date
import re
from urllib.parse import urlsplit

from dns_pinned_https import safe_public_url
from grossesondes_existing_official_updates import _ArtistProfileContent, fold
from grossesondes_official_html_edition import fold as calendar_fold, CANCEL, MONTHS

MONTHS_FR = dict(MONTHS, janv=1, fevr=2, avr=4, juil=7,
                 sept=9, oct=10, nov=11, dec=12)
DATE = re.compile(r"(\d{1,2})\s+([a-z]+)\.?\s+(20[2-4]\d)"
                  r"(?:,\s*(?:[01]\d|2[0-3]):[0-5]\d)?")
POSTAL_CITY = re.compile(r"(.{2,180}),\s*(\d{5})\s+"
                         r"([A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’ -]{1,65}),\s*France",
                         re.I)


def _safe(url):
    try:
        p = urlsplit(url)
        return (isinstance(url, str) and safe_public_url(url) == url
                and p.scheme == "https" and p.port is None
                and not p.query and not p.fragment
                and not any(c in url for c in ("%", "\\"))
                and ".." not in p.path.split("/"))
    except (ValueError, TypeError, AttributeError):
        return False


def artist_event_location_review(row, artist_site, event_url, html, organizer_links, today):
    """Match one exact single-day festival and a same-origin organizer link.

    organizer_links are independently discovered navigation leads, not proof.
    No artist is authenticated or added to a lineup by this function.
    Returns a research observation only, never a catalogue patch.
    """
    try:
        site = row["officialSite"]
        begin = date.fromisoformat(row["startDate"])
        end = date.fromisoformat(row["endDate"])
        if (not all(_safe(u) for u in (site, artist_site, event_url))
                or urlsplit(artist_site).hostname != urlsplit(event_url).hostname
                or urlsplit(site).hostname.removeprefix("www.") ==
                   urlsplit(artist_site).hostname.removeprefix("www.")
                or artist_site == event_url or not date.fromisoformat(today) <= begin == end
                or row.get("cancelled") is True
                or row.get("status") in ("Annulé", "Reporté")
                or not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000
                or not isinstance(organizer_links, (list, tuple, set, frozenset))
                or len(organizer_links) > 20):
            return None
        name = fold(row["name"])
        brand = re.sub(r"\s+20[2-4]\d$", "", name)
        if len(brand.replace(" ", "")) < 8 or name not in (brand, brand + " " + str(begin.year)):
            return None
        allowed = {u for u in organizer_links if _safe(u)
                   and urlsplit(u).hostname == urlsplit(site).hostname
                   and u != site}
        if not allowed:
            return None
        parsed = _ArtistProfileContent()
        parsed.feed(html)
        parsed.close()
        blocks = parsed.blocks
        if any(CANCEL.search(calendar_fold(b["text"])) for b in blocks):
            return None
        titles = [b for b in blocks if b["tag"] == "h1"]
        if len(titles) != 1 or fold(titles[0]["text"]) not in (brand, brand + " " + str(begin.year)):
            return None
        if titles[0].get("scope") != "main":
            return None
        headings = [i for i, b in enumerate(blocks) if b["tag"] == "h2"
                    and fold(b["text"]) in ("heure et lieu", "date et lieu", "time and location")]
        if len(headings) != 1:
            return None
        idx = headings[0]
        if idx <= blocks.index(titles[0]) or len(blocks) < idx + 3:
            return None
        heading, when, where = blocks[idx:idx+3]
        if (when["tag"] != "p" or where["tag"] != "p"
                or any(b.get("scope") != "main" for b in (heading, when, where))):
            return None
        # Reject a second date/address paragraph inside the same section.
        if idx + 3 < len(blocks) and blocks[idx+3]["tag"] == "p":
            return None
        stamp = DATE.fullmatch(" ".join(calendar_fold(when["text"]).split()))
        if not stamp or stamp[2] not in MONTHS_FR:
            return None
        if date(int(stamp[3]), MONTHS_FR[stamp[2]], int(stamp[1])) != begin:
            return None
        address = POSTAL_CITY.fullmatch(" ".join(where["text"].split()))
        if not address:
            return None
        postal, city = address[2], address[3]
        if (not 1 <= int(postal[:2]) <= 95
                or postal[:2] == "20"
                or row.get("department") not in (None, "", postal[:2])
                or (row.get("city") and fold(row["city"]) != fold(city))
                or re.search(r"\b(?:cedex|sponsor|partenaire|parking|organisateur)\b",
                             fold(address[0] + " " + city))):
            return None
        # The explicit ticket action must point to a freshly discovered exact
        # organizer path. Footer links and unrelated anchors are insufficient.
        ticket_links = [u for u, label in parsed.links
                        if fold(label) in ("acheter des billets", "billetterie",
                                           "reserver", "tickets", "buy tickets")]
        if not ticket_links or len(set(ticket_links)) != 1 or ticket_links[0] not in allowed:
            return None
        return {"city": city, "postalCodeHint": postal, "eventDate": begin.isoformat(),
                "artistEventUrl": event_url, "organizerLink": ticket_links[0],
                "artistIdentityAuthenticated": False,
                "eventLocationConfirmed": False, "publicationAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
        return None
