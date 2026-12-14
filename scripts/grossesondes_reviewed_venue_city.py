"""Current-edition location proof for reviewed official venue announcement routes.

The registry nominates evidence URLs and venue identities, not coordinates or
event dates. Both the current announcement and the location statement are
read afresh by the Publisher. Never infer a venue from the website owner,
the historical archive, a map link or a contact footer.
"""
import re

from grossesondes_structured_edition import (
    ARCHIVED_ALTERNATE_SOURCES, SLUG, iso_day,
    no_same_edition_jsonld_contradiction,
)
from grossesondes_official_html_edition import (
    VisibleParagraphs, CANCEL, explicit_ranges, dominant_visible_range,
    visible_official_edition, fold,
)

# A co-presenter's official box office can itself prove the current city.
# The separate tourism announcement can prove an event-specific address.
VENUE_EVIDENCE = {
    ("we-metal-fest", 2027): {"venueToken": "Plan", "venueLabel": "Le Plan"},
    ("superbowl-of-hardcore", 2027): {
        "venueLabel": "Le Jardin Moderne",
        "locationUrl": "https://www.tourisme-rennes.com/sortir/superbowl-of-hardcore/",
    },
}
CITY = r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[-'’ ][A-Za-zÀ-ÖØ-öø-ÿ]+){0,4}"


def reviewed_venue_route(row):
    """Match only the already reviewed, signed edition and exact source."""
    if not isinstance(row, dict):
        return None
    slug = row.get("slug")
    match = SLUG.fullmatch(slug) if isinstance(slug, str) else None
    start, end = iso_day(row.get("startDate")), iso_day(row.get("endDate"))
    if (match is None or start is None or end is None
            or not start <= end or start.year != end.year
            or int(match[2]) != start.year):
        return None
    key = match[1], start.year
    route, location = ARCHIVED_ALTERNATE_SOURCES.get(key), VENUE_EVIDENCE.get(key)
    if (route is None or location is None
            or row.get("name") != route["title"] + " " + str(start.year)
            or row.get("officialSite") != route["url"] or row.get("source") != route["url"]):
        return None
    return {**route, **location}


def reviewed_box_office(row):
    route = reviewed_venue_route(row)
    return bool(route and route["role"] == "official_venue_box_office")


class EditionBody(VisibleParagraphs):
    def handle_starttag(self, tag, attrs):
        if tag in ("nav", "footer", "aside") or dict(attrs).get("role") == "contentinfo":
            attrs = list(attrs) + [("hidden", "")]
        super().handle_starttag(tag, attrs)


def blocks(html):
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return []
    parser = EditionBody()
    parser.feed(html)
    parser.close()
    return [" ".join(x.split()) for x in " ".join(parser.parts).split(parser.SEP)
            if x.strip()]


def reviewed_current_city(row, primary_html, fetch):
    """Return one explicitly proven town, with an optional fresh second page."""
    route = reviewed_venue_route(row)
    if route is None:
        return None
    start, end = iso_day(row["startDate"]), iso_day(row["endDate"])
    if (not visible_official_edition(primary_html, row["name"], start, end)
            or not no_same_edition_jsonld_contradiction(
                primary_html, row["name"], start, end)):
        return None
    primary = blocks(primary_html)
    if not primary:
        return None
    if route["role"] == "official_venue_box_office":
        # The SAME current-edition sentence must explicitly bind location
        # and period. The independently visible venue heading must agree.
        token = re.escape(route["venueToken"])
        label = re.escape(route["venueLabel"])
        location = re.compile(
            r"\b(?:se déroule|se deroule|se tient|a lieu)\s+au\s+" + token
            + r"\s+à\s+(" + CITY + r")\s*\(([0-9]{2})\)\s+du\b", re.I)
        headings = re.compile(r"^" + label + r"\s*\((" + CITY + r")\)$", re.I)
        claims = {}
        for paragraph in primary:
            if CANCEL.search(fold(paragraph)):
                return None
            for hit in location.finditer(paragraph):
                dates = {(a, b) for _, _, a, b in explicit_ranges(fold(paragraph), start.year)}
                if dominant_visible_range(dates) != (start, end):
                    return None
                city, department = hit.groups()
                claims[(fold(city), department)] = city
        # Some ticket layouts place venue and other text in a single block.
        # Accept the explicit sentence alone; a visible venue heading, if
        # present, must not contradict it.
        heading_cities = {fold(hit[1]) for block in primary
                          if (hit := headings.fullmatch(block))}
        if len(claims) != 1:
            return None
        (identity, department), city = next(iter(claims.items()))
        if heading_cities and heading_cities != {identity}:
            return None
        return {"slug": row["slug"], "city": city, "source": route["url"],
                "reviewed_department": department}
    location_url = route.get("locationUrl")
    if not location_url:
        return None
    other = blocks(fetch(location_url))
    # An event title followed by the labelled Dates and Adresse fields.
    # Do not use any address in generic page footers or other event cards.
    title = fold(route["title"])
    names = {title, title + " " + str(start.year)}
    claims = {}
    for index, block in enumerate(other[:30]):
        if fold(block) not in names:
            continue
        excerpt = other[index + 1:index + 8]
        if len(excerpt) < 4 or fold(excerpt[0]) != "dates":
            continue
        dates = {(a, b) for _, _, a, b in explicit_ranges(fold(excerpt[1]), start.year)}
        if dates != {(start, end)} or fold(excerpt[2]) != "adresse":
            continue
        address = " ".join(excerpt[3:]).split("Contacter", 1)[0].strip()
        address_pattern = re.compile(
            r"^" + re.escape(route["venueLabel"])
            + r"\s+(\d{1,4}\s+[^\d]{3,110}?)\s+(\d{5})\s+("
            + CITY + r")(?=\s*$|\s*(?:\x1f|Contacter|Accès))", re.I)
        # Address is normally printed as a single field, sometimes as
        # successive paragraphs. Stop at the first contact/access field.
        address = re.split(r"\s+(?:Contacter|Accès|Acces)\b", address, maxsplit=1, flags=re.I)[0].strip()
        hit = address_pattern.fullmatch(address)
        if hit and not CANCEL.search(fold(" ".join(excerpt[:4]))):
            street, postal, city = hit.groups()
            claims[(fold(city), postal, fold(street))] = (city, street)
    if len(claims) != 1:
        return None
    (_, postal, _), (city, street) = next(iter(claims.items()))
    return {"slug": row["slug"], "city": city, "source": route["url"],
            "venue_source": location_url, "access_postcode": postal,
            "venue_name": route["venueLabel"], "street_address": street}
