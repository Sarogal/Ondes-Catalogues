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


# A direct organizer-owned one-evening ticket can be the signed official
# source itself. Unlike the day-labelled multi-day route above, this lane
# verifies an existing partial bill and explicit currently available prices.
def direct_single_day_ticket_url(row, today):
    try:
        site = row["officialSite"]
        day = date.fromisoformat(row["startDate"])
        old = row["lineup"]
        if (safe_public_url(site) != site or row["source"] != site
                or site not in row["auditSources"] or
                date.fromisoformat(row["endDate"]) != day
                or not 0 <= (day-date.fromisoformat(today)).days <= 30
                or not isinstance(old, list) or not old
                or type(row["bands"]) is not int or row["bands"] != len(old)
                or len(old) > 40 or row.get("cancelled") is True
                or normalized(row.get("status", "")) in ("annule", "reporte")
                or not isinstance(row.get("venue"), str)
                or not row.get("city") or not row.get("venue").strip()):
            return None
        p = urlsplit(site)
        path = re.fullmatch(r"/associations/([a-z0-9-]+)/evenements/([a-z0-9-]+)/?", p.path)
        organizer = re.sub(r"^association\s+", "", normalized(row["organizer"]))
        if (p.hostname not in ("www.helloasso.com", "helloasso.com") or not path
                or len(identity(organizer)) < 5
                or identity(path[1]) != identity(organizer)):
            return None
        name = direct_ticket_brand(row)
        event = identity(path[2])
        full = identity(brand(row))
        if (len(identity(name)) < 8 or event not in (full, full + str(day.year))):
            return None
        return site
    except (KeyError, ValueError, TypeError, UnicodeError):
        return None


def direct_ticket_brand(row):
    # A signed numbered edition can keep its number in the URL while the
    # organizer replaces a title's edition punctuation with descriptive text.
    return re.sub(r"\s+[.#]\s*\d{1,3}$", "", brand(row)).strip()


def direct_ticket_note(old, names):
    """Only retire the precise old 'one headliner still expected' sentence."""
    raw = old.get("notes")
    signed = old.get("lineup")
    if (not isinstance(raw, str) or not isinstance(signed, list)
            or len(names) != len(signed) + 1):
        return raw
    words = {2: "deux", 3: "trois", 4: "quatre", 5: "cinq", 6: "six",
             7: "sept", 8: "huit", 9: "neuf", 10: "dix"}
    n = len(signed)
    pattern = (r"(?<!\S)(?:" + str(n) + ("|" + words[n] if n in words else "")
               + r") groupes nommés et une tête d[’']affiche supplémentaire encore à annoncer"
                 r" ; ne pas présenter la programmation comme complète\.(?=\s|$)")
    matches = list(re.finditer(pattern, raw, re.I))
    if len(matches) != 1:
        return raw
    return re.sub(pattern, f"{len(names)} artistes nommément confirmés dans la programmation publiée.",
                  raw, flags=re.I)


def direct_ticket_blocks(html):
    from grossesondes_official_html_edition import VisibleParagraphs
    class TicketBlocks(VisibleParagraphs):
        PARAGRAPHS = VisibleParagraphs.PARAGRAPHS | {"div", "section", "h5", "h6", "br"}
        def __init__(self):
            super().__init__()
            self.titles = []
            self.title_start = None
        def handle_starttag(self, tag, attrs):
            if tag in ("nav", "footer", "aside") or dict(attrs).get("role") == "contentinfo":
                attrs = list(attrs) + [("hidden", "")]
            super().handle_starttag(tag, attrs)
            if tag == "h1" and not self.hidden():
                self.title_start = len(self.parts)
        def handle_endtag(self, tag):
            if tag == "h1" and self.title_start is not None:
                self.titles.append(" ".join(self.parts[self.title_start:]).strip())
                self.title_start = None
            super().handle_endtag(tag)
    parser = TicketBlocks()
    parser.feed(html)
    parser.close()
    return ([" ".join(x.split()).strip() for x in parser.titles],
            [" ".join(x.split()) for x in " ".join(parser.parts).split(parser.SEP) if x.strip()])


def direct_single_day_ticket_update(html, row, today, good_artist):
    """Independently verify one signed HelloAsso listing; change only bill/price."""
    if (not direct_single_day_ticket_url(row, today)
            or not isinstance(html, str) or not 0 < len(html) <= 650_000):
        return {}
    try:
        titles, lines = direct_ticket_blocks(html)
        day = date.fromisoformat(row["startDate"])
        name = normalized(direct_ticket_brand(row))
        full = normalized(brand(row))
        organizer = re.sub(r"^association\s+", "", normalized(row["organizer"]))
        venue = normalized(row["venue"].split(",", 1)[0])
        if (len(titles) != 1 or len(venue.replace(" ", "")) < 5
                or normalized(re.split(r"[,;:–—]", titles[0], maxsplit=1)[0]) not in (name, full)
                or not lines or any(CANCEL.search(fold(s)) for s in lines[:12])
                or not re.search(r"\b" + re.escape(organizer) + r"\b",
                                 normalized(" ".join(lines[:12])))):
            return {}
        dates = {(a,b) for line in lines[:12] if len(line) <= 200
                 for _,_,a,b in explicit_ranges(fold(line), day.year)}
        if (dates != {(day, day)}
                or not any(normalized(line) in (venue, venue + " france",
                          venue + " " + normalized(row["city"])) for line in lines)
                or not no_same_edition_jsonld_contradiction(
                    html, direct_ticket_brand(row) + " " + str(day.year), day, day)):
            return {}
        # A standalone artist heading corroborates the promotional comma
        # list. Only an exact signed name (or a punctuated initials suffix
        # confirmed by its own heading) can satisfy an existing performer.
        standalone = {}
        for line in lines:
            if len(line) <= 90 and good_artist(line):
                standalone.setdefault(identity(line), line)
        old = row["lineup"]
        old_keys = {identity(n): n for n in old}
        mappings = dict(old_keys)
        for key, artist in old_keys.items():
            short = re.sub(r"\s+(?:[A-Za-z]\.){2,}$", "", artist).strip()
            if short != artist and key in standalone:
                mappings[identity(short)] = artist
        rosters = []
        for line in lines[:30]:
            # Exhibitions explicitly following the bill are not artists.
            head = re.split(r"\s+\+\s+(?:exposition|expo|exhibition)\b",
                            line, maxsplit=1, flags=re.I)[0].strip()
            head = re.sub(r"^(?:line[ -]*up|programmation|affiche)\s*:\s*", "", head, flags=re.I)
            if not 3 <= head.count(",") + 1 <= 40 or len(head) > 1000:
                continue
            names = [p.strip() for p in head.split(",")]
            if any(not good_artist(n) or len(n) > 90 or re.search(r"[:;!?+]", n) for n in names):
                continue
            resolved = []
            for n in names:
                k = identity(n)
                if k in mappings:
                    resolved.append(mappings[k])
                elif k in standalone and identity(standalone[k]) == k:
                    resolved.append(standalone[k])
                else:
                    break
            if len(resolved) != len(names):
                continue
            keys = {identity(n) for n in resolved}
            if len(keys) != len(resolved) or not set(old_keys) <= keys:
                continue
            rosters.append(resolved)
        changes = {}
        if rosters and len({frozenset(identity(n) for n in names) for names in rosters}) == 1:
            additional = [n for n in rosters[0] if identity(n) not in old_keys]
            if additional:
                names = old + additional
                changes.update(lineup=names, bands=len(names))
                note = direct_ticket_note(row, names)
                if note != row.get("notes"):
                    changes["notes"] = note
        # Ticket-only minimum amounts. Exclude early birds, lockers, donations
        # and amounts accompanied by a sold-out state. No fixed-price inference.
        available = {}
        for i,line in enumerate(lines):
            text = fold(line)
            m = re.fullmatch(r"(billet(?:\s+adherent\s*/\s*etudiant)?)\s*[-–—:]\s*"
                            r"(?:starting at|a partir de|des)\s*(\d{1,3}(?:[,.]\d{2})?)\s*€", text, re.I)
            if not m:
                continue
            if any(re.search(r"\b(?:sold out|epuise|no seats available|complet)\b", fold(x))
                   for x in lines[i:i+3]):
                continue
            kind = "reduced" if "adherent" in m[1] else "standard"
            available.setdefault(kind,set()).add(m[2].replace(".",","))
        if (set(available) == {"standard","reduced"} and
                all(len(v) == 1 for v in available.values())):
            standard, reduced = (next(iter(available[k])) for k in ("standard","reduced"))
            if 0 < float(reduced.replace(",",".")) <= float(standard.replace(",",".")):
                price = ("Billet dès " + standard + " € ; adhérent/étudiant dès " +
                         reduced + " € — billetterie officielle ouverte")
                if price != row.get("price"):
                    changes["price"] = price
        if changes:
            changes["lastVerified"] = today
        return changes
    except (KeyError, ValueError, TypeError, UnicodeError, RecursionError):
        return {}
