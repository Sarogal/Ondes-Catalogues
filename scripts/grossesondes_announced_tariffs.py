"""Explicit advertised festival prices; no inference of ticket availability."""
from datetime import date, timedelta
import re
from grossesondes_official_html_edition import VisibleParagraphs, fold, explicit_ranges, CANCEL

WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
AMOUNT = r"\d{1,4}(?:[,.]\d{2})?"
LABEL = r"(?:[1-7] jours?|" + "|".join(WEEKDAYS) + r")"
CATEGORY_LABEL = r"[1-7] jours? \((?:plein|réduit|adhérent [^()\r\n;]{2,90})\)"

PREFIX = "Tarifs annoncés — "


class TariffBlocks(VisibleParagraphs):
    def handle_starttag(self, tag, attrs):
        if tag in ("nav", "footer", "aside", "header"):
            attrs = list(attrs) + [("hidden", None)]
        super().handle_starttag(tag, attrs)


def _valid_label(label, start, end):
    duration = (end - start).days + 1
    if not 1 <= duration <= 7:
        return False
    if re.fullmatch(CATEGORY_LABEL, label):
        label = label.split(" (", 1)[0]
    if label[0].isdigit():
        n = int(label[0])
        return n <= duration and label == str(n) + (" jour" if n == 1 else " jours")
    return label in {WEEKDAYS[(start + timedelta(days=i)).weekday()] for i in range(duration)}


def _money(value):
    return value.replace(".", ",") + " €"


def _render(offers, age):
    if not offers or len(offers) > 8:
        return None
    chunks = []
    for label, (minimum, amount, onsite) in offers.items():
        chunks.append("Pass " + label + " : " + ("dès " if minimum else "") + amount
                      + (", sur place " + onsite if onsite else ""))
    if age is not None:
        chunks.append("Moins de " + str(age) + " ans : gratuit")
    summary = PREFIX + " ; ".join(chunks)
    return summary if len(summary) <= 350 else None


def parse_announced_tariffs(value, row):
    """Only deterministic canonical output; factual proof remains live HTML."""
    if not isinstance(value, str) or not value.startswith(PREFIX) or len(value) > 350:
        return None
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        offers, age = {}, None
        from grossesondes_reviewed_venue_city import reviewed_box_office
        labels = (r"(?:" + LABEL + "|" + CATEGORY_LABEL + ")" if reviewed_box_office(row) else LABEL)
        for chunk in value[len(PREFIX):].split(" ; "):
            m = re.fullmatch(r"Pass (" + labels + r") : (dès )?(" + AMOUNT +
                             r") €(?:, sur place (" + AMOUNT + r") €)?"
                             r"( \(\+ frais de location\))?", chunk)
            if m:
                label = m[1]
                if label in offers or not _valid_label(label, start, end) or (m[2] and m[4]):
                    return None
                if re.fullmatch(CATEGORY_LABEL, label) and (m[2] or m[4] or m[5]):
                    return None
                if m[5] and (m[2] or m[4]):
                    return None
                offers[label] = (bool(m[2]), _money(m[3]) + (m[5] or ""),
                                 _money(m[4]) if m[4] else None)
                continue
            m = re.fullmatch(r"Moins de (\d{1,2}) ans : gratuit", chunk)
            if not m or age is not None or not 1 <= int(m[1]) <= 17:
                return None
            age = int(m[1])
        return (offers, age) if _render(offers, age) == value else None
    except (ValueError, KeyError, TypeError):
        return None


def announced_tariffs(html, row, today, edition_city):
    """Read one current-edition tariff list or consecutive pass cards.

    Exact edition/city proof is supplied by the existing independent verifier.
    The preceding visible announcement must carry the same dates; reject any
    intervening old edition or incompatible dates. No sale status is invented.
    """
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (start < date.fromisoformat(today) or not 1 <= (end-start).days+1 <= 7
                or not isinstance(html, str) or not 0 < len(html) <= 650_000
                or not edition_city(html, row)):
            return None
        parser = TariffBlocks()
        parser.feed(html)
        parser.close()
        blocks = [" ".join(fold(s).split()) for s in
                  " ".join(parser.parts).split(parser.SEP) if s.strip()]
        headings = [i for i, block in enumerate(blocks) if block in ("tarifs", "billetterie")]
        # Navigation labels can occur, but only one section with a priced pass
        # immediately after its heading may supply a tariff grid.
        candidates = []
        for i in headings:
            if i + 1 >= len(blocks) or not re.match(r"pass " + LABEL + r"\b", blocks[i+1]):
                continue
            prefix = " ".join(blocks[:i])
            intervals = {(a,b) for _,_,a,b in explicit_ranges(prefix, start.year)}
            if ((start,end) not in intervals or any(a < start or b > end for a,b in intervals)
                    or CANCEL.search(prefix)):
                continue
            # The last explicit year before the tariff section must be current.
            years = re.findall(r"(?<!\d)20[2-4]\d(?!\d)", prefix)
            if not years or years[-1] != str(start.year):
                continue
            offers, age, card_ages = {}, None, []
            j = i + 1
            while j < len(blocks):
                block = blocks[j]
                m = re.fullmatch(r"pass (" + LABEL + r")\s*:\s*(a partir de\s+)?(" +
                                 AMOUNT + r")\s*€", block)
                onsite = None
                if m:
                    label, minimum, amount = m[1], bool(m[2]), _money(m[3])
                    j += 1
                else:
                    m = re.fullmatch(r"pass (" + LABEL + r")", block)
                    if not m:
                        break
                    if j + 2 >= len(blocks):
                        return None
                    price = re.fullmatch("(" + AMOUNT + r")\s*€", blocks[j+1])
                    local = re.fullmatch("(" + AMOUNT + r")\s*€\s+sur place", blocks[j+2])
                    if not price or not local:
                        return None
                    label, minimum, amount, onsite = m[1], False, _money(price[1]), _money(local[1])
                    j += 3
                    child = re.fullmatch(r"gratuit\s*-\s*(\d{1,2})\s+ans", blocks[j]) if j < len(blocks) else None
                    card_ages.append(int(child[1]) if child else None)
                    if child:
                        j += 1
                    if j < len(blocks) and blocks[j] in ("je reserve", "reserver", "acheter"):
                        j += 1
                if label in offers or not _valid_label(label, start, end):
                    return None
                offers[label] = (minimum, amount, onsite)
            if j < len(blocks) and re.match(r"pass\b", blocks[j]):
                return None
            if card_ages and all(x is not None and x == card_ages[0] for x in card_ages):
                age = card_ages[0] if 1 <= card_ages[0] <= 17 else None
            # Do not silently combine distinct list and card schemes.
            if card_ages and len(card_ages) != len(offers):
                return None
            summary = _render(offers, age)
            if summary:
                candidates.append(summary)
        return candidates[0] if candidates and len(set(candidates)) == 1 else None
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None


def linked_split_calendar_tariffs(html, row, today):
    """Narrow yearless official tariff page format, after external edition proof.

    Caller must independently establish the exact main interval and split
    warm-up, and discover this ticket page on the signed first-party site in
    the current run. Only the complete main-event pass is quoted. Never infer
    ticket availability, the extra warm-up charge or an unknown single day.
    """
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        duration = (end - start).days + 1
        if not date.fromisoformat(today) <= start <= end or duration != 2:
            return None
        if not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 650_000:
            return None
        brand = re.sub(r"\s+20[2-4]\d$", "", fold(row["name"]))
        if len(re.sub(r"\W", "", brand)) < 8:
            return None
        parser = TariffBlocks()
        parser.feed(html)
        parser.close()
        blocks = [" ".join(fold(s).split()) for s in
                  " ".join(parser.parts).split(parser.SEP) if s.strip()]
        if not blocks or "billetterie" not in blocks or blocks.count("tarifs") != 1:
            return None
        i = blocks.index("tarifs")
        # A visible, explicitly named ticket section must precede the grid.
        if not any(re.fullmatch(r"votre billet pour (?:l['’] ?|le |la )?" +
                                re.escape(brand) + r" inclus(?:t)?", b)
                   for b in blocks[:i]):
            return None
        # Reject any visible year other than the signed year within content.
        if any(y != str(start.year) for y in re.findall(
                r"(?<!\d)20[2-4]\d(?!\d)", " ".join(blocks))):
            return None
        if re.search(r"\b(?:festival annule|edition annulee|festival reporte|edition reportee)\b",
                     " ".join(blocks)):
            return None
        full = []
        j = i + 1
        while j < len(blocks) and blocks[j].startswith("pass "):
            block = blocks[j]
            m = re.fullmatch(r"pass 2 jours\s*:\s*(" + AMOUNT +
                             r")\s*(?:euros?|€)\s*\(\+\s*frais de location\)\.?", block)
            if m:
                full.append(_money(m[1]) + " (+ frais de location)")
            elif not (re.fullmatch(r"pass 1 jour\s*:\s*a venir\.?", block)
                      or re.fullmatch(r"pass warm[\s-]*up du jeudi\s*:\s*" + AMOUNT +
                                      r"\s*(?:euros?|€)\s*\(\+\s*frais de location\)\.?", block)):
                return None
            j += 1
        if len(full) != 1:
            return None
        # No additional pass claims after the list (possibly conflicting).
        if any(b.startswith("pass 2 jours :") for b in blocks[j:]):
            return None
        return _render({"2 jours": (False, full[0], None)}, None)
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None


def reviewed_category_tariffs(url, html, row, today):
    """Explicit pass durations and labelled audience prices on reviewed box offices.

    Read the current signed edition, not checkout buttons, a member price
    presented as the full price, or an inferred availability status.
    """
    from grossesondes_reviewed_venue_city import reviewed_box_office, blocks
    from grossesondes_official_html_edition import visible_official_edition
    from grossesondes_structured_edition import no_same_edition_jsonld_contradiction
    if not reviewed_box_office(row) or url != row.get("officialSite"):
        return None
    try:
        start, end = date.fromisoformat(row["startDate"]), date.fromisoformat(row["endDate"])
        if (start < date.fromisoformat(today) or not 1 <= (end-start).days+1 <= 7
                or not visible_official_edition(html, row["name"], start, end)
                or not no_same_edition_jsonld_contradiction(html, row["name"], start, end)):
            return None
        visible = blocks(html)
        if CANCEL.search(fold(" ".join(visible))):
            return None
        headings = [i for i, block in enumerate(visible)
                    if re.match(r"^tarifs?\s*:", block, re.I)]
        if len(headings) != 1:
            return None
        i = headings[0]
        first = re.sub(r"^tarifs?\s*:\s*", "", visible[i], flags=re.I)
        # A CMS may print the heading and pass rows in one paragraph
        # separated by line breaks, which the visible reader flattens.
        section = " ".join(([first] if first else []) + visible[i+1:])
        pass_pattern = re.compile(r"\bpass\s+([1-7])\s+jours?\s*:\s*", re.I)
        markers = list(pass_pattern.finditer(section))
        if not markers or section[:markers[0].start()].strip():
            return None
        price_pattern = re.compile(
            r"tarif\s+(plein|r[ée]duit|adh[ée]rent\s+[^=;]{2,90}?)\s*=\s*(" +
            AMOUNT + r")\s*€", re.I)
        offers, seen_durations = {}, set()
        for j, marker in enumerate(markers):
            duration = int(marker[1])
            if duration in seen_durations or duration > (end-start).days+1:
                return None
            seen_durations.add(duration)
            label = str(duration) + (" jour" if duration == 1 else " jours")
            stop = markers[j+1].start() if j+1 < len(markers) else len(section)
            raw = section[marker.end():stop].strip()
            pos, found = 0, {}
            while (hit := price_pattern.match(raw, pos)):
                name = hit[1].strip()
                f = fold(name)
                category = "plein" if f == "plein" else "réduit" if f == "reduit" else (
                    "adhérent " + re.sub(r"^adh[ée]rent\s+", "", name, flags=re.I).strip())
                if (category in found or not re.fullmatch(CATEGORY_LABEL, label + " (" + category + ")")
                        or float(hit[2].replace(",", ".")) <= 0):
                    return None
                found[category] = _money(hit[2])
                pos = hit.end()
                separator = re.match(r"\s*/\s*", raw[pos:])
                if separator:
                    pos += separator.end()
                    if not price_pattern.match(raw, pos):
                        return None
                else:
                    break
            tail = raw[pos:].strip()
            # Stop at an explicitly separate information sentence, never
            # consume an ambiguous or partly parsed price as a full grid.
            if tail and (j+1 < len(markers) or not re.match(
                    r"(?:pour les adh[ée]rents|plus d['’]infos|infos pratiques)\b", tail, re.I)):
                return None
            if "plein" not in found or len(found) < 2:
                return None
            if tail and re.search(r"\btarif\s+[^=]{1,90}=", tail, re.I):
                return None
            for category, amount in found.items():
                offers[label + " (" + category + ")"] = (False, amount, None)
        summary = _render(offers, None)
        return summary if parse_announced_tariffs(summary, row) else None
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return None
