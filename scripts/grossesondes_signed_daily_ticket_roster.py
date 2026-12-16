"""Additive artist evidence from a signed organizer-owned HelloAsso event.

The provider path ties the association and event to the signed catalogue.
The fresh ticket page itself must prove the current dates, identity and city.
Day-labelled comma lists must agree wherever repeated and contain the entire
previously signed lineup. Ambiguous plus-separated tails are left unresolved.
No private URLs, new network calls, ticket price or location changes.
"""
from datetime import date, timedelta
import re
from urllib.parse import urlsplit

from dns_pinned_https import safe_public_url
from grossesondes_official_html_edition import (
    CANCEL, MONTHS, MONTH_WORD, explicit_ranges, fold,
)
from grossesondes_reviewed_venue_city import blocks
from grossesondes_structured_edition import no_same_edition_jsonld_contradiction

DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
DAY_LIST = re.compile(
    r"^(?P<weekday>" + "|".join(DAYS) + r")\s+"
    r"(?P<day>\d{1,2})\s+(?P<month>" + MONTH_WORD + r")"
    r"(?:\s+(?P<year>20[2-4]\d))?\s*:?\s+(?P<body>.+)$", re.I)
PLACEHOLDER = {"a venir", "tba", "tbc", "coming soon", "prochainement"}
NON_ARTIST = re.compile(
    r"\b(?:animations?|ateliers?|stands?|restauration|food trucks?|"
    r"ouverture des portes|spectacle pour enfants|jeux pour enfants)\b")


def normalized(value):
    return " ".join(re.findall(r"[a-z0-9]+", fold(value).replace("œ", "oe").replace("æ", "ae")))


def identity(value):
    return normalized(value).replace(" ", "")


def brand(row):
    return re.split(r"\b20[2-4]\d\b", row["name"], maxsplit=1)[0].strip()


def signed_ticket_identity(row):
    """Return exact previously signed event URL and optional edition number."""
    try:
        site, source = row["officialSite"], row["source"]
        if (not isinstance(site, str) or safe_public_url(site) != site
                or not isinstance(source, str) or safe_public_url(source) != source
                or site == source or not isinstance(row.get("auditSources"), list)
                or site not in row["auditSources"] or source not in row["auditSources"]
                or not isinstance(row.get("lineup"), list) or not row["lineup"]
                or type(row.get("bands")) is not int or row["bands"] != len(row["lineup"])
                or row.get("cancelled") is True
                or normalized(row.get("status", "")) in ("annule", "reporte")
                or not isinstance(row.get("city"), str) or not row["city"].strip()):
            return None
        parsed = urlsplit(source)
        if parsed.hostname not in ("www.helloasso.com", "helloasso.com"):
            return None
        match = re.fullmatch(r"/associations/([a-z0-9-]+)/evenements/([a-z0-9-]+)/?",
                             parsed.path)
        if not match:
            return None
        organizer = re.sub(r"^association\s+", "", normalized(row["organizer"]))
        if len(organizer.replace(" ", "")) < 5 or identity(match[1]) != identity(organizer):
            return None
        name = identity(brand(row))
        event = identity(match[2])
        if len(name) < 8:
            return None
        if event == name or event == name + row["startDate"][:4]:
            return source, None
        # The number is not a date or permission by itself. It must be
        # explicitly repeated as an edition number on the fresh event page.
        suffix = re.fullmatch(r"(.+)-(\d{1,3})", match[2])
        if suffix and identity(suffix[1]) == name and 1 <= int(suffix[2]) <= 200:
            return source, int(suffix[2])
        return None
    except (KeyError, ValueError, TypeError):
        return None


def signed_daily_ticket_url(row):
    got = signed_ticket_identity(row)
    return got[0] if got else None


def signed_daily_ticket_roster(html, row, today, good_artist, *, diagnostic=None):
    """Return confirmed names only, with existing spellings kept for aliases."""
    if diagnostic is None:
        diagnostic = {}
    diagnostic.update(outcome="NOT_CHECKED", day_blocks=0, unique_days=0,
                      unambiguous_names=0, signed_names=0)
    def reject(reason):
        diagnostic["outcome"] = reason
        return []
    signed = signed_ticket_identity(row)
    if not signed:
        return reject("SIGNED_IDENTITY_REJECTED")
    try:
        first, last = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (not date.fromisoformat(today) <= first <= last
                or first.year != last.year or not 1 <= (last-first).days <= 7):
            return reject("SIGNED_DATES_REJECTED")
        name, city = normalized(brand(row)), normalized(row["city"])
        lines = blocks(html)
        if not lines:
            return reject("NO_VISIBLE_BLOCKS")
        # Bind the dates, event and city in a single visible edition statement.
        # The association is authenticated editorially by the already signed
        # provider URL; do not use a private lead or guess its event slug.
        relevant = []
        for line in lines:
            words = normalized(line)
            if (not re.search(r"\b" + re.escape(name) + r"\b", words)
                    or not re.search(r"\b" + re.escape(city) + r"\b", words)):
                continue
            dates = {(a,b) for _,_,a,b in explicit_ranges(line, first.year)}
            if dates:
                if dates != {(first,last)} or CANCEL.search(fold(line)):
                    return reject("CONFLICTING_EDITION_STATEMENT")
                relevant.append(words)
        if not relevant:
            return reject("NO_DATED_EDITION_STATEMENT")
        if signed[1] is not None and not any(re.search(
                r"\b" + str(signed[1]) + r"(?:e|eme|er|re)?\s+edition\b", line)
                for line in relevant):
            return reject("EDITION_NUMBER_UNPROVEN")
        if not no_same_edition_jsonld_contradiction(
                html, brand(row) + " " + str(first.year), first, last):
            return reject("STRUCTURED_EDITION_CONFLICT")
        per_day = {}
        for line in lines:
            # Only a complete day-labelled paragraph, not a random
            # date mention, ticket heading or substring from a biography.
            match = DAY_LIST.fullmatch(line)
            if not match or "," not in match["body"]:
                continue
            diagnostic["day_blocks"] += 1
            day = date(first.year, MONTHS[fold(match["month"])], int(match["day"]))
            if (match["year"] not in (None, str(first.year))
                    or DAYS[day.weekday()] != fold(match["weekday"])
                    or not first <= day <= last or CANCEL.search(fold(line))):
                return reject("DAY_LABEL_CONFLICT")
            names = []
            for token in match["body"].split(","):
                token = token.strip()
                plain = normalized(token)
                if plain in PLACEHOLDER:
                    continue
                # A plus can delimit an extra activity or artist, or be
                # part of a name. Do not decide by guessing either side.
                if re.search(r"\s\+\s", token):
                    continue
                if (not plain or NON_ARTIST.search(plain)
                        or re.search(r"[:;!?]", token)):
                    return reject("UNSAFE_BILLING_TOKEN")
                artist = good_artist(token)
                if not artist:
                    return reject("ARTIST_LABEL_REJECTED")
                names.append(artist)
            keys = tuple(identity(n) for n in names)
            if not 2 <= len(keys) <= 40 or len(set(keys)) != len(keys):
                return reject("INVALID_DAY_ROSTER")
            if day in per_day and keys != per_day[day][0]:
                return reject("CONFLICTING_REPEATED_DAY")
            per_day.setdefault(day, (keys, names))
            diagnostic["unique_days"] = len(per_day)
        expected_days = {first + timedelta(days=n) for n in range((last-first).days+1)}
        if set(per_day) != expected_days:
            return reject("INCOMPLETE_DAY_COVERAGE")
        known = {identity(n): n for n in row["lineup"]}
        diagnostic["signed_names"] = len(known)
        if len(known) != len(row["lineup"]):
            return reject("SIGNED_ALIAS_COLLISION")
        result = {}
        for day in sorted(per_day):
            for artist in per_day[day][1]:
                artist_key = identity(artist)
                result.setdefault(artist_key, known.get(artist_key, artist))
        diagnostic["unambiguous_names"] = len(result)
        if not set(known) <= set(result):
            return reject("SIGNED_ROSTER_NOT_CONTAINED")
        if not len(known) < len(result) <= 150:
            return reject("NO_ADDITIVE_ROSTER")
        # Do not advertise a complete roster: unresolved plus tails and
        # future announcements are deliberately outside the proof.
        diagnostic["outcome"] = "PROVEN_ADDITIVE_ROSTER"
        return list(result.values())
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return reject("INVALID_ROSTER_INPUT")
