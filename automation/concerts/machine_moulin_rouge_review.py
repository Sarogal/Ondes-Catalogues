"""Read the registered La Machine du Moulin Rouge concert cards and details.

Discovery only: the initial index already exposes dated concert cards. The usual
three detail probes may corroborate a bill, never create publication authority.
No network reads, genre inference, coordinates, or performance time inference.
"""
import datetime as dt
import hashlib
import re
from urllib.parse import urljoin, urlsplit

import promoter_agendas as visible

SOURCE_ID = "official-20261217-machine-moulin-rouge-paris"
AGENDA = "https://www.lamachinedumoulinrouge.com/agenda/?typevt=concert"
LABEL = "machine_moulin_rouge_official_review"
MAX_CARDS = 300
DATE = re.compile(r"(20\d{2}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})")
DISPLAY_DATE = re.compile(r"(\w+)\s+(\d{2})/(\d{2})", re.I)


def source_matches(source):
    return (isinstance(source, dict) and source.get("id") == SOURCE_ID
            and source.get("url") == AGENDA
            and source.get("name") == "La Machine du Moulin Rouge"
            and source.get("city") == "Paris" and source.get("department") == "75"
            and source.get("publish_automatically") is False)


def detail_url(raw):
    if (not isinstance(raw, str) or not 1 <= len(raw) <= 500
            or any(ord(c) < 33 for c in raw)):
        return None
    try:
        p = urlsplit(urljoin(AGENDA, raw))
        if (p.scheme != "https" or p.netloc != "www.lamachinedumoulinrouge.com"
                or p.query or p.fragment
                or not re.fullmatch(r"/evenement/[a-z0-9]+(?:-[a-z0-9]+)*/?", p.path)):
            return None
        return p.geturl().rstrip("/") + "/"
    except ValueError:
        return None


def detail_links(links):
    return list(dict.fromkeys(url for raw in links if (url := detail_url(raw))))


def unique(nodes, predicate):
    result = [node for node in nodes if predicate(node)]
    if len(result) != 1:
        raise ValueError("Ambiguous event-local field")
    return result[0]


def node_id(node, value):
    return node.attrs.get("id") == value


def article_matches(node):
    return (node.tag == "article" and node.has("type-evenement")
            and node.has("typevt-concert") and node.has("lieu-central")
            and node.has("status-publish"))


def event_day(node):
    # WordPress prints the local civil date in datetime and the weekday/day/month
    # next to it. Do not interpret the offset or exact start/end time as a
    # musical performance. A conflicting weekday or date remains unqualified.
    value = node.attrs.get("datetime")
    m = DATE.fullmatch(value or "")
    if not m:
        raise ValueError("Missing complete date")
    dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    day = dt.date.fromisoformat(m[1])
    printed = DISPLAY_DATE.fullmatch(node.text())
    if (not printed or visible.key(printed[1]) not in {
            visible.FRENCH_WEEKDAYS[day.weekday()], visible.FRENCH_WEEKDAYS[day.weekday()][:3]}
            or int(printed[2]) != day.day or int(printed[3]) != day.month):
        raise ValueError("Printed date differs")
    return day


def bill_names(title):
    # The explicitly unannounced final support slot is not an artist.
    title = visible.clean(title)
    parts = title.split(" + ")
    support = None
    if len(parts) > 1 and visible.key(parts[-1]) in {"guest", "guests", "tba", "a confirmer"}:
        support = parts.pop()
    names = visible.explicit_labels(" + ".join(parts))
    if not names:
        raise ValueError("Ambiguous bill")
    return names, support


def date_and_type(container):
    nodes = list(container.nodes())
    time = unique(nodes, lambda n: n.tag == "time")
    kind = unique(nodes, lambda n: node_id(n, "tyevtagenda"))
    if visible.key(kind.text()) != "concert":
        raise ValueError("Not a concert")
    return event_day(time)


def record(url, title, names, support, date, source, detailed=False):
    key = hashlib.sha256((url + "|" + date.isoformat()).encode()).hexdigest()[:24]
    row = {
        "candidateId": "machine-moulin-rouge:" + key, "source": LABEL,
        "sourcePage": AGENDA, "sourceUrl": url, "eventDetailUrl": url,
        "date": date.isoformat(), "name": title, "leadArtist": " + ".join(names),
        "venue": source["name"], "city": source["city"], "department": source["department"],
        # The published venue's existing commune-centre coordinates are
        # indicative. Central is a room of this venue, not a new venue.
        "venueAddressToVerify": True, "coordinatesToVerify": True,
        "localTime": None, "classification": [], "genreToConfirm": True,
        "lineupToConfirm": True, "structuredPerformerProof": "missing_review_only",
        "visibleBillNames": names,
        "visibleBillEvidenceScope": ("machine_event_artist_sections_review_only" if detailed
                                     else "machine_index_title_review_only"),
        "officialDetailFound": detailed,
        "sourceConfidence": "Official concert card or detail; independent artist, genre and place review required",
        "publicationAllowed": False, "reviewRequired": True,
    }
    if support:
        row["unannouncedSupportLabel"] = support
    return row


def index_candidates(html, url, source, today):
    if not source_matches(source) or url != AGENDA or type(today) is not dt.date:
        return []
    try:
        root = visible.tree(html)
        index = unique(root.nodes(), lambda n: node_id(n, "alm-evenements-container"))
        cards = [n for n in index.nodes() if article_matches(n) and n.has("evenement-item")]
        if len(cards) > MAX_CARDS:
            return []
    except (ValueError, TypeError, RecursionError):
        return []
    rows, conflicts = {}, set()
    for card in cards:
        try:
            a = unique(card.nodes(), lambda n: n.tag == "a" and n.has("lkagenavt"))
            href = detail_url(a.attrs.get("href"))
            if not href or visible.SENSITIVE.search(a.text()):
                continue
            head = unique(a.nodes(), lambda n: node_id(n, "headevtagenda"))
            date = date_and_type(head)
            if date < today:
                continue
            title = unique(a.nodes(), lambda n: n.tag == "h2" and n.has("titevtagenda")).text()
            room = unique(a.nodes(), lambda n: node_id(n, "lieuevtagenda")).text()
            if visible.key(room) != "central":
                continue
            names, support = bill_names(title)
            row = record(href, title, names, support, date, source)
            prior = rows.get(href)
            if prior and prior != row:
                conflicts.add(href)
            rows[href] = row
        except (ValueError, TypeError, RecursionError):
            continue
    return [row for href, row in rows.items() if href not in conflicts]


def detail_candidate(html, url, source, today):
    href = detail_url(url)
    if not source_matches(source) or not href or type(today) is not dt.date:
        return None
    try:
        root = visible.tree(html)
        article = unique(root.nodes(), lambda n: article_matches(n) and not n.has("evenement-item"))
        header = unique(article.nodes(), lambda n: node_id(n, "leftheaderevt"))
        if visible.SENSITIVE.search(header.text()):
            return None
        title = unique(header.nodes(), lambda n: n.tag == "h1" and n.has("entry-title")).text()
        names, support = bill_names(title)
        headers = [n for n in header.nodes() if node_id(n, "headevtagenda")]
        primary = unique(headers, lambda n: not n.has("suiteinfosag"))
        secondary = unique(headers, lambda n: n.has("suiteinfosag"))
        date = date_and_type(primary)
        room = unique(secondary.nodes(), lambda n: node_id(n, "dateagenda")).text()
        if date < today or visible.key(room) != "central":
            return None
        group = unique(article.nodes(), lambda n: node_id(n, "lesartistes"))
        artists = [n for n in group.nodes() if n.has("unartiste")]
        seen = []
        for artist in artists:
            h = unique(artist.nodes(), lambda n: node_id(n, "headartiste"))
            label = unique(h.nodes(), lambda n: n.tag == "h2" and n.has("nomartiste")).text()
            if support and visible.key(label) == visible.key(support):
                continue
            seen.append(visible.key(label))
        if seen != [visible.key(n) for n in names]:
            return None
        return record(href, title, names, support, date, source, detailed=True)
    except (ValueError, TypeError, RecursionError):
        return None


def reconcile(index_row, detail_row):
    """Only concordant detail changes evidence; no conflicting title/date is adopted."""
    if index_row is None:
        return detail_row
    if detail_row is None:
        return index_row
    identity = ("sourceUrl", "date", "name", "leadArtist", "unannouncedSupportLabel")
    if all(index_row.get(k) == detail_row.get(k) for k in identity):
        return detail_row
    return {**index_row, "visibleBillConflict": True}
