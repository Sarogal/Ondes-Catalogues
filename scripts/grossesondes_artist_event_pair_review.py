"""Bounded read-only artist/festival reciprocal link research.

No arbitrary CLI URLs, redirects, provider reads, catalogue writes or
publication authority. Artist candidate provenance is a separate concern.
"""
from datetime import date
import re
import ssl
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from dns_pinned_https import fetch_public_html, OfficialHTTPStatusError, DNSPinnedHTTPSConnection
from official_programme_sitemap import MAX_ROBOTS
from grossesondes_existing_official_updates import page, home_matches_edition, fold
from grossesondes_external_poster_review import exact_root_dates, titled_future_announcement
from grossesondes_artist_event_location_review import _safe, artist_event_location_review
from grossesondes_official_html_edition import CANCEL, fold as calendar_fold

AGENT = "GrossesOndesOrganizerDomainResearch"


def read_robots_status(url):
    """Fixed HTTPS robots endpoint; status-only diagnostic on failure."""
    if not _safe(url) or urlsplit(url).path != "/robots.txt":
        raise ValueError("Invalid robots endpoint")
    conn = DNSPinnedHTTPSConnection(urlsplit(url).hostname, port=443,
                                    timeout=8, context=ssl.create_default_context())
    try:
        conn.request("GET", "/robots.txt", headers={
            "User-Agent": AGENT + "/1.0", "Accept": "text/plain",
            "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if response.status != 200:
            raise OfficialHTTPStatusError(response.status)
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            return "ROBOTS_ENCODING_REJECTED", None
        if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/plain":
            return "ROBOTS_MIME_REJECTED", None
        data = response.read(MAX_ROBOTS + 1)
        if len(data) > MAX_ROBOTS:
            return "ROBOTS_SIZE_REJECTED", None
        return "ROBOTS_READ", data
    finally:
        conn.close()


def robots_verdict(url, reader):
    """Explain a hold without relaxing the existing access policy."""
    result = {"outcome": "ROBOTS_UNAVAILABLE", "allowed": False}
    try:
        if not _safe(url):
            return result
        root = "https://" + urlsplit(url).hostname + "/robots.txt"
        body = reader(root)
        if isinstance(body, tuple) and len(body) == 2:
            status, body = body
            if status != "ROBOTS_READ":
                if status in ("ROBOTS_ENCODING_REJECTED", "ROBOTS_MIME_REJECTED",
                              "ROBOTS_SIZE_REJECTED"):
                    result["outcome"] = status
                return result
        if not isinstance(body, bytes) or not 0 < len(body) <= MAX_ROBOTS:
            return result
        content = body.decode("utf-8", errors="strict")
        if "\x00" in content or any(ord(c) < 32 and c not in "\t\r\n" for c in content):
            result["outcome"] = "ROBOTS_INVALID"
            return result
        if not re.search(r"(?im)^\s*user-agent\s*:\s*\S+", content):
            # RFC 9309 permits zero groups. For this research lane accept
            # ONLY an explicit, same-origin sitemap-only policy (plus
            # comments), not arbitrary text, an empty body or orphan rules.
            from official_programme_sitemap import valid_xml_url
            records = [line.split("#", 1)[0].strip() for line in content.splitlines()]
            records = [line for line in records if line]
            matches = [re.fullmatch(r"Sitemap\s*:\s*(\S+)", line, re.I)
                       for line in records]
            if (records and all(m is not None and valid_xml_url(m[1])
                                and urlsplit(m[1]).hostname == urlsplit(url).hostname
                                for m in matches)):
                result.update(outcome="ROBOTS_SITEMAP_ONLY_ALLOWED", allowed=True)
            else:
                result["outcome"] = "ROBOTS_INVALID"
            return result
        parser = RobotFileParser(root)
        parser.parse(content.splitlines())
        allowed = parser.can_fetch(AGENT, url)
        result.update(outcome="ROBOTS_ALLOWED" if allowed else "ROBOTS_DISALLOWED",
                      allowed=allowed)
        return result
    except OfficialHTTPStatusError as exc:
        result.update(outcome="ROBOTS_HTTP_STATUS", http_status=exc.status_code)
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        pass
    return result


def explicit_edition_ticket_links(site, parsed, year):
    """Only links on the organizer's current page, labelled and dated."""
    links = set()
    for href, label in parsed.links[:300]:
        if not isinstance(href, str) or not 0 < len(href) <= 500:
            continue
        try:
            target = urljoin(site, href)
            if (not _safe(target) or target == site
                    or urlsplit(target).hostname != urlsplit(site).hostname):
                continue
            words = fold(label)
            path = fold(urlsplit(target).path)
            years = set(re.findall(r"\b20[2-4]\d\b", words + " " + path))
            if (years == {str(year)} and re.search(
                    r"\b(?:billetterie|tickets|reserver)\b", words)
                    and re.search(r"\b(?:billetterie|tickets|reservation)\b", path)):
                links.add(target)
        except (ValueError, TypeError, UnicodeError):
            continue
    return links if len(links) <= 5 else set()


def review_pair(row, artist_site, event_url, today, *, fetch=fetch_public_html,
                robots_reader=read_robots_status):
    """A two-page research check on one explicitly nominated candidate.

    No claim that artist_site is official. A positive result is only evidence
    that the nominated page agrees with the signed organizer's current date
    and links back to a dated ticket route on its site.
    """
    report = {"outcome": "INELIGIBLE", "html_reads": 0, "robots_checks": 0,
              "artist_identity_authenticated": False,
              "event_location_confirmed": False, "publication_authorized": False}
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
                or row.get("status") in ("Annulé", "Reporté")):
            return report
        def read(url, label):
            report["robots_checks"] += 1
            verdict = robots_verdict(url, robots_reader)
            report[label.lower() + "_robots"] = verdict
            if not verdict["allowed"]:
                report["outcome"] = label + "_ROBOTS_HELD"
                return None
            report["html_reads"] += 1
            report["outcome"] = label + "_HTML_UNAVAILABLE"
            return fetch(url, max_redirects=0)
        root = read(site, "ORGANIZER")
        if root is None:
            return report
        parsed = page(root)
        report["outcome"] = "ORGANIZER_EDITION_UNPROVEN"
        if (not (home_matches_edition(parsed, row, today)
                 or titled_future_announcement(root, parsed, row))
                or not exact_root_dates(parsed, row)
                or any(CANCEL.search(calendar_fold(b["text"])) for b in parsed.blocks)):
            return report
        links = explicit_edition_ticket_links(site, parsed, begin.year)
        if not links:
            report["outcome"] = "NO_DATED_ORGANIZER_TICKET_LINK"
            return report
        html = read(event_url, "ARTIST")
        if html is None:
            return report
        proof = artist_event_location_review(row, artist_site, event_url, html, links, today)
        report["outcome"] = ("ARTIST_LOCATION_BACKLINK_REVIEW_ONLY" if proof
                             else "ARTIST_DETAIL_UNPROVEN")
        # Never log the exact address, OCR, coordinates or candidate URL.
        return report
    except OfficialHTTPStatusError as exc:
        report["http_status"] = exc.status_code
        return report
    except (OSError, ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
        return report
