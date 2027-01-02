"""Private, explicit compact puppetry schedules from visible official-page HTML.

A month/year followed by enumerated calendar days and clocks is not a
continuous date range. No weekday recurrence, end time or permission inferred.
"""
from datetime import date, datetime
import re
import unicodedata

from proof import norm
from ptitesondes_family_national_source_preflight import _Visibility
from ptitesondes_family_activity_classification import (
    ADULT_ONLY, MUSICAL, PUPPET_NON_SHOW, PUPPET_TITLE,
)
from ptitesondes_primary_editorial import primary_out_of_scope

MAX_HTML = 350_000
MAX_SLOTS = 120
MONTHS = {m: i for i, m in enumerate((
    "janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet",
    "aout", "septembre", "octobre", "novembre", "decembre"), 1)}
MONTH = re.compile(r"(" + "|".join(MONTHS) + r") (20[0-9]{2})\s*:?")
DAYS = r"[0-9]{1,2}(?:\s*(?:,| et )\s*[0-9]{1,2})*"
CLOCK = r"(?:[01]?[0-9]|2[0-3])(?:\s*h\s*(?:[0-5][0-9])?|:[0-5][0-9])"
LINE = re.compile(r"(" + DAYS + r")\s+a\s+(" + CLOCK + r"(?:\s+et\s+" + CLOCK + r")*)")
PUPPET = re.compile(r"\b(?:spectacles? de (?:marionnettes?|guignol)|"
                    r"theatre de marionnettes?|marionnettistes?)\b")
FAMILY = re.compile(r"\b(?:jeune public|pour (?:les )?enfants|pour (?:les )?familles|"
                    r"en famille|tout public des [0-9]{1,2} ans|petits et grands)\b")
RESTRICTED = re.compile(r"\b(?:annule(?:e|s|es)?|annulation|reporte(?:e|s|es)?|"
                        r"interdit aux moins de [0-9]{1,2} ans|"
                        r"a partir de 18 ans|des 18 ans|18 ans et plus|"
                        r"reserve(?:e|s|es)? aux scolaires|scolaires uniquement)\b")


def _fold(text):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", text).casefold()
                           if not unicodedata.combining(c)).split())


class _MainSchedule(_Visibility):
    BLOCKS = {"h1", "h2", "h3", "h4", "p", "li"}

    def __init__(self):
        super().__init__()
        self.main_depths = set()
        self.main_count = 0
        self.active = None
        self.blocks = []
        self.invalid = False

    def handle_starttag(self, tag, attrs):
        attrs = list(attrs)
        if tag in {"header", "footer", "nav", "aside"}:
            attrs.append(("hidden", ""))
        hidden = super().handle_starttag(tag, attrs)
        if hidden:
            return
        if tag == "main" or (tag in {"div", "section"} and dict(attrs).get("role") == "main"):
            self.main_count += 1
            self.main_depths.add(len(self.elements) - 1)
        if self.main_depths and tag in self.BLOCKS:
            if self.active is not None:
                self.invalid = True
            self.active = (tag, len(self.elements) - 1, [])
        if tag == "br" and self.active:
            self.active[2].append("\n")

    def handle_data(self, data):
        if self.active is not None and not self._hidden():
            self.active[2].append(data)

    def handle_endtag(self, tag):
        if (self.active is not None and self.active[0] == tag
                and self.active[1] == len(self.elements) - 1 and not self._hidden()):
            _, _, words = self.active
            for line in "".join(words).splitlines():
                if _fold(line):
                    self.blocks.append((tag, _fold(line)))
            self.active = None
            if len(self.blocks) > 500:
                raise ValueError("compact_schedule_too_many_blocks")
        super().handle_endtag(tag)
        self.main_depths = {d for d in self.main_depths if d < len(self.elements)}


def compact_puppet_sessions(html, title, *, venue=None):
    """Return exact date/start claims only, never sessions or admission rights."""
    if (type(html) is not str or type(title) is not str or not 1 <= len(title) <= 300
            or not 1 <= len(html.encode("utf-8")) <= MAX_HTML):
        return None
    try:
        page = _MainSchedule()
        page.feed(html)
        page.close()
        if page.invalid or page.main_count != 1 or page.active is not None:
            return None
        headings = [norm(v) for tag, v in page.blocks if tag == "h1"]
        name = norm(title)
        if headings != [name]:
            return None
        body = norm(" ".join(v for _, v in page.blocks))
        if venue is not None:
            v = norm(venue)
            if not v or not re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", body):
                return None
        if (PUPPET_NON_SHOW.search(name) or MUSICAL.search(name)
                or primary_out_of_scope(title, body[:5000])
                or ADULT_ONLY.search(body) or RESTRICTED.search(body)
                or not FAMILY.search(body)
                or not PUPPET.search(body)
                or not (PUPPET_TITLE.search(name) or re.search(
                    r"\b(?:spectacles? de marionnettes?|theatre de marionnettes?)\b", body))):
            return None
        month_year = None
        slots = set()
        found_month = False
        for tag, value in page.blocks:
            marker = MONTH.fullmatch(value)
            if marker:
                if found_month and not slots:
                    return None
                month_year = (MONTHS[marker[1]], int(marker[2]))
                found_month = True
                continue
            if month_year is None:
                continue
            line = LINE.fullmatch(value)
            if not line:
                # Any non-schedule block ends a month group; no borrowing
                # clocks from tariffs, other shows or prose.
                month_year = None
                continue
            if tag not in ("p", "li"):
                return None
            month, year = month_year
            for day in re.findall(r"[0-9]{1,2}", line[1]):
                day_iso = date(year, month, int(day)).isoformat()
                for clock in re.split(r"\s+et\s+", line[2]):
                    hh, mm = re.split(r"\s*h\s*|:", clock)
                    slot = (day_iso, f"{int(hh):02d}:{int(mm or '0'):02d}")
                    if slot in slots:
                        return None
                    slots.add(slot)
                    if len(slots) > MAX_SLOTS:
                        return None
        if not slots:
            return None
        return {"category_hint_only": "spectacle-jeunesse",
                "exact_start_claims": [{"date": d, "start_local": t} for d, t in sorted(slots)],
                "schedule_verified": False, "location_verified": False,
                "organizer_verified": False, "rights_reviewed": False,
                "publication_ready": False, "public_writes": 0}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


def compact_puppet_claim_count(html, lead, intervals):
    """Count corroborating exact starts for existing private OA candidates."""
    if (not isinstance(lead, dict) or not isinstance(lead.get("venue_unverified"), str)
            or not isinstance(intervals, list) or not 1 <= len(intervals) <= 800):
        return 0
    evidence = compact_puppet_sessions(html, lead.get("title"),
                                       venue=lead["venue_unverified"])
    if evidence is None:
        return 0
    slots = {(s["date"], s["start_local"]) for s in evidence["exact_start_claims"]}
    matches = set()
    for interval in intervals:
        try:
            if not isinstance(interval, dict) or set(interval) != {"begin", "end"}:
                return 0
            start = datetime.fromisoformat(interval["begin"])
            end = datetime.fromisoformat(interval["end"])
            if start.utcoffset() is None or end.utcoffset() is None or not start < end:
                return 0
            if start.second != 0 or start.microsecond != 0:
                continue
            key = (start.date().isoformat(), start.strftime("%H:%M"))
            if key in slots:
                matches.add(key)
        except (ValueError, TypeError, KeyError):
            return 0
    return len(matches)
