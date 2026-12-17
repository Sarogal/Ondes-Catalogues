"""Read a visible single-session Drupal event, currently scoped to Bal Chavaux.

Discovery only. A committed source and visible room name do not establish
physical coordinates or publisher authority. No requests are issued here.
"""
import datetime as dt
import hashlib
import re
from urllib.parse import urlsplit

import promoter_agendas as visible

SOURCE_ID = "official-20261217-bal-chavaux-montreuil"
ORIGIN = "https://balchavaux.fr"
AGENDA = ORIGIN + "/agenda"
SOURCE_LABEL = "balchavaux_official_detail_review"
MAX_HTML = 1_000_000
# Only explicit performer-local parenthetical genre tags, not mentions of
# influences, record labels, associated groups or another show.
GENRES = {
    "death metal": "Death Metal", "hardcore": "Hardcore",
    "hardcore punk": "Hardcore Punk", "metalcore": "Metalcore",
    "thrash metal": "Thrash Metal", "black metal": "Black Metal",
    "heavy metal": "Heavy Metal", "punk rock": "Punk Rock",
    "doom metal": "Doom Metal", "grindcore": "Grindcore",
}
CANCEL = re.compile(r"\b(?:annule|annulee|annulation|reporte|reportee|report|cancelled|canceled|postponed|rescheduled)\b")


def source_matches(source):
    return (isinstance(source, dict) and source.get("id") == SOURCE_ID
            and source.get("url") == AGENDA and source.get("name") == "Bal Chavaux"
            and source.get("city") == "Montreuil" and source.get("department") == "93"
            and source.get("publish_automatically") is False)


def detail_url(url):
    if not isinstance(url, str) or len(url) > 500:
        return False
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.netloc == "balchavaux.fr"
                and not parts.query and not parts.fragment
                and re.fullmatch(r"/agenda/[a-z0-9]+(?:-[a-z0-9]+)*/?", parts.path)
                is not None)
    except ValueError:
        return False


def unique(nodes, predicate):
    found = [n for n in nodes if predicate(n)]
    if len(found) != 1:
        raise ValueError("Expected one visible event field")
    return found[0]


def session_day(node):
    a = node.attrs
    month = visible.key(a.get("data-month"))
    year, day = a.get("data-year"), a.get("data-day")
    if (month not in visible.FRENCH_MONTHS
            or not isinstance(year, str) or not re.fullmatch(r"20\d{2}", year)
            or not isinstance(day, str) or not re.fullmatch(r"\d{1,2}", day)):
        raise ValueError("Incomplete session date")
    date = dt.date(int(year), visible.FRENCH_MONTHS.index(month) + 1, int(day))
    weekday = visible.FRENCH_WEEKDAYS[date.weekday()]
    if visible.key(a.get("data-day-name")) != weekday:
        raise ValueError("Session weekday mismatch")
    descendants = list(node.nodes())
    fields = {}
    for kind in ("day", "month", "year", "day-name"):
        fields[kind] = unique(descendants, lambda n: n.has("lb_session-start-date-" + kind)).text()
    if (not fields["day"].isdigit() or int(fields["day"]) != date.day
            or fields["year"] != year
            or visible.key(fields["month"]) not in {month, visible.key(a.get("data-month-short"))}
            or visible.key(fields["day-name"]) not in {weekday, visible.key(a.get("data-day-name-short"))}
            or not month.startswith(visible.key(fields["month"]))
            or not weekday.startswith(visible.key(fields["day-name"]))):
        raise ValueError("Printed session date differs")
    return date


def named_genres(editorial, names):
    # The leading strong label must be an exact member of this event's bill.
    # Require separate printed headings for all names before using any tags.
    keys = {visible.key(n) for n in names}
    seen, genres = set(), []
    for p in (n for n in editorial.nodes() if n.tag == "p"):
        children = [c for c in p.children if not isinstance(c, str) or c.strip()]
        if not children or isinstance(children[0], str) or children[0].tag != "strong":
            continue
        heading = visible.key(children[0].text())
        if heading not in keys:
            continue
        seen.add(heading)
        rest = visible.clean(" ".join(c.text() if isinstance(c, visible.Node) else c
                                      for c in children[1:]
                                      if not isinstance(c, visible.Node) or not c.hidden))
        m = re.match(r"^\(([^,()]{2,100})(?:,[^()]*)?\)", rest)
        if not m:
            continue
        tags = [visible.key(x) for x in m[1].split("/")]
        if tags and all(t in GENRES for t in tags):
            for tag in tags:
                if GENRES[tag] not in genres:
                    genres.append(GENRES[tag])
    return genres if seen == keys else []


def candidate(html, url, source, today):
    if (not source_matches(source) or not detail_url(url)
            or type(today) is not dt.date or not isinstance(html, str)
            or not 0 < len(html) <= MAX_HTML):
        return None
    try:
        root = visible.tree(html)
        article = unique(root.nodes(), lambda n: n.tag == "article"
                         and n.has("node--type-evenement") and n.has("node--view-mode-full"))
        nodes = list(article.nodes())
        if CANCEL.search(visible.key(article.text())):
            return None
        title = unique(nodes, lambda n: n.tag == "h1").text()
        names = visible.explicit_labels(title)
        if not names or len(names) < 2:
            return None  # singleton headings can be show names; no guessing.
        room = unique(nodes, lambda n: n.has("evt-location-location")).text()
        if visible.key(room) != visible.key(source["name"]):
            return None
        sessions = [n for n in nodes if n.has("lb_session-accordion-item")]
        if len(sessions) != 1:
            return None  # no multi-session extrapolation.
        date = session_day(unique(sessions[0].nodes(), lambda n: n.has("lb_session-date")))
        if date < today:
            return None
        editorial = unique(nodes, lambda n: n.has("field--name-field-editorial"))
        genres = named_genres(editorial, names)
        if not genres:
            return None  # no independent named genre context in visible page.
        cid = "balchavaux:" + hashlib.sha256(
            (url.rstrip("/") + "|" + date.isoformat()).encode("utf-8")).hexdigest()[:24]
        return {
            "candidateId": cid, "source": SOURCE_LABEL,
            "sourcePage": AGENDA, "sourceUrl": url, "eventDetailUrl": url,
            "date": date.isoformat(), "name": title, "leadArtist": " + ".join(names),
            "venue": source["name"], "city": source["city"],
            "department": source["department"], "classification": genres,
            "genreEvidenceScope": "visible_named_artist_parenthesis_review_only",
            "officialDetailFound": True, "genreToConfirm": True,
            "lineupToConfirm": True, "venueAddressToVerify": True,
            "coordinatesToVerify": True, "localTime": None,
            "sourceConfidence": "Visible first-party session; independent location, artist and publication review required",
            "publicationAllowed": False, "reviewRequired": True,
        }
    except (ValueError, TypeError, RecursionError):
        return None
