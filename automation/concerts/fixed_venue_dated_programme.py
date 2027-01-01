"""Discover individual dated cards from a reviewed fixed-venue mixed programme.

The venue is only the venue claimed by the registered organizer; no authority
over publication, musical genre, address, coordinates, or a complete bill.
This reader consumes the already fetched index, no supplementary requests.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections import Counter
from urllib.parse import urljoin, urlsplit

import promoter_agendas as visible

PROFILE = "fixed_venue_dated_programme_review"
KIND = "official_fixed_venue_programme_review"
LABEL = "official_fixed_venue_dated_card_review"


def source_matches(source):
    if (not isinstance(source, dict) or source.get("adapter") != PROFILE
            or source.get("kind") != KIND or source.get("publish_automatically") is not False
            or source.get("priority") != "P2"
            or not all(isinstance(source.get(k), str) and source[k].strip()
                       for k in ("id", "url", "name", "city", "department", "detailPathPrefix"))
            or not re.fullmatch(r"/[a-z0-9-]+/", source["detailPathPrefix"])):
        return False
    try:
        index = urlsplit(source["url"])
        return (index.scheme == "https" and index.hostname is not None
                and "." in index.hostname and index.netloc == index.hostname
                and not index.query and not index.fragment)
    except ValueError:
        return False


def detail_url(raw, source):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 500 or any(ord(c) < 33 for c in raw):
        return None
    try:
        raw_path = urlsplit(raw).path
        if "%" in raw_path or any(part in (".", "..") for part in raw_path.split("/")):
            return None
        p = urlsplit(urljoin(source["url"], raw))
        index = urlsplit(source["url"])
        prefix = source["detailPathPrefix"]
        if (p.scheme != "https" or p.netloc != index.netloc or p.query or p.fragment
                or not re.fullmatch(re.escape(prefix) + r"[a-z0-9]+(?:-[a-z0-9]+)*/", p.path)
                or p.geturl() == source["url"]):
            return None
        return p.geturl()
    except ValueError:
        return None


def date_label(text):
    m = re.fullmatch(r"(\d{1,2}) ([a-z]+) (20\d{2})", visible.key(text))
    if m is None or m[2] not in visible.FRENCH_MONTHS:
        return None
    try:
        return dt.date(int(m[3]), visible.FRENCH_MONTHS.index(m[2])+1, int(m[1]))
    except ValueError:
        return None


def index_candidates(html, final, source, today):
    if not source_matches(source) or final != source["url"] or type(today) is not dt.date:
        return []
    try:
        root = visible.tree(html)
        cards = [n for n in root.nodes() if n.tag == "article"]
        if len(cards) > visible.MAX_CARDS:
            return []
    except (ValueError, TypeError, RecursionError):
        return []
    found = []
    for card in cards:
        nodes = list(card.nodes())
        if any(n.tag == "article" for n in nodes):
            continue
        headers = [n for n in nodes if n.tag == "header"]
        dates = [n for n in nodes if n.tag == "h4"]
        if (len(headers) != 1 or len(dates) != 1 or date_label(dates[0].text()) is None
                or visible.SENSITIVE.search(card.text())):
            continue
        headings = [n for n in headers[0].nodes() if n.tag in ("h2", "h3")]
        if len(headings) != 1:
            continue
        anchors = [n for n in headings[0].nodes() if n.tag == "a"]
        if len(anchors) != 1:
            continue
        a = anchors[0]
        url = detail_url(a.attrs.get("href"), source)
        title = a.text()
        day = date_label(dates[0].text())
        if (not url or a.text() != headings[0].text() or not 2 <= len(title) <= 350
                or day < today or re.search(r"\b(?:ballet|atelier|conference|formation|reunion)\b",
                                             visible.key(title))):
            continue
        # The programme explicitly separates co-billed names with spaced
        # hyphens, but do not split a compound 'featuring' artist name.
        # These remain unverified labels, not encyclopedia identities.
        sold_out = bool(re.search(r"\s+-\s+complet$", title, re.I))
        names_title = re.sub(r"\s+-\s+complet$", "", title, flags=re.I)
        labels = [x.strip() for x in re.split(r"\s+(?:-|–|—|\+)\s+", names_title)]
        if (not 1 <= len(labels) <= 12 or any(not 2 <= len(x) <= 160 for x in labels)
                or len({visible.key(x) for x in labels}) != len(labels)
                or any(visible.key(x) in visible.UNKNOWN_BILL_LABELS or not visible.key(x) for x in labels)):
            continue
        identity = hashlib.sha256((url+"|"+day.isoformat()).encode()).hexdigest()[:24]
        found.append({"candidateId":"fixed-programme:"+identity,"source":LABEL,
                      "sourceUrl":url,"sourcePage":final,"eventDetailUrl":url,
                      "date":day.isoformat(),"name":names_title,"leadArtist":labels[0],
                      "artistNamesToVerify":labels,"venue":source["name"],"city":source["city"],
                      "department":source["department"],"venueAddressToVerify":True,
                      "coordinatesToVerify":True,"classification":[],"genreToConfirm":True,
                      "lineupToConfirm":True,"officialDetailFound":False,
                      "soldOutAsAnnounced":sold_out,
                      "sourceConfidence":"Official dated programme card; confirm individual event, bill, genre and location",
                      "publicationAllowed":False,"reviewRequired":True})
    # Conflicting titles or dates at the same detail URL are not independent events.
    counts=Counter(r["sourceUrl"] for r in found)
    return [r for r in found if counts[r["sourceUrl"]] == 1]
