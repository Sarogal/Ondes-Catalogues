"""Read the visible Bataclan bill on already-fetched official detail pages.

This corroborates discovery hints only: a visible name is not a typed schema.org
performer, a certified genre, a physical address or a publisher attestation.
"""
import datetime as dt
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import promoter_agendas as visible

SOURCE_ID = "official-20261217-bataclan-paris"
AGENDA = "https://www.bataclan.fr/programmation/"
DETAIL = re.compile(r"/evenement/[a-z0-9]+(?:-[a-z0-9]+)*_20\d{2}-\d{2}-\d{2}/?")
DATE = re.compile(r"(?:(\w+)\s+)?(\d{1,2})\s+(\w+)(?:\s+(20\d{2}))?")
STATUS = "https://schema.org/EventScheduled"


def source_matches(source):
    return (isinstance(source, dict) and source.get("id") == SOURCE_ID
            and source.get("url") == AGENDA and source.get("name") == "Le Bataclan"
            and source.get("city") == "Paris" and source.get("department") == "75"
            and source.get("publish_automatically") is False)


def detail_url(url):
    if not isinstance(url, str) or not 1 <= len(url) <= 500:
        return False
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.netloc == "www.bataclan.fr"
                and not p.query and not p.fragment
                and DETAIL.fullmatch(p.path) is not None)
    except ValueError:
        return False


def detail_links(links):
    # Both spellings occur; the slash variant must not consume a second slot.
    return list(dict.fromkeys(url.rstrip("/") for url in links if detail_url(url)))


def unique(nodes, predicate):
    result = [node for node in nodes if predicate(node)]
    if len(result) != 1:
        raise ValueError("Ambiguous event-local markup")
    return result[0]


def direct(node, tag):
    return [child for child in node.children
            if isinstance(child, visible.Node) and not child.hidden and child.tag == tag]


def printed_date_matches(text, expected):
    m = DATE.fullmatch(visible.key(text))
    if not m:
        return False
    weekday, day, month, year = m.groups()
    expected_weekday = visible.FRENCH_WEEKDAYS[expected.weekday()]
    return (int(day) == expected.day
            and month == visible.FRENCH_MONTHS[expected.month - 1]
            and (year is None or int(year) == expected.year)
            and (weekday is None or weekday in {expected_weekday, expected_weekday[:3]}))


def schema_date(raw):
    value = raw.get("startDate")
    if not isinstance(value, str):
        raise ValueError("Missing date")
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", value):
        return dt.date.fromisoformat(value)
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing time zone")
    return stamp.astimezone(ZoneInfo("Europe/Paris")).date()


def visible_bill(html, url, source, raw, today):
    if (not source_matches(source) or not detail_url(url)
            or type(today) is not dt.date or not isinstance(raw, dict)
            or raw.get("eventStatus") != STATUS
            or not isinstance(html, str) or not 0 < len(html) <= 1_000_000):
        return None
    try:
        place = raw.get("location")
        address = place.get("address") if isinstance(place, dict) else None
        if (not isinstance(address, dict)
                or visible.venue_key(place.get("name")) != "bataclan"
                or visible.key(address.get("addressLocality")) != "paris"
                or visible.key(address.get("addressCountry")) not in {"fr", "france"}):
            return None
        date = schema_date(raw)
        if date < today:
            return None
        root = visible.tree(html)
        main = unique(root.nodes(), lambda n: n.tag == "main" and n.has("modal_content"))
        hero = unique(main.nodes(), lambda n: n.tag == "div" and n.has("a-landing")
                      and any(c.tag == "h1" for c in n.nodes()))
        title = unique(hero.nodes(), lambda n: n.tag == "h1" and n.has("uppercase"))
        group = unique(hero.nodes(), lambda n: title in direct(n, "h1"))
        head = visible.explicit_labels(title.text())
        if not head or len(head) != 1:
            return None
        lists = direct(group, "ul")
        if len(lists) > 1:
            return None
        names = head[:]
        if lists:
            entries = direct(lists[0], "li")
            if not entries:
                return None
            for entry in entries:
                m = re.fullmatch(r"\+\s*(.+)", entry.text())
                labels = visible.explicit_labels(m[1]) if m else None
                if not labels or len(labels) != 1:
                    return None
                names.extend(labels)
        bill = visible.explicit_labels(" + ".join(names))
        if not bill:
            return None
        # The structured Event title may contain either the headliner or
        # the entire bill. A different artist is never silently overwritten.
        raw_names = visible.explicit_labels(raw.get("name"))
        if not raw_names or [visible.key(n) for n in raw_names] not in (
                [visible.key(n) for n in head], [visible.key(n) for n in bill]):
            return None
        # The printed date is outside the title group, in the same event
        # header. URL suffixes are intentionally NOT used as date evidence.
        date_node = unique(main.nodes(), lambda n: n.tag == "div"
                           and n.has("o-h6") and n.has("sm:o-h5")
                           and DATE.fullmatch(visible.key(n.text())) is not None)
        if not printed_date_matches(date_node.text(), date):
            return None
        if visible.SENSITIVE.search(hero.text()):
            return None
        return date.isoformat(), bill
    except (ValueError, TypeError, RecursionError, KeyError, OverflowError):
        return None


def enrich(record, html, url, source, raw, today):
    # Existing typed performer evidence is never replaced by visible text.
    if not isinstance(record, dict) or record.get("structuredPerformerProof") != "missing_review_only":
        return None
    result = visible_bill(html, url, source, raw, today)
    if not result or record.get("date") != result[0]:
        return None
    # Keep the existing identity/source route and private review boundary.
    # This field is informational and is NOT an official named-bill proof.
    return {**record, "leadArtist": " + ".join(result[1]),
            "visibleBillNames": result[1],
            "visibleBillEvidenceScope": "bataclan_event_header_review_only",
            "sourceUrl": url, "sourcePage": url,
            "lineupToConfirm": True, "publicationAllowed": False,
            "reviewRequired": True}
