"""Read the registered La Machine du Moulin Rouge concert cards and details.

The initial index already exposes dated concert cards. The usual three detail
probes may corroborate a bill. Existing signed individual URLs may also be
re-read by the independent published-lineup audit; no new authority is granted.
Discovery readers do not fetch. Recovery uses only the caller's bounded fetch.
No genre inference, coordinates, or performance time inference.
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


# Published surveillance is restricted to the existing public venue identity
# and a canonical individual first-party page. The earlier discovery profile
# remains review-only and is not a publisher approval.
VENUE_ID = "la-machine-du-moulin-rouge-paris"
_PROFILE = {"id": SOURCE_ID, "url": AGENDA, "name": "La Machine du Moulin Rouge",
            "city": "Paris", "department": "75", "publish_automatically": False}


def published_venue_matches(venue):
    return (isinstance(venue, dict) and venue.get("id") == VENUE_ID
            and all(venue.get(k) == _PROFILE[k] for k in ("name", "city", "department")))


def published_detail_url(event):
    if not isinstance(event, dict) or event.get("venueId") != VENUE_ID:
        return None
    url = event.get("officialUrl")
    canonical = detail_url(url)
    return canonical if canonical and canonical == url else None


def published_detail(html, event):
    """Fresh observation of the ORIGINAL bound detail only, not a URL transfer."""
    url = published_detail_url(event)
    if not url:
        return None
    # A moved date earlier than the published one remains reportable.
    return detail_candidate(html, url, _PROFILE, dt.date(2000, 1, 1))


def _known_aliases(event, artists):
    ids = event.get("artistIds")
    if (not isinstance(ids, list) or not ids or any(not isinstance(i, str) for i in ids)
            or len(ids) != len(set(ids))):
        return None
    groups = []
    for aid in ids:
        artist = artists.get(aid)
        if not isinstance(artist, dict) or not isinstance(artist.get("name"), str):
            return None
        aliases = artist.get("aliases") or []
        if not isinstance(aliases, list):
            return None
        names = {visible.key(n) for n in [artist["name"], *aliases]
                 if isinstance(n, str) and visible.key(n)}
        if not names or any(names & previous for previous in groups):
            return None
        groups.append(names)
    return groups


def _recovery_row(row):
    if (not isinstance(row, dict) or row.get("source") != LABEL
            or row.get("sourcePage") != AGENDA
            or row.get("publicationAllowed") is not False
            or row.get("reviewRequired") is not True
            or row.get("visibleBillConflict") is True
            or any(row.get(k) != _PROFILE[k] for k in ("city", "department"))
            or row.get("venue") != _PROFILE["name"]):
        return None
    url = row.get("sourceUrl")
    if not url or detail_url(url) != url or row.get("eventDetailUrl") != url:
        return None
    try:
        names, support = bill_names(row["name"])
    except (ValueError, KeyError, TypeError):
        return None
    if (names != row.get("visibleBillNames")
            or " + ".join(names) != row.get("leadArtist")
            or support != row.get("unannouncedSupportLabel")):
        return None
    if (row.get("visibleBillEvidenceScope") not in {
            "machine_event_artist_sections_review_only", "machine_index_title_review_only"}
            or type(row.get("officialDetailFound")) is not bool):
        return None
    return url, names


def source_recovery_hints(catalogue, discovery, today):
    """Reconcile legacy URLs against already-fetched SAME-DAY discovery only.

    This cannot change an approved URL or feed an additive lineup proposal.
    A non-unique match is not a source correction. No network request occurs.
    """
    from collections import Counter
    from zoneinfo import ZoneInfo
    if (not isinstance(discovery, dict)
            or discovery.get("schema") != "grossesondes.concert.discovery.v1"
            or discovery.get("publicationAllowed") is not False
            or discovery.get("automaticPublication") is not False
            or not isinstance(discovery.get("candidates"), list)
            or type(today) is not dt.date):
        return []
    try:
        stamp = dt.datetime.fromisoformat(discovery["generatedAt"].replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp.astimezone(ZoneInfo("Europe/Paris")).date() != today:
            return []
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    if not any(published_venue_matches(v) for v in catalogue["venues"]):
        return []
    artists = {a["id"]: a for a in catalogue["artists"]}
    events = catalogue["events"]
    attached = {e.get("officialUrl") for e in events if isinstance(e.get("officialUrl"), str)}
    rows_by_day = {}
    for row in discovery["candidates"]:
        parsed = _recovery_row(row)
        if parsed and isinstance(row.get("date"), str):
            rows_by_day.setdefault(row["date"], []).append((parsed, row))
    hints = []
    for event in events:
        if (event.get("venueId") != VENUE_ID or event.get("status") != "confirmed"
                or not isinstance(event.get("date"), str)
                or event["date"] < today.isoformat() or published_detail_url(event)):
            continue
        old_url = event.get("officialUrl")
        if not isinstance(old_url, str) or not old_url.startswith("https://"):
            continue
        groups = _known_aliases(event, artists)
        if not groups:
            continue
        matches = []
        for (url, names), row in rows_by_day.get(event["date"], []):
            keys = {visible.key(n) for n in names}
            if all(len(keys & aliases) == 1 for aliases in groups):
                matches.append((url, names, row))
        if len(matches) != 1:
            continue
        url, names, row = matches[0]
        if url in attached or old_url == url:
            continue
        hints.append({
            "eventId": event["id"], "date": event["date"], "venueId": VENUE_ID,
            "oldOfficialUrl": old_url, "candidateOfficialUrl": url,
            "observedNamedArtists": names,
            "detailPreviouslyCorroborated": row["officialDetailFound"],
            "state": "individual_source_recovery_review_only",
            "correctionAuthorized": False, "publicationAllowed": False,
        })
    # Never point two existing public identities at the same candidate page.
    counts = Counter(h["candidateOfficialUrl"] for h in hints)
    return [h for h in hints if counts[h["candidateOfficialUrl"]] == 1]


def recheck_source_recovery(catalogue, hint, today, *, fetch, cache):
    """Corroborate a recovered individual URL, without transferring authority.

    Only the same original published identities must remain present. New names
    may be observed, but neither a lineup nor a source correction is approved.
    The existing bounded fetch supplies its normal robots and origin checks.
    """
    result = {
        "eventId": hint["eventId"], "date": hint["date"],
        "venueId": hint["venueId"], "oldOfficialUrl": hint["oldOfficialUrl"],
        "candidateOfficialUrl": hint["candidateOfficialUrl"],
        "recheckedAt": today.isoformat(),
        "state": "held_unverifiable_recovered_source",
        "originalApprovalRequired": True,
        "correctionAuthorized": False, "publicationAllowed": False,
        "detailRechecked": False, "originalArtistIds": [], "officialNamedArtists": [],
    }
    try:
        # The hint is produced inside the same audit from today's discovery.
        # Independently bind it again to the existing public event and venue.
        matches = [e for e in catalogue["events"] if e.get("id") == hint["eventId"]]
        venues = [v for v in catalogue["venues"] if v.get("id") == VENUE_ID]
        if len(matches) != 1 or len(venues) != 1 or not published_venue_matches(venues[0]):
            return result
        event = matches[0]
        if (hint.get("state") != "individual_source_recovery_review_only"
                or hint.get("correctionAuthorized") is not False
                or hint.get("publicationAllowed") is not False
                or event.get("status") != "confirmed"
                or event.get("venueId") != hint["venueId"] or hint["venueId"] != VENUE_ID
                or event.get("date") != hint["date"] or event["date"] < today.isoformat()
                or event.get("officialUrl") != hint["oldOfficialUrl"]
                or published_detail_url(event)):
            return result
        url = hint["candidateOfficialUrl"]
        if (not url or detail_url(url) != url or url == event["officialUrl"]
                or any(e.get("officialUrl") == url for e in catalogue["events"])):
            return result
        artists = {a["id"]: a for a in catalogue["artists"]}
        aliases = _known_aliases(event, artists)
        if not aliases:
            return result
        # The recovered URL is read directly, never followed from arbitrary
        # HTML links. A failed or contradictory fresh page has no effect.
        row = detail_candidate(fetch(url, cache), url, _PROFILE, today)
        if not row or row.get("date") != event["date"]:
            return result
        names = row["visibleBillNames"]
        keys = {visible.key(n) for n in names}
        if not all(len(keys & group) == 1 for group in aliases):
            return result
        result.update(
            state="recovered_source_corroborated_review_only",
            detailRechecked=True, originalArtistIds=list(event["artistIds"]),
            officialNamedArtists=names,
        )
    except (ValueError, TypeError, OSError, TimeoutError, KeyError, IndexError, RecursionError):
        pass
    return result
