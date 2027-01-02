"""Private research of explicit immersive visit periods on already-read HTML.

A period is not a schedule of performances. No recurrence, opening day,
hours, location, authorship, rights or publication permission is inferred.
The caller supplies a safely fetched source; this parser never performs I/O.
"""
from datetime import date, timedelta
import re

from proof import norm
from proof_text import Visible
from ptitesondes_family_activity_classification import (
    ADULT_ONLY, propose_family_activity,
)
from ptitesondes_unlisted_visible_session_research import MONTH_LABELS

MAX_HTML = 350_000
MAX_PERIOD_DAYS = 366
MONTHS = {label: i for i, labels in enumerate(MONTH_LABELS, 1)
          for label in labels}
MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
DATE = r"(\d{1,2}) (" + MONTH + r"|\d{1,2}) (\d{4})"
PERIOD = re.compile(r"\bdu " + DATE + r" au " + DATE + r"\b")
RESTRICTED = re.compile(
    r"\b(?:evenement annule|parcours annule|exposition annulee|"
    r"interdit aux moins de 18 ans|a partir de 18 ans|18 ans et plus|"
    r"majeurs uniquement)\b"
)


def _date(day, month, year):
    return date(int(year), int(month) if month.isdigit() else MONTHS[month],
                int(day))


def immersive_period_hint(html, today):
    """Return one unverified date-range hint, or None when ambiguous.

    A multi-city index with distinct date ranges must be split into detail
    pages; we never associate one edition's dates with another's heading.
    """
    if (type(today) is not date or type(html) is not str
            or not 1 <= len(html.encode("utf-8")) <= MAX_HTML):
        return None
    parser = Visible()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return None
    body = norm(" ".join(parser.words))
    if ADULT_ONLY.search(body) or RESTRICTED.search(body):
        return None
    title = next((title for title in parser.headers + parser.titles
                  if propose_family_activity(title, body[:5000])
                  ["category_proposal"] == "parcours-immersif"), None)
    if not title:
        return None
    periods = set()
    for match in PERIOD.finditer(body):
        try:
            start = _date(*match.groups()[:3])
            end = _date(*match.groups()[3:])
        except (ValueError, KeyError, OverflowError):
            return None
        periods.add((start, end))
        if len(periods) > 1:
            return None
    if len(periods) != 1:
        return None
    start, end = periods.pop()
    if (start >= end or end < today or start > today + timedelta(days=184)
            or (end - start).days > MAX_PERIOD_DAYS):
        return None
    return {
        "title_hint": title, "category_hint_only": "parcours-immersif",
        "date_start_claim": start.isoformat(), "date_end_claim": end.isoformat(),
        "schedule_verified": False, "location_verified": False,
        "organizer_verified": False, "rights_reviewed": False,
        "publication_ready": False, "public_writes": 0,
    }
