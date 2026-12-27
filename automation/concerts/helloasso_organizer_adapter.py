"""Bounded organizer-owned HelloAsso listing and event evidence (review only).

No checkout, account, API, social scraping or publisher approval. A public
association index authorizes only links within its reviewed event slug scope.
"""
from datetime import date
import hashlib
import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from event_site_microdata import _Tree, _visible_text
from triage import words

PROFILE = "helloasso_organizer_index_review"
HOST = "www.helloasso.com"
MONTHS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()
GENRE = re.compile(r"\b(metalcore|deathcore|metal|punk|hard rock|grindcore|stoner|thrash)\b")
REJECT = re.compile(r"\b(annulee?|annulation|reportee?|reporte|cancelled|postponed|benevoles?|benevolat|adhesion|don|vente|atelier|loto|repas|formation|reunion)\b")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,158}[a-z0-9]")
MAX_DETAILS = 3


def scope(source):
    if source.get("adapter") != PROFILE or source.get("publish_automatically") is not False:
        return None
    url = source.get("url")
    try:
        p = urlsplit(url)
        m = re.fullmatch(r"/associations/([a-z0-9-]{2,45})", p.path)
        if (p.scheme == "https" and p.netloc == HOST and m
                and not p.query and not p.fragment):
            return p.path + "/evenements/"
    except (ValueError, TypeError):
        pass
    return None


def scoped_url(source, url):
    prefix = scope(source)
    try:
        p = urlsplit(url)
        return bool(prefix and p.scheme == "https" and p.netloc == HOST
                    and not p.query and not p.fragment
                    and p.path.startswith(prefix)
                    and SLUG.fullmatch(p.path[len(prefix):]))
    except (ValueError, TypeError):
        return False


def tree(html):
    if not isinstance(html, str) or not 0 < len(html) <= 1_000_000:
        raise ValueError("invalid bounded HelloAsso page")
    parser = _Tree()
    parser.feed(html)
    parser.close()
    return parser.root


def walk(node):
    if not node.visible or "visually-hidden" in node.attrs.get("class", "").split():
        return
    yield node
    for child in node.children:
        yield from walk(child)


def matching(node, cls=None, tag=None):
    return [n for n in walk(node) if (tag is None or n.tag == tag)
            and (cls is None or cls in n.attrs.get("class", "").split())]


def one(node, cls=None, tag=None):
    nodes = matching(node, cls, tag)
    if len(nodes) != 1:
        raise ValueError("missing or ambiguous HelloAsso field")
    return nodes[0]


def text(node):
    return _visible_text(node)


def listing(html, actual, source, today):
    if actual != source.get("url") or not scope(source):
        raise ValueError("unreviewed organizer index")
    root = tree(html)
    if words(text(one(root, tag="h1"))) != words(source.get("name")):
        raise ValueError("organizer index identity mismatch")
    result, conflicts = {}, set()
    for card in matching(root, "ActionLink-Event", "a"):
        url = urljoin(actual, card.attrs.get("href", ""))
        if not scoped_url(source, url):
            continue
        try:
            title = text(one(card, tag="h3"))
            # Scope to the card's title and explicitly dated card, never its
            # general association description (e.g. volunteer recruitment).
            if REJECT.search(words(title)) or not GENRE.search(words(title)):
                continue
            dates = [text(n) for n in matching(card, "Number", "p")
                     if re.fullmatch(r"Le \d{2}/\d{2}/20\d{2}", text(n))]
            if len(dates) != 1:
                continue
            d, m, y = map(int, dates[0][3:].split("/"))
            when = date(y, m, d)
            if when >= today:
                item = (title, when)
                if url in result and result[url] != item:
                    conflicts.add(url)
                result[url] = item
        except (ValueError, TypeError):
            continue
    return {url: item for url, item in result.items() if url not in conflicts}


def detail(html, url, source, today, expected):
    if not scoped_url(source, url):
        raise ValueError("unreviewed individual ticket page")
    root = tree(html)
    header = one(root, "CampaignHeader")
    title = text(one(header, "CampaignHeader--Title", "h1"))
    organizer = one(header, "CampaignHeader--Subtitle", "h2")
    link = one(organizer, tag="a")
    if (urljoin(url, link.attrs.get("href", "")) != source["url"]
            or words(text(link)) != words(source["name"])):
        raise ValueError("organizer detail identity mismatch")
    if REJECT.search(words(text(header))) or words(title) != words(expected[0]):
        raise ValueError("event title changed or cancellation/irrelevance")
    genre = GENRE.search(words(title))
    if genre is None:
        raise ValueError("no event-specific genre")
    raw_date = text(one(header, "CampaignHeader--Date"))
    m = re.fullmatch(r"Le (\d{1,2}) ([a-z]+) (20\d{2})(?:, a partir de (\d{1,2})h(\d{2})?)?",
                     unicodedata.normalize("NFKD", raw_date).encode("ascii", "ignore").decode(),
                     re.IGNORECASE)
    if not m:
        raise ValueError("no explicit single event date")
    when = date(int(m[3]), MONTHS.index(m[2].lower()) + 1, int(m[1]))
    if when != expected[1] or when < today:
        raise ValueError("date disagreement or expired event")
    local_time = None
    if m[4] is not None:
        h, minute = int(m[4]), int(m[5] or 0)
        if h > 23 or minute > 59:
            raise ValueError("invalid advertised time")
        local_time = f"{h:02d}:{minute:02d}"
    place = one(root, "CardAddress--Location")
    venue = text(one(place, "CardOrganization--Title"))
    address = [text(n) for n in matching(place, "CardAddress--Address", "p")]
    if len(address) != 3 or words(address[2]) != "france":
        raise ValueError("unverified French location")
    postal = re.fullmatch(r"(\d{5}) (.{2,100})", address[1])
    if not postal or not 3 <= len(venue) <= 100 or not 3 <= len(address[0]) <= 160:
        raise ValueError("incomplete named location")
    dept = postal[1][:3] if postal[1].startswith(("97", "98")) else postal[1][:2]
    if dept == "20":
        raise ValueError("ambiguous Corsican department")
    # Explicit numbered metal/punk night followed by a printed named bill.
    # Unknown naming styles are retained as event-title leads, not artist IDs.
    head = re.fullmatch(r"(?:Soir[ée]e|Concert)\s+(?:METAL|PUNK|METALCORE|HARD ROCK)\s*#?\s*\d*\s*[:–-]?\s*(.+)", title, re.I)
    artists = []
    if head:
        parts = [s.strip() for s in re.split(r"\s*(?:,|\s+et\s+|\s+\+\s+)\s*", head[1], flags=re.I)]
        if (1 <= len(parts) <= 12 and all(2 <= len(s) <= 100 for s in parts)
                and len({words(s) for s in parts}) == len(parts)):
            artists = parts
    if not artists:
        raise ValueError("no explicit named bill")
    tiers = []
    for tier in matching(root, "CampaignTierWrapper"):
        try:
            label = text(one(tier, "tier-item-description__title"))
            raw = text(one(tier, "tier-item-price"))
            if not 1 <= len(label) <= 120:
                continue
            if re.fullmatch(r"(?:\d{1,4}(?:[,.]\d{2})?\s*€|Gratuit)", raw, re.I):
                tiers.append({"label": label, "advertisedPrice": raw})
        except ValueError:
            continue
        if len(tiers) == 20:
            break
    return {
        "candidateId": "helloasso-organizer:" + hashlib.sha256(url.encode()).hexdigest()[:24],
        "source": "organizer_official_event_detail",
        "sourceRole": "organizer_official", "organizerSourceId": source["organizerSourceId"],
        "sourcePage": "https://" + HOST + scope(source),
        "organizerIndexUrl": source["url"], "sourceUrl": url, "eventDetailUrl": url,
        "ticketUrl": url, "name": title, "leadArtist": artists[0],
        "artistNamesToVerify": artists, "artistId": None,
        "date": when.isoformat(), "localTime": local_time,
        "timeMeaning": "horaire annoncé par la billetterie, portes ou début non établi",
        "venue": venue, "city": postal[2], "department": dept,
        "postalCode": postal[1], "streetAddress": address[0],
        "ticketOffersReviewOnly": tiers, "classification": [genre.group(1)],
        "genreToConfirm": True, "officialDetailFound": True,
        "festivalContext": bool(re.search(r"\b(festival|fest)\b", words(title))),
        "sourceConfidence": "Billetterie de l’organisateur ; contrôle indépendant requis",
        "publicationAllowed": False, "reviewRequired": True,
    }


def scan(html, actual, source, today, scan_slot, *, allow, fetch):
    links = listing(html, actual, source, today)
    ordered = sorted(links)
    if ordered:
        offset = ((today.toordinal() * 3 + scan_slot) * MAX_DETAILS) % len(ordered)
        ordered = (ordered[offset:] + ordered[:offset])[:MAX_DETAILS]
    stats = {"eventLinksFound": len(links), "attempted": 0, "detailPagesRead": 0,
             "held": 0, "publicationAllowed": False, "method": PROFILE}
    rows = []
    for url in ordered:
        stats["attempted"] += 1
        try:
            if not allow(url):
                stats["held"] += 1
                continue
            page, final = fetch(url, timeout=12, cap=1_000_000)
            if final != url:
                raise ValueError("redirected detail")
            stats["detailPagesRead"] += 1
            rows.append(detail(page, url, source, today, links[url]))
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            stats["held"] += 1
    return rows, stats
