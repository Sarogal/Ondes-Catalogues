"""Admission of an UNLISTED first-party concert venue source.

The existing published venue is an identity anchor, NOT an allowlist of domains.
On every initial publication, the independent publisher fetches the fresh
individual MusicEvent and the named OpenStreetMap feature. The OSM feature
must explicitly link to the event site's actual HTTPS origin. A forged source
label, unknown organizer manifest entry, ticket listing, or merely matching
venue name cannot establish source authority.

Only for events at EXISTING catalogue venues with an OSM NODE source. New site
and organizer/producer cases use separate contracts and remain pending.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "automation/concerts"
if str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))
import discover
import official_rss_jsonld_bridge as bridge
import source_admission_intake as intake
import source_evidence_probe as probe
import source_cross_domain_live_recheck as cross_live
import source_cross_domain_corroboration as cross
import triage
import official_venue_single_source as official_source
import openagenda_official_concert as openagenda
from independent_named_site_geo import _distance_meters

PROFILE = "dynamic-existing-venue-first-party-v1"
# A verified OSM node is independent location+website authority. A concert
# on that attributed HTTPS domain can stand on its own after a fresh exact
# MusicEvent recheck by the publisher; a second event domain is optional.
OSM_SINGLE_PROFILE = "dynamic-existing-venue-osm-official-v1"
# Existing published venues with historical non-OSM geoSource may be
# independently checked via their EXACT French street + named OSM feature.
# A city centroid or venue name alone never creates source authority.
OSM_ADDRESS_PROFILE = "dynamic-existing-venue-address-official-v1"
# Once a venue's official agenda is explicitly bound to the published site,
# ONE first-party event page suffices. No second concert witness or live OSM.
OFFICIAL_SOURCE_PROFILE = "dynamic-existing-venue-official-single-source-v1"
OPENAGENDA_PROFILE = "dynamic-existing-venue-openagenda-single-source-v1"
OPENAGENDA_CHECKED = ["artists", "date", "venue", "genre", "openAgendaPage"]
OPENAGENDA_PROOF_FIELDS = frozenset({
    "url", "proofType", "checkedAt", "checkedFields",
    "officialArtistNames", "officialGenreLabels", "officialOpenAgendaEventUrl",
})
OPENAGENDA_EXPORT_PROOF_FIELDS = OPENAGENDA_PROOF_FIELDS | frozenset({
    "officialOpenAgendaUid", "officialOpenAgendaEventUid",
})
ARCHIVE_SOURCE = "reviewed-festival-membership-v1"
EDITORIAL_SOURCE = "reviewed-manual-membership-v1"
MEMBERSHIP_SOURCES = (ARCHIVE_SOURCE, EDITORIAL_SOURCE)
ENCYCLOPEDIA_GENRE_SOURCE = "wikidata-cc0-v1"
OFFICIAL_SOURCE_PROOF_FIELDS = frozenset({
    "url", "proofType", "checkedAt", "checkedFields",
    "officialArtistNames", "officialGenreLabels", "officialVenueSourceUrl",
})
PROOF_FIELDS = frozenset({
    "url", "proofType", "checkedAt", "checkedFields",
    "officialArtistNames", "officialGenreLabels", "namedOsmUrl",
    "corroboratingEventUrl",
})
OSM_SINGLE_PROOF_FIELDS = PROOF_FIELDS - {"corroboratingEventUrl"}
OSM_ADDRESS_PROOF_FIELDS = OSM_SINGLE_PROOF_FIELDS | {
    "publishedVenueGeoSource", "sourceWebsite"}
CHECKED = ["artists", "date", "venue", "genre", "sourceWebsite"]
ARCHIVE_CHECKED = ["artists", "date", "venue", "artistMusicAdmission", "sourceWebsite"]
ADDRESS_CHECKED = CHECKED + ["independentLocation"]
# Publicly signed venue coordinates may reference either the human-friendly
# node page or the canonical API node path. Both encode the SAME immutable
# numeric OSM object ID; neither provides a network destination.
OSM_NODE = re.compile(
    r"https://(?:www[.]openstreetmap[.]org/(?:api/0[.]6/)?node/|"
    r"api[.]openstreetmap[.]org/api/0[.]6/node/)([1-9][0-9]*)\Z"
)
MAX_DISTANCE = 125
MAX_ARTIST_NAME = 120


def require(ok, message):
    if not ok:
        raise ValueError("Unlisted official source: " + message)


def normal(value):
    if not isinstance(value, str):
        return ""
    return triage.words(value.translate(str.maketrans({
        "’": "'", "‘": "'", "ʼ": "'", "＇": "'",
    })))


def url_host(value):
    host = intake.valid_https(value)
    require(bool(host), "unsafe HTTPS URL")
    parts = urlsplit(value)
    require(bool(parts.path and parts.path != "/") and
            not parts.fragment, "individual event detail required")
    return host


def origin_match(url_a, url_b):
    """Only an identical HTTPS origin, with an optional www prefix, matches."""
    try:
        a, b = url_host(url_a), intake.valid_https(url_b)
        require(bool(b), "OSM website is not a valid HTTPS source")
    except (TypeError, ValueError):
        return False
    return a.removeprefix("www.") == b.removeprefix("www.")


def safe_fetch(url, cache):
    return probe.safe_fetch(url, cache)


def osm_identity(venue, event_url, fetch, cache):
    """Independently read OSM feature identity; never trust venue.geoSource only."""
    raw = venue.get("geoSource")
    require(isinstance(raw, str), "venue has no independent OSM feature")
    matched = OSM_NODE.fullmatch(raw)
    require(bool(matched), "named OSM node (web/API) required for this admission route")
    # Both hosts are official OpenStreetMap API origins. Some public runners
    # cannot reach one origin reliably. Retry ONLY a network failure, never
    # a successfully fetched but contradictory/malformed OSM identity.
    # The numeric node is still taken solely from the published venue ref.
    api_paths = (
        "https://api.openstreetmap.org/api/0.6/node/",
        "https://www.openstreetmap.org/api/0.6/node/",
    )
    body = None
    for prefix in api_paths:
        try:
            body = fetch(prefix + matched.group(1), cache)
            break
        except (ValueError, OSError, TimeoutError):
            continue
    if body is None:
        # OpenStreetMap's Editing API is not a dependable READ-ONLY data
        # source for national concert research. Use a dedicated Overpass
        # read-only provider with a FIXED bounded, single-node query.
        # No candidate-controlled URL, user-supplied query or redirect.
        # This still uses the robots-aware, DNS-pinned HTTPS fetcher.
        import osm_read_only_fallback as readonly
        last_transport_error = None
        for provider in (0, 1):
            # Both transports read the SAME immutable numeric OSM node.
            # Never retry a successful but contradictory identity response.
            overpass_url = readonly.element(
                "node", matched.group(1), provider=provider)
            try:
                body = fetch(overpass_url, cache)
                break
            except (ValueError, OSError, TimeoutError) as exc:
                last_transport_error = exc
        if body is None:
            raise ValueError(
                "Unlisted official source: all OSM read-only transports unavailable"
            ) from last_transport_error
    require(body is not None, "OSM feature not independently fetched")
    require(isinstance(body, str) and len(body) <= probe.MAX_BYTES
            and "<!DOCTYPE" not in body.upper()
            and "<!ENTITY" not in body.upper(), "OSM answer invalid")
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as exc:
        raise ValueError("Unlisted official source: malformed OSM XML") from exc
    require(root.tag == "osm", "OSM document invalid")
    nodes = root.findall("node")
    require(len(nodes) == 1 and nodes[0].get("id") == matched.group(1),
            "named OSM node mismatched")
    node = nodes[0]
    tags = {tag.get("k"): tag.get("v") for tag in node.findall("tag")
            if isinstance(tag.get("k"), str)
            and isinstance(tag.get("v"), str)}
    require(normal(tags.get("name")) == normal(venue.get("name")),
            "OSM node does not identify published venue")
    for tag, field in (("addr:city", "city"), ("addr:postcode", "postalCode"),
                       ("addr:country", "country")):
        if tag == "addr:country":
            require(tags.get(tag, "FR").upper() == "FR", "OSM site outside France")
        elif tags.get(tag):
            require(normal(tags[tag]) == normal(venue.get(field)),
                    "OSM place/address differs from catalogue")
    try:
        lat, lon = float(node.get("lat")), float(node.get("lon"))
        require(_distance_meters(lat, lon,
                float(venue["latitude"]), float(venue["longitude"]))
                <= MAX_DISTANCE, "OSM point differs from signed published map")
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Unlisted official source: invalid OSM coordinates")
    websites = [tags[key] for key in ("website", "contact:website")
                if isinstance(tags.get(key), str) and tags[key].strip()]
    require(len(websites) >= 1 and
            all(origin_match(event_url, value) for value in websites),
            "OSM does not independently attribute event domain to this venue")
    return raw



def address_identity(venue, event_url, fetch, cache):
    """Authenticate existing published venue by exact BAN/OSM + HTTPS website.

    All external geography requests use fixed government/OSM origins.
    Neither a discovery claim nor the venue's historical geoSource hostname
    is trusted as proof of the currently attributed official event website.
    """
    import independent_named_site_geo as named_geo
    import venue_address_osm_source as address_osm
    require(address_osm.eligible_address(venue),
            "published venue has no exact geocodable street address")

    def bounded(url, limit):
        response = fetch(url, cache)
        require(isinstance(response, str) and
                0 < len(response) <= min(limit, probe.MAX_BYTES),
                "independent French address or OSM proof unavailable")
        return response, url

    # The publisher enforces BAN score >= 0.78 plus exact house number,
    # street, municipality and postcode, then a single named OSM point/way.
    # A search ranking score cannot grant first-party domain authority.
    feature, lat, lon, precision = named_geo.verify(venue, bounded)
    require(precision in {"named-site-point", "named-site-area"},
            "independent OSM feature is not a physical named location")
    try:
        distance = _distance_meters(
            lat, lon, float(venue["latitude"]), float(venue["longitude"]))
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise ValueError(
            "Unlisted official source: published venue has no map coordinates") from exc
    require(distance <= MAX_DISTANCE,
            "published venue map pin differs from independently named site")

    # Re-fetch the exact named OSM feature and its own website tags.
    homepage, independently_named = address_osm.website_from_address(
        venue, fetch=fetch, cache=cache)
    require(independently_named == feature,
            "independent named OSM feature changed across fresh checks")
    require(origin_match(event_url, homepage),
            "named OSM site does not attribute the event's HTTPS domain")
    return feature, homepage


def individual_event_nodes(html, *, accept_generic=False):
    """Read isolated official event facts; never borrow fields from other cards.

    Only the independently OSM-attributed source-unique profile may use
    generic schema.org Event or visible HTML microdata. If JSON-LD already
    declares an Event, bad or contradictory structured claims must not be
    masked by falling back to another HTML representation.
    """
    types = {"MusicEvent", "Event"} if accept_generic else {"MusicEvent"}
    nodes = [n for n in discover.read_ld(html)
             if isinstance(n, dict)
             and bridge._event_types(n.get("@type")) & types]
    if accept_generic and not nodes:
        import event_site_microdata
        nodes = event_site_microdata.read_microdata_events(html)
    return nodes


def sparse_visible_event_detail(html, nodes, url, when, venue, *, tour_only=False):
    """Replay the complete visible card for one incomplete structured event.

    An incomplete schema is not a contradictory schema. Only a single
    canonical Event with no structured roster or genre can use this path.
    Keep any stated date, location and status constraints; require the same
    exact named visible bill and full date, event genre and venue card.
    The caller must independently authenticate the official source first.
    """
    if len(nodes) != 1:
        return None
    node = nodes[0]
    if (not isinstance(node, dict) or node.get("url") != url
            or not normal(node.get("name"))
            or discover.reject_listing(node.get("name"))
            or node.get("performer") not in (None, "", [])
            or node.get("genre") not in (None, "", [])
            or node.get("startDate") not in (None, "")
            and discover.iso_day(node.get("startDate")) != when):
        return None
    status = node.get("eventStatus")
    if status not in (None, ""):
        if isinstance(status, dict):
            status = status.get("@id")
        if not isinstance(status, str) or status.rsplit("/", 1)[-1] != "EventScheduled":
            return None
    location = node.get("location")
    if location not in (None, "", {}):
        # Only truly sparse Place objects. A substantive or contradictory
        # structured address must go through the normal structured verifier.
        if (not isinstance(location, dict)
                or set(location) - {"@type", "name", "country"}
                or bridge._event_types(location.get("@type")) != {"Place"}
                or location.get("name") not in (None, "")
                and normal(location.get("name")) != normal(venue["name"])):
            return None
        country = location.get("country")
        if country not in (None, ""):
            if isinstance(country, dict):
                country = country.get("name") or country.get("@id")
            if normal(country) not in {"fr", "france", "republique francaise"}:
                return None
    # The title may identify a TOUR rather than its participating artists.
    # Verify its independently named roster in the same official detail.
    # Do not use this new path to publish against a known municipal centroid.
    from automation.concerts import official_visible_tour_bill
    precision = normal(venue.get("geoPrecision"))
    if "centre de commune" not in precision and "position indicative" not in precision:
        tour = official_visible_tour_bill.verified_tour(
            html, node["name"], venue["name"], venue["city"], when)
        if tour is not None:
            return tour
    if tour_only:
        return None
    from automation.concerts import open_world_visible_cards
    detail = open_world_visible_cards.verified_detail(
        html, venue["name"], venue["city"], when,
        address=venue.get("address"), postal=venue.get("postalCode"))
    if detail is None:
        return None
    names, genres = detail
    if normal(" + ".join(names)) != normal(node.get("name")):
        return None
    return names, genres


def _direct_artist_description(name, description):
    """Accept a literal named subject + musical identity, not influences."""
    from automation.concerts import artist_official_bio as biographies

    if (not isinstance(description, str) or not 0 < len(description) <= 8000
            or not isinstance(name, str) or not normal(name)
            or "<" in description or ">" in description):
        return []
    first = re.split(r"[.!?;\n](?:\s|$)", description.strip(), maxsplit=1)[0]
    text = normal(first)
    subject = re.escape(normal(name))
    # Restrict to the opening assertion, not mere proximity of a genre
    # to a name. No influence, comparison, support act or negation inference.
    if re.search(r"\b(?:not|never|pas|sans|rather|tribute|hommage|"
                 r"influence|influenced|influences|inspire|inspiree)\b", text):
        return []
    suffix = r"(?: (?:from|based in|formed in|originaire de|forme en|base a) [a-z0-9 ]{1,100})?"
    for genre in sorted(biographies.BIO_GENRES, key=len, reverse=True):
        label = re.escape(normal(genre))
        patterns = (
            subject + r" (?:is|are) (?:an? )?" + label
            + r" (?:band|group|duo|trio|artist|musician|singer)" + suffix,
            subject + r" (?:est|sont) (?:un|une) (?:groupe|duo|trio|artiste|musicien|musicienne|chanteur|chanteuse) (?:de|du|d) "
            + label + suffix,
            subject + r" (?:plays|play|joue|jouent|pratique|pratiquent) (?:du |de la )?"
            + label,
        )
        if any(re.fullmatch(pattern, text) for pattern in patterns):
            return [genre.title()]
    return []


def _visible_artist_sections(html, title):
    """Only the exact individual event's visible content, not suggestions."""
    import official_html_evidence as visible

    if not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES:
        return []
    parsed = visible.VisibleBlocks()
    parsed.feed(html)
    parsed.close()
    headings = [(i, text) for i, (kind, text) in enumerate(parsed.blocks)
                if kind == "h1"]
    if len(headings) != 1 or not normal(title) or normal(headings[0][1]) != normal(title):
        return []
    section = []
    for kind, text in parsed.blocks[headings[0][0] + 1:]:
        if normal(text) in visible.END_SECTION or normal(text) in {
                "vous devriez aimer", "nous vous recommandons egalement",
                "we also recommend"}:
            break
        section.append((kind, text))
    return section


def _visible_named_style_assertion(name, paragraph):
    """Literal named genre assertion in the artist's own visible section.

    A descriptive clause after a comma is not necessary to prove style.
    Do not infer from comparisons, influences, another subject, or an
    arbitrary genre keyword elsewhere in a biography.
    """
    if not isinstance(paragraph, str) or not 0 < len(paragraph) <= 1000:
        return []
    clause = re.split(r"[,;.!?](?:\s|$)", paragraph.strip(), maxsplit=1)[0]
    text = normal(clause)
    subject = normal(name)
    if not subject or re.search(
            r"\b(?:not|never|pas|sans|ne|ni|tribute|hommage|influence|"
            r"influences|influenced|inspire|inspiree|comme|rather)\b", text):
        return []
    # The article can be part of a band's editorial name without being
    # repeated in the exact event title. It does not allow arbitrary aliases.
    if not re.match(r"^(?:le |la |les )?" + re.escape(subject) + r" ", text):
        return []
    predicate = re.sub(r"^(?:le |la |les )?" + re.escape(subject) + r" ", "", text, count=1)
    found = re.fullmatch(
        r"(?:c est|est|sont|joue|jouent) (?:du |de la |un |une )?"
        r"(punk rap|rap punk|electro punk|punk electro|punk rock|post punk|noise rock|black metal|death metal)"
        r"(?: (?:de l espace|melodique|experimental|experimentale|francais|francaise))?",
        predicate)
    return [found[1].title()] if found else []


def _visible_artist_labels(section, name):
    """Exact standalone subgenre labels immediately under an artist heading."""
    from automation.concerts import artist_official_bio as biographies
    import official_html_evidence as visible

    matches = [i for i, (kind, text) in enumerate(section)
               if kind in ("h2", "h3", "h4") and normal(text) == normal(name)]
    if len(matches) != 1:
        return []
    # Exact vocabulary, not substring hits such as 'influenced by metal'.
    allowed = {normal(g): g.title() for g in
               (*triage.POSITIVE_GENRES, *biographies.BIO_GENRES)
               if normal(g) not in {"hardcore", "rock"}}
    labels = []
    for kind, text in section[matches[0] + 1:matches[0] + 7]:
        if kind not in ("p", "span", "strong", "text"):
            break
        label = allowed.get(normal(text))
        if label:
            if label not in labels:
                labels.append(label)
            continue
        # A neutral genre badge may precede a relevant one. Unknown short
        # fragments (including "not", "influences", etc.) end the label group.
        # A broad Rock badge is not a positive genre proof. It must not
        # hide an explicit individual subgenre in the following biography.
        if normal(text) in {"rock", "pop", "synth pop", "synthpop", "darkwave",
                           "dark wave", "coldwave", "cold wave", "new wave",
                           "electro", "electronic", "jazz", "folk", "goth",
                           "cinematic", "indie", "dream pop", "rap", "hip hop"}:
            continue
        # A standalone parenthesized country credit is not a style and
        # does not break the link between the heading and its biography.
        if (not labels and re.fullmatch(r"\([^()]{2,40}\)", text.strip())
                and normal(text) in visible._CREDIT_ORIGINS):
            continue
        if not labels and kind == "p":
            return (_direct_artist_description(name, text)
                    or _visible_named_style_assertion(name, text))
        break
    return labels


def _visible_artist_description(html, title, name):
    return _visible_artist_labels(_visible_artist_sections(html, title), name)


def _prose_artist_credit(prefix):
    """Recognize a bounded musical credit immediately before an exact name.

    A role-only credit proves a roster entry, not its genre. Genre claims
    require a literal style in a possessive credit or named musical role.
    No general event labels, comparisons, influence or other acts' genres.
    """
    from automation.concerts import artist_official_bio as biographies

    relevant = {normal(g): g.title() for g in
                (*triage.POSITIVE_GENRES, *biographies.BIO_GENRES)
                if normal(g) not in {"hardcore", "rock"}}
    neutral = {"rock", "rock alternatif", "alternative rock", "pop", "jazz",
               "electro", "electronique", "techno", "folk", "chanson",
               "hip hop", "rap", "indie pop", "synth pop", "darkwave"}
    role = (r"(?:groupe|trio|duo|quatuor|collectif|artiste|musicien|"
            r"musicienne|chanteur|chanteuse|band|singer)")
    modifiers = {"feministe", "anarchiste", "melodique", "atmospherique",
                 "progressif", "progressive", "experimental", "experimentale",
                 "brut", "brute", "energetique", "tres", "riot", "grrrl",
                 "grrrls", "grunge", "melodic", "raw", "feminist",
                 "anarchist", "alternatif", "alternative"}

    def styles(value, *, qualified=False):
        result = []
        for part in re.split(r" (?:et|and) ", value):
            if part in relevant:
                result.append(relevant[part])
                continue
            if part in neutral:
                continue
            label = next((g for g in sorted(relevant, key=lambda x: (-len(x), x))
                          if part.startswith(g + " ")
                          and set(part[len(g) + 1:].split()) <= modifiers), None)
            if not qualified or label is None:
                return None
            result.append(relevant[label])
        return list(dict.fromkeys(result))

    prefix = prefix.strip()
    # Read the closest valid grammatical credit, not an earlier artist's
    # description. Articles may also occur in the introductory prose.
    for article in reversed(list(re.finditer(
            r"\b(?:le|la|les|un|une|du|des|the|a|an) ", prefix))):
        body = prefix[article.end():]
        if re.fullmatch(role, body):
            return []
        song = re.fullmatch(r"(?:chansons|songs)(?: [a-z]+){0,6} (?:de|by)", body)
        if song:
            return []
        group = re.fullmatch(role + r" (?:de|du|d|of) (.+)", body)
        if group:
            style = re.sub(r" (?:originaire de|from) [a-z0-9]+(?: [a-z0-9]+){0,5}$",
                           "", group[1])
            labels = styles(style, qualified=True)
            if labels is not None:
                return labels
        possessive = re.fullmatch(r"(.+) (?:de|du|d|by)", body)
        if possessive:
            labels = styles(possessive[1], qualified=True)
            if labels is not None and labels:
                return labels
    return None


def _visible_prose_bill(section, names):
    """Recover a title roster from one independently named musical paragraph."""
    keys = [normal(n) for n in names]
    matches = {}
    for kind, paragraph in section:
        if kind != "p" or len(paragraph) > 1000:
            continue
        text = normal(paragraph)
        # This is an announced lineup, not an arbitrary biography or prose
        # mentioning artists. The caller has already checked source, date,
        # exact event heading and venue independently.
        if (not re.match(r"^(?:au programme\b|on the bill\b|line up\b|"
                         r"(?:un|une|le|la) (?:concert|soiree|session)\b"
                         r".{0,120}\bavec\b|(?:a|the) (?:concert|show)\b"
                         r".{0,120}\b(?:with|featuring)\b)", text)
                or triage.NONCONCERT.search(text)
                or re.search(r"\b(?:rencontre|discussion|interview|projection)\b", text)):
            continue
        # Reject comparisons, tribute/support descriptions and negation rather
        # than treating proximity to a musical keyword as positive evidence.
        if re.search(r"\b(?:not|no|never|pas|sans|ne|ni|tribute|hommage|"
                     r"influence|influences|influenced|inspire|inspires|inspiree|"
                     r"inspires|reprise|cover|support|annule|annulee|reporte|"
                     r"reportee|cancelled|postponed)\b", text):
            continue
        people = []
        position = 0
        for name, key in zip(names, keys):
            occurrences = list(re.finditer(
                r"(?<!\w)" + re.escape(key) + r"(?!\w)", text))
            if len(occurrences) != 1 or occurrences[0].start() < position:
                break
            occurrence = occurrences[0]
            labels = _prose_artist_credit(text[position:occurrence.start()])
            if labels is None:
                break
            person = {"@type": "MusicGroup", "name": name}
            if labels:
                person["genre"] = labels
            people.append(person)
            position = occurrence.end()
        if len(people) == len(names) and any(p.get("genre") for p in people):
            # Some sites duplicate their description in the event markup.
            # Identical visible paragraphs are one witness; distinct competing
            # descriptions are not a reason to choose one arbitrarily.
            matches[text] = people
    return next(iter(matches.values())) if len(matches) == 1 else None


def _recover_visible_bill(section, names):
    guest = names.pop() if names and bridge.is_unnamed_performer(names[-1]) else None
    keys = [normal(s) for s in names]
    if (not names or not all(2 <= len(s) <= 120 for s in names) or not all(keys)
            or len(set(keys)) != len(keys)
            or any(bridge.is_unnamed_performer(n) for n in names)):
        return None
    matched = [normal(t) for k, t in section
               if k in ("h2", "h3", "h4") and normal(t) in keys]
    if matched == keys:
        people = []
        for name in names:
            labels = _visible_artist_labels(section, name)
            person = {"@type": "MusicGroup", "name": name}
            if labels:
                person["genre"] = labels
            people.append(person)
    elif not matched:
        people = _visible_prose_bill(section, names)
    else:
        return None  # Partial/contradictory artist headings stay held.
    if not people or not any(p.get("genre") for p in people):
        return None
    if guest:
        people.append({"@type": "MusicGroup", "name": guest})
    return people if bridge.official_named_bill(people) else None


def _artist_origin_cards(html, title, city):
    """Exact title bill independently confirmed by artist style/origin cards.

    The visible H1 must equal the full structured title; strip only the
    literal release-party format label. Cards can be ordered differently
    but retain title order. A style and origin must directly follow every
    named heading. No inferred genres from biographies or recommendations.
    """
    import official_html_evidence as visible
    if not isinstance(title, str):
        return None

    prefix = re.fullmatch(r"\[(?:release party|release parties)\]\s+(.+)",
                          title.strip(), flags=re.I)
    if not normal(city) or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES:
        return None
    names = [s.strip() for s in re.split(r"\s+\+\s+", prefix[1] if prefix else title)]
    # For ordinary titles, this is a multi-artist card reader, not a way
    # to infer a sole performer from a promotional headline.
    if not prefix and len(names) < 2:
        return None
    keys = [normal(n) for n in names]
    if (not all(2 <= len(n) <= 120 for n in names) or not all(keys)
            or len(set(keys)) != len(keys)
            or any(bridge.is_unnamed_performer(n) for n in names)
            or any(re.search(r"[\[\]/]", n) for n in names)):
        return None

    class PublicCards(visible.VisibleBlocks):
        def __init__(self):
            super().__init__(leaf_divs=True, complete_blocks=True)
            self.tainted_frames = set()
            self.tainted_blocks = set()

        def handle_starttag(self, tag, attrs):
            flags = dict(attrs)
            hidden = (tag in {"template", "math", "iframe", "object"}
                      or "hidden" in flags or "inert" in flags
                      or normal(flags.get("aria-hidden")) == "true"
                      or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                   flags.get("style") or "", re.I))
            if not self.ignored and (hidden or tag in visible.IGNORE):
                # Hidden text must never complete a proof field. A hidden
                # date variant, social SVG or video elsewhere is not evidence
                # and must not invalidate an unrelated visible artist card.
                self.tainted_frames.update(id(f) for f in self.frames)
                if tag not in visible.VOID:
                    self.ignored = 1
                return
            super().handle_starttag(tag, attrs)

        def handle_endtag(self, tag):
            frame = None if self.ignored else next(
                (f for f in reversed(self.frames) if f[0] == tag), None)
            before = len(self.blocks)
            tainted = frame is not None and id(frame) in self.tainted_frames
            super().handle_endtag(tag)
            if frame is not None and not any(f is frame for f in self.frames):
                self.tainted_frames.discard(id(frame))
            if tainted and len(self.blocks) > before:
                self.tainted_blocks.add(before)

    parser = PublicCards()
    parser.feed(html)
    parser.close()
    blocks = parser.blocks
    main = [(i, t) for i, (k, t) in enumerate(blocks) if k == "h1"]
    if (len(main) != 1 or normal(main[0][1]) != normal(title)
            or main[0][0] in parser.tainted_blocks):
        return None
    section = []
    for kind, text in blocks[main[0][0] + 1:]:
        if normal(text) in visible.END_SECTION | {
                "vous devriez aimer", "nous vous recommandons egalement",
                "we also recommend", "a voir aussi"}:
            break
        section.append((kind, text))
    if len(section) > 160 or re.search(
            r"\b(?:annulee?|reportee?|cancelled|postponed|rescheduled)\b",
            normal(" ".join(v for _, v in section))):
        return None
    # A format label does not grant license to omit an extra artist.
    # In this narrow card layout every subordinate heading is an artist.
    headings = [(i, normal(t)) for i, (k, t) in enumerate(section)
                if k in {"h2", "h3", "h4", "h5"}]
    if len(headings) != len(keys) or {key for _, key in headings} != set(keys):
        return None

    allowed = {normal(g): g.title() for g in triage.POSITIVE_GENRES
               if normal(g) not in {"hardcore", "rock"}}
    if not prefix:
        allowed.update({"electro punk": "Electro Punk", "punk rock": "Punk Rock",
                        "post punk": "Post Punk", "rock garage": "Garage Rock"})
    neutral = {"noise", "rock", "pop", "jazz", "folk", "electro", "rap", "hip hop",
               "techno", "electronic", "chanson", "soul", "reggae", "transe rock"}
    cards = {}
    for index, key in headings:
        # A literal local-origin credit (style · exact venue city) is not
        # a biography, comparison or event-wide genre. Neutral styles prove
        # the identity of that card only; at least one act needs a true genre.
        if (index + 1 >= len(section)
                or main[0][0] + 1 + index in parser.tainted_blocks
                or main[0][0] + 2 + index in parser.tainted_blocks):
            return None
        kind, value = section[index + 1]
        if kind not in {"p", "span", "strong", "text", "div"}:
            return None
        parts = value.split("·")
        origins = {normal(city)}
        if not prefix:
            origins.update(visible._CREDIT_ORIGINS)
        if len(parts) != 2 or normal(parts[1]) not in origins:
            return None
        label = normal(parts[0])
        if label not in allowed and label not in neutral:
            return None
        cards[key] = allowed.get(label)
    if not any(cards.values()):
        return None
    people = [{"@type": "MusicGroup", "name": name,
               **({"genre": [cards[key]]} if cards[key] else {})}
              for name, key in zip(names, keys)]
    return people if bridge.official_named_bill(people) else None


def visible_named_bill(html, title, *, city=None):
    """Recover an absent bill from its exact H1 and individual credits.

    Every title artist must be independently named in order, either by
    exact headings or by one explicit musical roster paragraph. A trailing
    unnamed guest is never published as an artist. No event genre inheritance.
    A slash may also be part of an artist name; never split it without
    corroboration of each individual credit and reject competing readings.
    """
    if not isinstance(title, str):
        return None
    if re.match(r"^\[release part(?:y|ies)\]", title.strip(), re.I):
        return _artist_origin_cards(html, title, city)
    section = _visible_artist_sections(html, title)
    legacy = [s.strip() for s in re.split(r"\s+\+\s+", title)]
    slash = [s.strip() for s in re.split(r"\s+(?:\+|/)\s+", title)]
    readings = [legacy] if slash == legacy else [legacy, slash]
    recovered = [_recover_visible_bill(section, list(names)) for names in readings]
    valid = [people for people in recovered if people is not None]
    if valid:
        return valid[0] if len(valid) == 1 else None
    return _artist_origin_cards(html, title, city)


def canonical_dated_artist_badge(raw, nodes, html, url, when):
    """Recover a sole named act from an exact dated visible artist card.

    Some canonical Event pages omit performer or use a generic Organization.
    Never coerce that type by itself. Require an independent matching H1,
    repeated named artist heading, complete dated card and literal genre
    badge. A contradictory or multiple structured bill is never replaced.
    Source, location and address are verified by the existing callers.
    """
    import official_html_evidence as visible

    title = raw.get("name")
    if (len(nodes) != 1 or raw.get("url") != url
            or discover.iso_day(raw.get("startDate")) != when
            or not isinstance(title, str) or not 2 <= len(title.strip()) <= 120
            or discover.reject_listing(title)
            or re.search(r"[+/&,;]|\b(?:feat|featuring|festival)\b", title, re.I)
            or raw.get("genre") not in (None, "", [])
            or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES):
        return raw
    performer = raw.get("performer")
    if performer not in (None, "", []):
        if (not isinstance(performer, dict)
                or bridge._event_types(performer.get("@type")) != {"Organization"}
                or normal(performer.get("name")) != normal(title)
                or set(performer) - {"@type", "name"}):
            return raw

    class PublicBlocks(visible.VisibleBlocks):
        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if not self.ignored and tag not in visible.VOID and (
                    tag == "template" or "hidden" in values
                    or normal(values.get("aria-hidden")) == "true"
                    or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                 values.get("style") or "", re.I)):
                self.ignored = 1
                return
            super().handle_starttag(tag, attrs)

    def day(value):
        # French short months, always with a complete day and year.
        result = visible._date_in(value)
        if result:
            return result
        found = re.fullmatch(
            r"(?:(?:lun|mar|mer|jeu|ven|sam|dim) )?([0-3]?\d) "
            r"(janv|fevr|mars|avr|mai|juin|juil|aout|sept|oct|nov|dec) (20\d{2})",
            normal(value))
        if not found:
            return None
        months = ("janv", "fevr", "mars", "avr", "mai", "juin",
                  "juil", "aout", "sept", "oct", "nov", "dec")
        try:
            return dt.date(int(found[3]), months.index(found[2]) + 1,
                           int(found[1])).isoformat()
        except ValueError:
            return "_invalid_date"

    parsed = PublicBlocks()
    parsed.feed(html)
    parsed.close()
    blocks = parsed.blocks
    headings = [i for i, (kind, _) in enumerate(blocks) if kind == "h1"]
    if len(headings) != 1 or normal(blocks[headings[0]][1]) != normal(title):
        return raw
    tail = blocks[headings[0]+1:]
    section = []
    for kind, value in tail:
        if normal(value) in visible.END_SECTION | {
                "a voir aussi", "vous devriez aimer", "autres evenements"}:
            break
        section.append((kind, value))
    matches = [i for i, (kind, value) in enumerate(section)
               if kind in {"h2", "h3", "h4"} and normal(value) == normal(title)]
    if len(matches) != 1:
        return raw
    i = matches[0]
    # Only a compact event header: full date(s) before the repeated artist
    # heading and its own date + standalone genre immediately afterwards.
    before = section[:i]
    after = section[i+1:i+3]
    if (not 1 <= len(before) <= 3 or any(k not in {"span", "text", "p", "time", "li"}
                or day(v) != when for k, v in before)
            or len(after) != 2
            or any(k not in {"span", "text", "p", "time", "li", "strong"} for k, _ in after)
            or day(after[0][1]) != when):
        return raw
    badge = normal(after[1][1])
    allowed = {normal(g): g.title() for g in triage.POSITIVE_GENRES
               if normal(g) != "hardcore"}
    # Exact Rock is already an accepted explicitly named EVENT card label.
    allowed["rock"] = "Rock"
    if badge not in allowed:
        return raw
    return {**raw, "performer": {"@type": "MusicGroup", "name": title.strip()},
            "genre": [allowed[badge]]}


def _visible_official_artist_links(html, title, names, event_url):
    """Exact named artist section + explicitly labelled official website.

    Only the authenticated canonical event can delegate this evidence.
    Never use a global link list, venue footer, recommendation or hidden
    markup. The caller independently rechecks the named artist profile.
    """
    from urllib.parse import urljoin
    import official_html_evidence as visible

    if not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES:
        return {}

    class ArtistLinks(visible.VisibleBlocks):
        def __init__(self):
            super().__init__()
            self.anchor = None
            self.invalid_anchor = False

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if not self.ignored and tag not in visible.VOID and (
                    tag == "template" or "hidden" in values
                    or normal(values.get("aria-hidden")) == "true"
                    or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                 values.get("style") or "", re.I)):
                if self.anchor is not None:
                    self.invalid_anchor = True
                self.ignored = 1
                return
            if not self.ignored and tag == "a":
                self.anchor = [values.get("href"), []]
                self.invalid_anchor = any(frame[0].startswith("h") for frame in self.frames)
            super().handle_starttag(tag, attrs)

        def handle_data(self, data):
            if self.anchor is not None and not self.ignored:
                self.anchor[1].append(data)
            super().handle_data(data)

        def handle_endtag(self, tag):
            if tag == "a" and not self.ignored and self.anchor is not None:
                href, parts = self.anchor
                if (not self.invalid_anchor and isinstance(href, str)
                        and normal(" ".join(parts)) in {"site officiel", "official website",
                            "official site", "site web officiel"}):
                    self.blocks.append(("official-artist-link", href))
                self.anchor = None
            super().handle_endtag(tag)

    parsed = ArtistLinks()
    try:
        parsed.feed(html)
        parsed.close()
    except (ValueError, TypeError, RecursionError):
        return {}
    headings = [i for i, (tag, _) in enumerate(parsed.blocks) if tag == "h1"]
    if len(headings) != 1 or normal(parsed.blocks[headings[0]][1]) != normal(title):
        return {}
    known = {normal(n): n for n in names}
    active = None
    seen = {}
    links = {}
    for tag, value in parsed.blocks[headings[0]+1:]:
        if tag != "official-artist-link" and normal(value) in visible.END_SECTION | {
                "vous devriez aimer", "nous vous recommandons egalement", "we also recommend",
                "autres evenements"}:
            break
        if tag.startswith("h"):
            active = normal(value) if tag in {"h2", "h3", "h4"} and normal(value) in known else None
            if active:
                seen[active] = seen.get(active, 0) + 1
        elif tag == "official-artist-link" and active:
            # Keep all labelled destinations, even invalid ones, so a second
            # competing link cannot silently be discarded as if unambiguous.
            links.setdefault(active, set()).add(value)
    result = {}
    for key, targets in links.items():
        if seen.get(key) != 1 or len(targets) != 1:
            continue
        try:
            target = urljoin(event_url, next(iter(targets)))
            parts = urlsplit(target)
            if (intake.valid_https(target) and not parts.query and not parts.fragment
                    and target.rstrip("/") != event_url.rstrip("/")):
                result[known[key]] = target
        except (ValueError, TypeError):
            continue
    return result


def canonical_named_artist_introduction(raw, nodes, html, url, when):
    """Recover one missing performer from a named opening musical assertion.

    An H1 alone, a concert genre badge, influences or names in a biography
    never identify a missing bill. This fallback requires the current unique
    canonical dated Event, the same single H1 and a directly named musical
    role + specific genre in its own first visible paragraph. The caller
    independently verifies the source and the actual physical venue.
    """
    import official_html_evidence as visible
    from automation.concerts import artist_official_bio as biographies
    from automation.concerts.open_world_visible_cards import _PresentedBlocks

    title = raw.get("name")
    if (len(nodes) != 1 or raw.get("url") != url
            or discover.iso_day(raw.get("startDate")) != when
            or raw.get("performer") not in (None, "", [])
            or not isinstance(title, str) or not 2 <= len(title.strip()) <= 120
            or not normal(title) or discover.reject_listing(title)
            or triage.NONCONCERT.search(normal(title))
            or re.search(r"[+/&,;:()\[\]]|\b(?:feat|featuring|festival|fest|avec)\b",
                         title, re.I)
            or bridge.is_unnamed_performer(title)
            or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES):
        return None

    parser = _PresentedBlocks()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return None
    if parser.tainted:
        return None
    headings = [(i, t) for i, (k, t) in enumerate(parser.blocks) if k == "h1"]
    if len(headings) != 1 or normal(headings[0][1]) != normal(title):
        return None
    section = []
    for kind, value in parser.blocks[headings[0][0]+1:]:
        if normal(value) in visible.END_SECTION | {
                "vous devriez aimer", "nous vous recommandons egalement",
                "we also recommend", "a voir aussi", "autres evenements"}:
            break
        section.append((kind, value))
    # A second act, an announced support or competing heading belongs to a
    # full-roster reader, not this single-artist fallback.
    if len(section) > 160 or any(
            k in {"h2", "h3", "h4", "h5"} and normal(v) != normal(title)
            for k, v in section):
        return None
    if any(re.search(
            r"\b(?:premiere partie|first support|special guests?|"
            r"support act|en ouverture|annulee?|reportee?|"
            r"cancelled|postponed|rescheduled)\b", normal(v))
            for _, v in section):
        return None
    dates = {d for _, v in section for d in [visible._date_in(v)] if d}
    if dates and dates != {when}:
        return None
    paragraphs = [v for k, v in section if k == "p" and normal(v) != normal(title)]
    if not paragraphs or len(paragraphs[0]) > 2000:
        return None
    clause = re.split(r"[,;.!?](?:\s|$)", paragraphs[0].strip(), maxsplit=1)[0]
    text = normal(clause)
    if re.search(r"\b(?:pas|sans|ne|ni|not|never|tribute|hommage|"
                 r"influences?|influenced|inspire|reprises?|covers?)\b", text):
        return None
    labels = {normal(g): g.title() for g in (*biographies.BIO_GENRES, "nu metal")}
    genre = "|".join(re.escape(g) for g in sorted(labels, key=len, reverse=True))
    country = (r"(?:francais|francaise|anglais|anglaise|britannique|"
               r"americain|americaine|allemand|allemande|belge|"
               r"canadien|canadienne|suedois|suedoise|norvegien|norvegienne)")
    # The opening grammatical assertion must identify the exact H1 artist,
    # its musical role and a full explicit style. A formation year is not
    # used as the event date.
    match = re.fullmatch(
        re.escape(normal(title)) + r" (?:est|sont) (?:un|une) "
        r"(?:groupe|duo|trio|quatuor|collectif|artiste|musicien|musicienne)"
        r"(?: " + country + r")? (?:de|du|d) (" + genre + r")"
        r"(?: (?:forme|formee|fonde|fondee|cree|creee) en (?:19|20)[0-9]{2})?",
        text)
    if match is None:
        return None
    return [{"@type": "MusicGroup", "name": title.strip(),
             "genre": labels[match[1]]}]


def canonical_labelled_support_bill(raw, nodes, html, url, when):
    """Recover a missing bill from explicit headliner and support fields.

    Use only the unique current dated Event, matching visible H1, a full
    visible date and named roles before recommendations. A support credit
    proves participation, not musical genre. Existing structured performers
    and event genre labels are never overwritten by this fallback.
    """
    import official_html_evidence as visible
    from automation.concerts.open_world_visible_cards import _PresentedBlocks

    if (len(nodes) != 1 or not isinstance(raw, dict)
            or raw.get("url") not in (None, url)
            or discover.iso_day(raw.get("startDate")) != when
            or raw.get("performer") not in (None, "", [])
            or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES
            or not isinstance(raw.get("name"), str)
            or discover.reject_listing(raw["name"])):
        return raw
    parser = _PresentedBlocks(allow_decorative_svg=True)
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return raw
    if parser.tainted:
        return raw
    blocks = parser.blocks
    headings = [(i, v) for i, (k, v) in enumerate(blocks) if k == "h1"]
    if len(headings) != 1 or normal(headings[0][1]) != normal(raw["name"]):
        return raw
    index = headings[0][0]
    section = []
    for kind, value in blocks[index+1:]:
        if normal(value) in visible.END_SECTION | {
                "a voir aussi", "vous devriez aimer", "autres evenements",
                "nous vous recommandons egalement", "we also recommend"}:
            break
        if kind in {"p", "div", "span", "strong", "li", "text", "time"}:
            # Nested display markup often repeats the identical field.
            if not section or normal(section[-1]) != normal(value):
                section.append(value)
    if len(section) > 160 or any(
            re.search(r"\b(?:annulee?|reportee?|cancelled|postponed|rescheduled)\b", normal(v))
            for v in section):
        return raw
    if {d for v in section[:20] for d in [visible._date_in(v)] if d} != {when}:
        return raw
    head = {"artiste", "artistes", "tete d affiche", "headliner"}
    support = {"premiere partie", "premieres parties", "1re partie",
               "1ere partie", "opening act", "support act", "special guest",
               "special guests"}
    roles = [(i, normal(v)) for i, v in enumerate(section[:80])
             if normal(v) in head | support]
    if (len(roles) != 2 or roles[0][1] not in head
            or roles[1][1] not in support
            or any(i+1 >= len(section) for i, _ in roles)):
        return raw
    primary, guests = [section[i+1].strip() for i, _ in roles]
    if normal(primary) != normal(raw["name"]):
        return raw
    # Delimited names are explicit; never guess boundaries in a sentence,
    # split a band name at an ampersand, or register an unnamed placeholder.
    names = [primary] + [n.strip() for n in re.split(r"\s+\+\s+", guests)]
    keys = [normal(n) for n in names]
    if (not all(keys) or len(set(keys)) != len(keys)
            or any(not 2 <= len(n) <= 120 or len(n.split()) > 15
                   or bridge.is_unnamed_performer(n)
                   or normal(n) in head | support | {"dj set", "surprise", "a confirmer"}
                   or re.search(r"[:;!?]|\b(?:billetterie|tickets?|concerts?|"
                                r"organisateur|placement|tarif|avec|tba)\b", n, re.I)
                   for n in names)
            or re.search(r"\s+[+/]\s+|[;]", primary)):
        return raw
    completed = {**raw, "performer": [
        {"@type": "MusicGroup", "name": n} for n in names]}
    if raw.get("genre") in (None, "", []):
        # A compact event-category badge immediately before H1 is separate
        # from performer fields. Retain it only as event-level evidence.
        prior = []
        for kind, value in blocks[max(0, index-8):index]:
            if kind in {"p", "li", "span", "div", "strong", "text"}:
                if not prior or normal(prior[-1]) != normal(value):
                    prior.append(value)
        if len(prior) >= 2 and normal(prior[-2]) == "concert":
            label = prior[-1].strip()
            if normal(label) == "rock" or visible._explicit_label(label):
                completed["genre"] = [label]
    return completed


def complete_untyped_structured_bill(raw, nodes, html, url, when, *, city=None):
    """Repair performer typing, never change the declared roster's identity.

    Strings and names with missing/Organization type may be real musical
    performers. Require the exact complete independently credited visible
    bill before adding a musical type. Other typed entities, nameless
    references, duplicate names and incompatible lineups remain unchanged.
    Existing genres and other performer fields are retained.
    """
    import official_html_evidence as visible
    if (not isinstance(raw, dict) or len(nodes) != 1
            or raw.get("url") not in (None, url)
            or discover.iso_day(raw.get("startDate")) != when
            or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES
            or discover.reject_listing(raw.get("name"))):
        return raw
    bill = raw.get("performer")
    if bill in (None, "", [], {}) or bridge.official_named_bill(bill):
        return raw
    entries = bill if isinstance(bill, list) else [bill]
    people = []
    for item in entries:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            return raw
        name = item.get("name")
        if (not isinstance(name, str) or not 2 <= len(name.strip()) <= 120
                or not normal(name) or bridge.is_unnamed_performer(name)):
            return raw
        types = bridge._event_types(item.get("@type"))
        if types & {"MusicGroup", "Person"}:
            people.append(dict(item))
        elif (item.get("@type") in (None, "", [])
              or types == {"Organization"}):
            # Do not let an untyped organizer/URL become a new linked source.
            # Only an explicitly confirmed musical identity may be retyped.
            people.append({**item, "@type": "MusicGroup"})
        else:
            return raw
    keys = [normal(p["name"]) for p in people]
    if len(set(keys)) != len(keys):
        return raw
    empty = {**raw, "performer": None}
    # Reuse the visible readers with their exact H1, named role/credit,
    # cancellation, recommendation and genre-provenance checks.
    witnesses = []
    credits = visible.inline_artist_credits(html, raw.get("name"))
    if credits:
        witnesses.append((credits, raw.get("genre")))
    cards = _artist_origin_cards(html, raw.get("name"), city)
    if cards:
        witnesses.append((cards, raw.get("genre")))
    for result in (canonical_labelled_support_bill(empty, nodes, html, url, when),
                   canonical_dated_artist_badge(empty, nodes, html, url, when)):
        if bridge.official_named_bill(result.get("performer")):
            persons = result["performer"]
            witnesses.append((persons if isinstance(persons, list) else [persons],
                              result.get("genre")))
    introduction = canonical_named_artist_introduction(empty, nodes, html, url, when)
    if introduction:
        witnesses.append((introduction, raw.get("genre")))
    if not witnesses or any(
            [normal(p.get("name")) for p in roster] != keys
            for roster, _ in witnesses):
        return raw
    # Retain deterministic first evidence ordering; do not combine conflicting
    # genre assertions from competing readers. The existing genre gate still
    # decides if this event belongs in Grosses Ondes.
    roster, event_genre = witnesses[0]
    for person, witness in zip(people, roster):
        if person.get("genre") in (None, "", []) and witness.get("genre"):
            person["genre"] = witness["genre"]
    if not bridge.official_named_bill(people):
        return raw
    completed = {**raw, "performer": people}
    if raw.get("genre") in (None, "", []) and event_genre:
        completed["genre"] = event_genre
    return completed


def event_genres(raw, official_url, *, fetch=None, cache=None, html=None,
                 profile_scan_day=None):
    """Replay a venue-attributed performer identity, never a name-only match.

    The authenticated individual MusicEvent may describe its named performer
    directly or explicitly link to a fresh external profile describing that
    same MusicGroup or musician and a relevant genre. No registry tags,
    MusicBrainz match, unrelated Event, or general venue genre is authority.
    """
    genres, scope = bridge.event_genres_from_own_bill(raw)
    if triage.genre_evidence({
            "classification": genres, "genreEvidenceScope": scope,
            "officialDetailFound": True}):
        return genres, scope
    if fetch is None or not bridge._event_types(raw.get("@type")) & {"MusicEvent", "Event"}:
        return genres, scope
    from automation.concerts import open_world_artist_genre as profiles
    from automation.concerts import artist_official_bio as biographies
    bill = bridge.official_named_bill(raw.get("performer"))
    if not bill:
        return genres, scope
    names = set(bill[0])
    people = raw.get("performer")
    people = people if isinstance(people, list) else [people]
    # The authenticated event may describe a named artist directly, with
    # no artist URL or external directory. Structured genre conflicts cannot
    # be replaced by prose. All fields are replayed by the Publisher.
    linked = []
    visible_linked = []
    same_as_linked = []
    visible_links = (_visible_official_artist_links(html, raw.get("name"), names, official_url)
                     if raw.get("url") == official_url else {})
    for person in people:
        if not isinstance(person, dict):
            continue
        name = person.get("name")
        if (not isinstance(name, str) or name.strip() not in names
                or not bridge._event_types(person.get("@type")) & {"MusicGroup", "Person"}
                or person.get("genre") not in (None, "", [])):
            continue
        inline_labels = _direct_artist_description(name, person.get("description"))
        if not inline_labels:
            inline_labels = _visible_artist_description(html, raw.get("name"), name)
        if inline_labels:
            return inline_labels, "official_artist_in_event_detail"
        if ("MusicEvent" not in bridge._event_types(raw.get("@type"))
                and raw.get("url") != official_url):
            # A generic Event needs explicit canonical identity before it
            # can delegate genre evidence to a named performer profile.
            # The callers already require independent source attribution,
            # the exact date, venue and explicitly typed musical roster.
            continue
        target = person.get("url")
        from_visible = target in (None, "") and name.strip() in visible_links
        if from_visible:
            target = visible_links[name.strip()]
        if target in (None, "") and raw.get("url") == official_url:
            # A canonical authenticated event can explicitly identify its
            # performer via sameAs instead of url. Reuse discovery's bounded
            # dedicated-site filter, but never its cached research as proof.
            # Competing destinations are held, not resolved by genre.
            from automation.concerts import open_world_site_research as research
            targets = research._performer_same_as(person, official_url)
            if len(targets) == 1:
                same_as_linked.append((name.strip(), next(iter(targets))))
            continue
        host = intake.valid_https(target)
        if not host:
            continue
        try:
            probe.checked_uri(target, host)
            same_origin = host == intake.valid_https(official_url)
            if same_origin:
                # A venue can host its own individually attributed artist
                # profile. A link back to the event, homepage or query-only
                # variant is not a separate named profile.
                path = urlsplit(target).path.rstrip("/")
                if (not path or path == urlsplit(official_url).path.rstrip("/")
                        or urlsplit(target).query or urlsplit(target).fragment):
                    continue
        except (ValueError, TypeError):
            continue
        (visible_linked if from_visible else linked).append((name.strip(), target))
    linked.extend(visible_linked)  # Preserve prior signed structured-profile order.
    # Bound requests, not lineup size. Unlinked performers do not consume
    # the budget; an eligible act can be anywhere on the official bill.
    shared = cache if cache is not None else {}
    unique_links = list(dict.fromkeys(linked))
    # Preserve the original first four checks for existing signed approvals.
    # An additional bounded window reaches later linked performers, with the
    # producer and independent Publisher using the same signed review day.
    selected_links = unique_links[:4]
    tail = unique_links[4:]
    if tail and type(profile_scan_day) is dt.date:
        offset = profile_scan_day.toordinal() % len(tail)
        selected_links += (tail[offset:] + tail[:offset])[:4]
    # Do not change the existing signed-profile order or rotation. Only
    # consume unused request slots for sameAs, and never relax profile
    # identity to biography prose on this additional evidence path.
    remaining = (8 if type(profile_scan_day) is dt.date else 4) - len(selected_links)
    new_links = [pair for pair in dict.fromkeys(same_as_linked)
                 if pair not in unique_links]
    if new_links and type(profile_scan_day) is dt.date:
        offset = profile_scan_day.toordinal() % len(new_links)
        new_links = new_links[offset:] + new_links[:offset]
    same_as_selected = set(new_links[:remaining])
    selected_links += new_links[:remaining]
    for name, target in selected_links:
        try:
            html = fetch(target, shared)
            try:
                labels = profiles.profile_genres(html, name)
            except profiles.MissingStructuredArtistGenre:
                if (name, target) in same_as_selected:
                    continue
                if intake.valid_https(target) == intake.valid_https(official_url):
                    # A same-venue page must independently identify the exact
                    # musician in structured data. Do not infer an artist genre
                    # from the venue's own About page or general prose.
                    continue
                # Only a biography explicitly linked from the venue-attributed
                # performer page, on that same HTTPS host. At most one extra
                # fetch per linked performer. Never search by name or trust
                # cached directory hints here.
                bio_url = biographies.linked_official_biography(html, target, target)
                if bio_url:
                    probe.checked_uri(bio_url, intake.valid_https(target))
                    bio_html = fetch(bio_url, shared)
                    source = {"artistId": "linked-performer", "sourceRole": "artist_official",
                              "enabled": True, "url": target}
                    roster = {"artists": [{"id": "linked-performer", "name": name,
                                           "aliases": []}]}
                    fact = biographies.verify_official_biography(
                        source, roster, bio_html, bio_url, bio_url, dt.date.today())
                    labels = fact["genres"]
                else:
                    # The venue's exact MusicEvent explicitly links this
                    # performer. Re-fetch its named self-description directly,
                    # without trusting directory or cached research claims.
                    labels = biographies.direct_artist_description(html, name)
        except (ValueError, TypeError, KeyError, OSError, TimeoutError, RecursionError):
            continue
        if triage.genre_evidence({"classification": labels}):
            return labels, "official_artist_in_event_detail"
    return genres, scope


def _exact_location_description(location, venue):
    """Accept an exact published French address in THIS Event's Place.

    Some schema.org producers serialize an empty PostalAddress and put the
    complete address in Place.description. Never use page-wide prose, another
    Event, a city centroid, or contradict populated structured address fields.
    Called only after the source's independent venue identity is verified.
    """
    from html import unescape

    addr = location.get("address")
    if not isinstance(addr, dict):
        return False
    street, postal, city = (venue.get(k) for k in
                            ("address", "postalCode", "city"))
    if (not isinstance(street, str) or len(normal(street)) < 5
            or not isinstance(postal, str) or not re.fullmatch(r"[0-9]{5}", postal)
            or not isinstance(city, str) or not normal(city)):
        return False
    for field, expected in (("streetAddress", street), ("postalCode", postal),
                            ("addressLocality", city)):
        value = addr.get(field)
        if value not in (None, "") and normal(value) != normal(expected):
            return False
    for country in (addr.get("addressCountry"), location.get("country"),
                    location.get("addressCountry")):
        if country in (None, ""):
            continue
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        if normal(country) not in {"fr", "france", "republique francaise"}:
            return False
    description = location.get("description")
    if not isinstance(description, str) or not 5 <= len(description) <= 1000:
        return False
    value = normal(unescape(description))
    expected = normal(street + " " + postal + " " + city)
    # The venue address must be the leading, contiguous complete address.
    # A second postal code makes the physical location ambiguous.
    return (value == expected or value.startswith(expected + " ")) and (
        re.findall(r"(?<![0-9])[0-9]{5}(?![0-9])", value) == [postal])


def _unique_address_event(nodes, url):
    """Allow visible address replay only for one canonical event on this page.

    Other structured cards must have explicit different HTTPS paths and
    distinct nonempty titles. Unidentified, conflicting or repeated current
    event nodes remain ambiguous; never borrow another node's address.
    """
    if len(nodes) == 1:
        return True
    matches = [node for node in nodes if node.get("url") == url]
    if len(matches) != 1:
        return False
    target = matches[0]
    title = normal(target.get("name"))
    if not title:
        return False
    try:
        primary = urlsplit(url)
        for node in nodes:
            if node is target:
                continue
            other = node.get("url")
            other_title = normal(node.get("name"))
            if not isinstance(other, str) or not other_title or other_title == title:
                return False
            parsed = urlsplit(other)
            if (parsed.scheme != "https" or parsed.netloc != primary.netloc
                    or not parsed.path or parsed.query or parsed.fragment
                    or parsed.path.rstrip("/") == primary.path.rstrip("/")):
                return False
    except (ValueError, TypeError):
        return False
    return True


class AddressReplayHeld(ValueError):
    """Fixed private diagnostics; the public refusal message stays identical."""
    CODES = frozenset({"structured_place_or_canonical_missing", "catalogue_address_unusable",
                       "visible_page_unusable", "structured_address_conflict",
                       "structured_country_conflict", "structured_description_conflict",
                       "visible_heading_mismatch", "visible_date_conflict",
                       "visible_address_conflict", "visible_named_address_not_found",
                       "ambiguous_event_nodes", "structured_address_type_unsupported",
                       "structured_text_address_unconfirmed",
                       "text_place_or_canonical_unconfirmed", "text_place_type_unconfirmed",
                       "text_canonical_unconfirmed", "text_catalogue_address_unusable",
                       "text_address_shape_unusable", "text_parallel_address_conflict",
                       "text_parallel_country_conflict", "text_parallel_description_conflict",
                       "text_postcode_not_unique_exact", "text_postcode_absent",
                       "text_postcode_multiple", "text_postcode_conflict",
                       "text_country_or_official_binding_missing",
                       "text_access_prefix_without_official_binding",
                       "text_normalized_postal_core_mismatch"})

    def __init__(self, message, diagnostics):
        super().__init__(message)
        self.address_replay_diagnostics = tuple(sorted(set(diagnostics) & self.CODES))


def _missing_address_from_own_visible_event(raw, event, venue, html, *, diagnostics=None,
                                           partial_text=None):
    """Recover an absent address, or a separately checked partial text address.

    This route is called after independent source attribution and the
    structured date, title roster and named Place have matched. Never use a
    footer, recommendation, unrelated event, or a conflicting populated
    structured address. The already published street/postcode must match.
    """
    import existing_venue_geo_evidence as geo_evidence
    from venue_address_osm_source import eligible_address

    def reject(code):
        if diagnostics is not None:
            diagnostics.add(code)
        return False

    location = raw.get("location")
    if (not isinstance(location, dict)
            or location.get("address") not in (None, "")
            or not bridge._event_types(location.get("@type")) & {"Place", "MusicVenue"}
            or raw.get("url") not in (event.get("officialUrl"), None)
            or (raw.get("url") is None and (partial_text is None or not
                official_source.official_origin(venue, event["officialUrl"], exclusive=True)))):
        return reject("structured_place_or_canonical_missing")
    if not eligible_address(venue) or geo_evidence.eligible(venue):
        return reject("catalogue_address_unusable")
    if not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES:
        return reject("visible_page_unusable")
    for field, expected in (("addressLocality", venue["city"]),
                            ("postalCode", venue["postalCode"]),
                            ("streetAddress", venue["address"])):
        if location.get(field) not in (None, "") and normal(location[field]) != normal(expected):
            return reject("structured_address_conflict")
    for field in ("country", "addressCountry"):
        country = location.get(field)
        if country not in (None, ""):
            if isinstance(country, dict):
                country = country.get("name") or country.get("@id")
            if normal(country) not in {"fr", "france", "republique francaise"}:
                return reject("structured_country_conflict")
    if location.get("description") not in (None, "") and not _exact_location_description(
            dict(location, address={}), venue):
        return reject("structured_description_conflict")
    parsed = geo_evidence.AddressBlocks()
    parsed.feed(html)
    parsed.close()
    headings = [(i, text) for i, (tag, text) in enumerate(parsed.blocks)
                if tag == "h1"]
    if len(headings) != 1 or normal(headings[0][1]) != normal(raw.get("name")):
        return reject("visible_heading_mismatch")
    # Visible event content only. The structured exact date has already
    # been checked; a conflicting explicit nearby visible date still holds.
    index = headings[0][0]
    detail = []
    for tag, text in parsed.blocks[index + 1:index + 161]:
        if normal(text) in geo_evidence.STOP | {
                "vous devriez aimer", "nous vous recommandons egalement",
                "we also recommend", "a voir aussi"}:
            break
        detail.append((tag, text))
    dates = {geo_evidence._event_day(text)
             for _, text in parsed.blocks[max(0, index-6):index] + detail[:12]
             if geo_evidence._event_day(text)}
    if dates and dates != {event["date"]}:
        return reject("visible_date_conflict")
    lines = [(tag, line.strip()) for tag, text in detail
             for line in text.split("\u241e") if line.strip()]
    def named_parent_location(line):
        if geo_evidence._named_location(line, venue):
            return True
        # A single authenticated physical venue can label its internal
        # room after the exact parent name. Only explicit separators and
        # ordinary internal-space labels qualify, never arbitrary suffixes.
        parts = re.split(r"\s+[-–—]\s+", line.strip())
        return (len(parts) == 2
                and geo_evidence._named_location(parts[0], venue)
                and normal(parts[1]) in {
                    "club", "le club", "grande salle", "la grande salle",
                    "petite salle", "la petite salle",
                    "main room", "small room",
                })

    observed = set()
    for i, (_, line) in enumerate(lines):
        if not named_parent_location(line):
            continue
        for tag, candidate in lines[i+1:i+4]:
            if tag.startswith("h") or geo_evidence.NONVENUE.search(normal(candidate)):
                break
            # French typography may group postal digits as "35 000".
            candidate = re.sub(r"\b(\d{2})\s+(\d{3})\b(?=\s)", r"\1\2", candidate)
            if not re.search(r"\b\d{5}\b", candidate):
                continue
            # A civic forecourt name may precede the street, separated
            # explicitly by a dash. It never substitutes for the street.
            access = re.match(r"^(parvis\s+[A-Za-zÀ-ÿ'’ .\-]{2,100}?)\s+[-–—]\s+",
                              candidate, flags=re.I)
            candidate = re.sub(r"^parvis\s+[^–—]{1,100}?\s+[-–—]\s+",
                               "", candidate, flags=re.I)
            candidate = re.sub(r"\s+[-–—]\s+(?=\d{5}\s)", " ", candidate)
            # This replay compares an already verified catalogue address;
            # unlike discovery, it must also accept complete compound street
            # labels (e.g. street + business park separated by a comma).
            # Never infer a street from this text or match a mere substring.
            postal_codes = re.findall(r"\b\d{5}\b", candidate)
            expected = normal(" ".join(venue[k] for k in ("address", "postalCode", "city")))
            actual = normal(candidate)
            if (postal_codes != [venue["postalCode"]]
                    or actual not in {expected, expected + " france"}):
                return reject("visible_address_conflict")
            if partial_text is not None:
                # The structured text is a partial claim, not missing data.
                # It must match the exact street or an access name explicitly
                # present in this same verified visible address line.
                street, city = normal(venue["address"]), normal(venue["city"])
                valid = {street, street + " " + city}
                # Some official schemas repeat the already named Place
                # in its address field. This is a missing street, not an
                # alternative street. Accept only the exact venue name,
                # after the same visible full postal address comparison.
                if (normal(raw["location"].get("name")) == normal(venue["name"])
                        and official_source.official_origin(
                            venue, event["officialUrl"], exclusive=True)):
                    valid.add(normal(venue["name"]))
                if access:
                    prefix = normal(access[1])
                    valid.update({prefix, prefix + " " + city,
                                  prefix + " " + street,
                                  prefix + " " + street + " " + city})
                if partial_text not in valid:
                    return reject("structured_address_conflict")
            observed.add((normal(venue["address"]), venue["postalCode"]))
    if observed != {(normal(venue["address"]), venue["postalCode"])}:
        return reject("visible_named_address_not_found")
    return True


# Fixed replay stages in validation order; never retain exception text from
# network content. The deepest completed identity check identifies the useful
# next repair when unrelated recommendation nodes are also present.
_REPLAY_REASONS = (
    ("first-party music event schema required", "event_type"),
    ("festival, cancelled or non-concert title is not a concert", "nonconcert_title"),
    ("individual event canonical URL differs", "canonical_url_mismatch"),
    ("official event date differs", "event_date_mismatch"),
    ("official concert not confirmed", "event_not_confirmed"),
    ("named official artists missing", "named_bill_missing_or_ambiguous"),
    ("signed title differs from individual MusicEvent bill", "signed_title_mismatch"),
    ("artist IDs or names differ from individual official MusicEvent", "signed_artist_identity_mismatch"),
    ("first-party event names another venue", "venue_name_mismatch"),
    ("physical venue address absent", "venue_address_missing"),
    ("event takes place outside France", "venue_country_unconfirmed"),
    ("first-party postal address differs from published venue", "venue_postal_identity_mismatch"),
    ("official street conflicts with published venue", "venue_street_mismatch"),
    ("no explicit metal/rock/punk event-or-artist genre", "relevant_genre_missing"),
    ("signed genre differs from first-party MusicEvent", "signed_genre_mismatch"),
)


def _replay_reason(exc):
    if isinstance(exc, ValueError):
        for message, code in _REPLAY_REASONS:
            if str(exc) == "Unlisted official source: " + message:
                return code
    return "invalid_event_node"


def _official_incomplete_venue_address(raw, event, venue):
    """A known official room need not wait for its historical pin correction.

    Only an explicitly incomplete, already-published municipal/unchecked
    site may use its own complete French postal address. This is concert
    identity evidence, NOT permission to alter the venue or its coordinates.
    Populated catalogue fields and explicit source fields must still agree.
    """
    import existing_venue_geo_evidence as geo
    from venue_address_osm_source import eligible_address

    missing = {"", "a verifier", "adresse exacte a verifier"}
    old_street, old_postal = venue.get("address"), venue.get("postalCode")
    if (not geo.eligible(venue)
            or not (normal(old_street) in missing or normal(old_postal) in missing)
            or raw.get("url") != event.get("officialUrl")):
        return False
    place = raw.get("location")
    if (not isinstance(place, dict)
            or not bridge._event_types(place.get("@type")) & {"Place", "MusicVenue"}):
        return False
    address = place.get("address")
    if (not isinstance(address, dict)
            or "PostalAddress" not in bridge._event_types(address.get("@type"))):
        return False
    street, postal, city = (address.get(k) for k in
                            ("streetAddress", "postalCode", "addressLocality"))
    if (not all(isinstance(x, str) for x in (street, postal, city))
            or not normal(city) or normal(city) != normal(venue.get("city"))
            or not re.fullmatch(r"[0-9]{5}", postal)
            or not eligible_address(dict(venue, address=street, postalCode=postal))
            or not geo.STREET.fullmatch(street.strip())
            or geo.NONVENUE.search(normal(street))):
        return False
    # Check the department when its postal prefix is unambiguous. Corsica's
    # postal codes do not distinguish the two administrative departments.
    department = venue.get("department")
    prefix = ("20" if department in {"2A", "2B"} else department)
    if (not isinstance(prefix, str) or not re.fullmatch(r"[0-9]{2,3}", prefix)
            or not postal.startswith(prefix)):
        return False
    for old, fresh in ((old_street, street), (old_postal, postal)):
        if normal(old) not in missing and normal(old) != normal(fresh):
            return False
    country = address.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name") or country.get("@id")
    if normal(country) not in {"fr", "france", "republique francaise"}:
        return False
    for field, expected in (("streetAddress", street), ("postalCode", postal),
                            ("addressLocality", city)):
        if place.get(field) not in (None, "") and normal(place[field]) != normal(expected):
            return False
    for country in (place.get("country"), place.get("addressCountry")):
        if country in (None, ""):
            continue
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        if normal(country) not in {"fr", "france", "republique francaise"}:
            return False
    return True


def official_place_city_suffix(raw, venue, url):
    """Recognize an exact room name with city suffix or optional article.

    Only a canonical event on the independently registered official origin
    may use this alternative. Article-only variants require the complete
    matching physical postal address; city suffixes retain their existing
    narrowly defined incomplete historical pin contract. Never infer the
    place from the hostname or accept a different room.
    """
    if (raw.get("url") != url
            or not official_source.official_origin(venue, url)):
        return False
    place = raw.get("location")
    if not isinstance(place, dict) or not (
            bridge._event_types(place.get("@type")) & {"Place", "MusicVenue"}):
        return False
    name, city = normal(venue.get("name")), normal(venue.get("city"))
    observed = normal(place.get("name"))
    if not name or not city or not observed:
        return False
    city_suffix = observed in {name + " " + city, name + " de " + city}
    # A missing/added initial article is not an alias or fuzzy match.
    # Require the entire remaining name, and never swap two articles.
    def without_article(value):
        return re.sub(r"^(?:le|la|les|l)\s+", "", value)
    article_variant = (
        (without_article(name) == observed and observed != name)
        or (without_article(observed) == name and observed != name))
    if not city_suffix and not article_variant:
        return False
    addr = place.get("address")
    if not isinstance(addr, dict) or "PostalAddress" not in bridge._event_types(addr.get("@type")):
        return False
    if city_suffix and _official_incomplete_venue_address(raw, {"officialUrl": url}, venue):
        return True
    from venue_address_osm_source import eligible_address
    if not eligible_address(venue):
        return False
    for field, expected in (("streetAddress", venue["address"]),
                            ("postalCode", venue["postalCode"]),
                            ("addressLocality", venue["city"])):
        if not normal(addr.get(field)) or normal(addr[field]) != normal(expected):
            return False
        if place.get(field) not in (None, "") and normal(place[field]) != normal(expected):
            return False
    country = addr.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name") or country.get("@id")
    if normal(country) not in {"fr", "france", "republique francaise"}:
        return False
    for country in (place.get("country"), place.get("addressCountry")):
        if country in (None, ""):
            continue
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        if normal(country) not in {"fr", "france", "republique francaise"}:
            return False
    return True


def _exact_text_postal_address(raw, event, venue, *, diagnostics=None,
                               unique_event_on_page=False):
    """Schema.org permits address as Text; require the full known French site."""
    def reject(code):
        if diagnostics is not None:
            diagnostics.add(code)
        return False

    import existing_venue_geo_evidence as geo
    from venue_address_osm_source import eligible_address
    place = raw.get("location")
    if (not isinstance(place, dict)
            or not bridge._event_types(place.get("@type")) & {"Place", "MusicVenue"}):
        return reject("text_place_type_unconfirmed")
    canonical = raw.get("url")
    if canonical != event.get("officialUrl"):
        # A URL-less node is acceptable only on a uniquely identified live
        # event page of the registered venue itself. All other event identity
        # fields have already been checked by _event. Never accept a
        # conflicting URL, an ambiguous page, or an unbound origin.
        if not (canonical is None and unique_event_on_page is True
                and normal(place.get("name")) == normal(venue.get("name"))
                and official_source.official_origin(venue, event["officialUrl"])):
            return reject("text_canonical_unconfirmed")
    if not eligible_address(venue) or geo.eligible(venue):
        return reject("text_catalogue_address_unusable")
    addr = place.get("address")
    if not isinstance(addr, str) or not 0 < len(addr) <= 500:
        return reject("text_address_shape_unusable")
    for field, expected in (("streetAddress", venue["address"]),
                            ("postalCode", venue["postalCode"]),
                            ("addressLocality", venue["city"])):
        if place.get(field) not in (None, "") and normal(place[field]) != normal(expected):
            return reject("text_parallel_address_conflict")
    country_confirmed = False
    for field in ("country", "addressCountry"):
        country = place.get(field)
        if country not in (None, ""):
            if isinstance(country, dict):
                country = country.get("name") or country.get("@id")
            if normal(country) not in {"fr", "france", "republique francaise"}:
                return reject("text_parallel_country_conflict")
            country_confirmed = True
    if place.get("description") not in (None, "") and not _exact_location_description(
            dict(place, address={}), venue):
        return reject("text_parallel_description_conflict")
    # Structured text may retain HTML character references (e.g. nbsp).
    # Decode once, never strip arbitrary HTML or infer absent address parts.
    from html import unescape
    addr = unescape(addr)
    addr = re.sub(r"\b([0-9]{2})\s+([0-9]{3})\b(?=\s|[,;–—-]|$)", r"\1\2", addr)
    expected = normal(" ".join(venue[k] for k in ("address", "postalCode", "city")))
    actual = normal(addr)
    # An identity-bound official room can describe access via a named
    # forecourt before its unchanged complete street/postcode/city.
    # Never strip a numbered street, administrative address or arbitrary
    # prefix. Unknown origins retain the original explicit-country contract.
    bound = (normal(place.get("name")) == normal(venue.get("name"))
             and bool(official_source.official_origin(venue, event["officialUrl"])))
    if bound:
        access = re.fullmatch(
            r"(parvis\s+[A-Za-zÀ-ÿ'’ .\-]{2,100}?)\s+[-–—]\s+(.+)",
            addr.strip(), flags=re.I)
        if access and not geo.NONVENUE.search(normal(access[1])):
            actual = normal(access[2])
    postal_codes = re.findall(r"\b[0-9]{5}\b", addr)
    if postal_codes != [venue["postalCode"]]:
        if diagnostics is not None:
            diagnostics.add("text_postcode_absent" if not postal_codes else
                            "text_postcode_multiple" if len(postal_codes) > 1 else
                            "text_postcode_conflict")
        return reject("text_postcode_not_unique_exact")
    if actual in {expected + " france", expected + " fr"}:
        return True
    if actual == expected:
        if country_confirmed or bound:
            return True
        return reject("text_country_or_official_binding_missing")
    if not bound and re.match(r"parvis\s+", addr.strip(), flags=re.I):
        return reject("text_access_prefix_without_official_binding")
    return reject("text_normalized_postal_core_mismatch")


def _partial_text_address_from_visible_event(raw, event, venue, html, *, diagnostics=None):
    """Complete a postcode-less structured text from a matching visible address.

    This route is limited to independently registered exclusive venue
    origins. Preserve contradictory structured fields and any present
    postcode; never turn an arbitrary street or access name into an address.
    """
    from html import unescape
    import existing_venue_geo_evidence as geo
    place = raw.get("location")
    if (not isinstance(place, dict)
            or normal(place.get("name")) != normal(venue.get("name"))
            or not official_source.official_origin(
                venue, event["officialUrl"], exclusive=True)):
        return False
    value = place.get("address")
    if not isinstance(value, str) or not 0 < len(value) <= 500:
        return False
    value = unescape(value)
    if (geo.POSTAL_LOOKING.search(value) or re.search(r"[<>/;]|\bou\b", value, re.I)
            or geo.NONVENUE.search(normal(value))):
        return False
    # Explicit France is redundant, but another country cannot be removed.
    partial = re.sub(r"\s+(?:france|fr)$", "", normal(value))
    if not partial:
        return False
    candidate = {**raw, "location": {**place, "address": None}}
    return _missing_address_from_own_visible_event(
        candidate, event, venue, html, diagnostics=diagnostics,
        partial_text=partial)


def complete_missing_official_place_name(raw, nodes, url, venue):
    """Complete an omitted Place name from a uniquely bound official venue.

    A populated name, even if wrong, is never replaced. Require the exact
    current event and its own complete matching street, postcode and city;
    shared official domains cannot disambiguate a missing room name.
    Return a new node only; neither catalogue nor source data is mutated.
    The same reconstruction is repeated by the independent Publisher.
    """
    if (not isinstance(raw, dict)
            or raw.get("url") != url
            or not _unique_address_event(nodes, url)
            or not official_source.official_origin(venue, url, exclusive=True)):
        return raw
    place = raw.get("location")
    if (not isinstance(place, dict)
            or place.get("name") not in (None, "")
            or not bridge._event_types(place.get("@type")) & {"Place", "MusicVenue"}):
        return raw
    from venue_address_osm_source import eligible_address
    import existing_venue_geo_evidence as geo
    if not eligible_address(venue) or geo.eligible(venue):
        return raw
    # Reject populated parallel fields if they contradict the known site.
    for field, expected in (("streetAddress", venue["address"]),
                            ("postalCode", venue["postalCode"]),
                            ("addressLocality", venue["city"])):
        if place.get(field) not in (None, "") and normal(place[field]) != normal(expected):
            return raw
    for country in (place.get("country"), place.get("addressCountry")):
        if country in (None, ""):
            continue
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        if normal(country) not in {"fr", "france", "republique francaise"}:
            return raw
    # Do not silently override an explicit description of another location.
    if place.get("description") not in (None, "") and not _exact_location_description(
            dict(place, address={}), venue):
        return raw
    completed = {**raw, "location": {**place, "name": venue["name"]}}
    addr = place.get("address")
    if isinstance(addr, str):
        if _exact_text_postal_address(completed, {"officialUrl": url}, venue,
                                      unique_event_on_page=True):
            return completed
        return raw
    if not isinstance(addr, dict):
        return raw
    for field, expected in (("streetAddress", venue["address"]),
                            ("postalCode", venue["postalCode"]),
                            ("addressLocality", venue["city"])):
        if not normal(addr.get(field)) or normal(addr[field]) != normal(expected):
            return raw
    country = addr.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name") or country.get("@id")
    if normal(country) not in {"fr", "france", "republique francaise"}:
        return raw
    return completed


def _explicit_single_artist_concert_card(raw, nodes, html, url, when):
    """Read an official canonical concert header with an explicit artist field.

    Require the current H1, Concert + genre badges, full date and the
    separately labelled artist. No artist identity from a title alone,
    no other acts, no genre borrowed from recommendations.
    """
    import official_html_evidence as visible
    from automation.concerts.open_world_visible_cards import _PresentedBlocks

    if (len(nodes) != 1 or not isinstance(raw, dict)
            or raw.get("url") != url or discover.iso_day(raw.get("startDate")) != when
            or not isinstance(raw.get("name"), str)
            or discover.reject_listing(raw["name"])
            or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES
            or any(x in str(raw.get("eventStatus") or "").casefold()
                   for x in ("cancel", "postpon", "resched", "annul", "report"))):
        return None
    title = normal(raw["name"])
    if (not title or bridge.is_unnamed_performer(raw["name"])
            or re.search(r"\s+[+/]\s+|[;]|\b(?:feat|featuring|festival|avec)\b",
                         raw["name"], re.I)):
        return None

    def day(value):
        exact = visible._date_in(value)
        if exact:
            return exact
        match = re.fullmatch(
            r"(?:(?:lun|mar|mer|jeu|ven|sam|dim) )?([0-3]?\d) "
            r"(janv|fevr|mars|avr|mai|juin|juil|aout|sept|oct|nov|dec) (20\d{2})",
            normal(value))
        if not match:
            return None
        months = ("janv", "fevr", "mars", "avr", "mai", "juin",
                  "juil", "aout", "sept", "oct", "nov", "dec")
        try:
            return dt.date(int(match[3]), months.index(match[2]) + 1,
                           int(match[1])).isoformat()
        except ValueError:
            return "_invalid_date"

    parser = _PresentedBlocks()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return None
    if parser.tainted:
        return None
    blocks = parser.blocks
    headings = [i for i, (k, v) in enumerate(blocks) if k == "h1"]
    if len(headings) != 1 or normal(blocks[headings[0]][1]) != title:
        return None
    i = headings[0]
    prior = []
    for kind, value in blocks[max(0, i-10):i]:
        if kind in {"p", "li", "span", "div", "strong", "text"}:
            if not prior or normal(prior[-1]) != normal(value):
                prior.append(value)
    if len(prior) < 2 or normal(prior[-2]) != "concert":
        return None
    label = prior[-1].strip()
    if normal(label) != "rock" and not visible._explicit_label(label):
        return None
    section = []
    for kind, value in blocks[i+1:]:
        if normal(value) in visible.END_SECTION | {
                "a voir aussi", "vous devriez aimer", "autres evenements",
                "nous vous recommandons egalement", "we also recommend"}:
            break
        if kind in {"p", "div", "span", "strong", "li", "text", "time"}:
            if not section or normal(section[-1]) != normal(value):
                section.append(value)
    if len(section) > 160 or any(re.search(
            r"\b(?:annulee?|reportee?|cancelled|postponed|rescheduled|"
            r"premieres? parties?|first support|special guests?|"
            r"support act|opening act|en ouverture)\b", normal(v))
            for v in section):
        return None
    fields = {"artiste", "artistes", "tete d affiche", "headliner"}
    roles = [j for j, v in enumerate(section[:80]) if normal(v) in fields]
    if (len(roles) != 1 or roles[0]+1 >= len(section)
            or normal(section[roles[0]+1]) != title):
        return None
    if {d for v in section[:roles[0]] for d in [day(v)] if d} != {when}:
        return None
    # Return the whole visible section for a caller checking possible
    # competing venue claims. A genre badge never grants location authority.
    return section[roles[0]+1].strip(), label, section


def _visible_support_address(html, venue):
    """Require the complete physical address together in one visible footer."""
    import official_html_evidence as visible
    from automation.concerts.open_world_visible_cards import _PresentedBlocks

    class Footer(_PresentedBlocks):
        def __init__(self):
            super().__init__()
            self.sections = []
            self.inside = False

        def handle_starttag(self, tag, attrs):
            if tag == "footer" and not self.ignored:
                self.inside = True
                self.sections.append([])
                tag = "section"
            super().handle_starttag(tag, attrs)

        def handle_endtag(self, tag):
            if tag == "footer" and self.inside:
                self.inside = False
                tag = "section"
            super().handle_endtag(tag)

        def handle_data(self, text):
            if self.inside and not self.ignored:
                self.sections[-1].append(text)
            super().handle_data(text)

    parsed = Footer()
    try:
        parsed.feed(html)
        parsed.close()
    except (ValueError, RecursionError, TypeError):
        return False
    expected = " ".join(venue[k] for k in ("address", "postalCode", "city"))
    return not parsed.inside and any(visible._contains(" ".join(parts), expected)
                                     for parts in parsed.sections)


def _dated_support_place(raw, nodes, html, url, when, venue):
    """Exclusive venue, empty Place, labelled bill and independent sentence.

    Do not infer the support from a biography or overwrite a conflicting
    structured roster. The visible event sentence must repeat BOTH names,
    the room, the full day and the opening role in that order.
    """
    import official_html_evidence as visible
    from automation.concerts.open_world_visible_cards import _PresentedBlocks
    if (raw.get("url") != url or raw.get("location") != {}
            or any(t in str(raw.get("eventStatus") or "").casefold()
                   for t in ("cancel", "postpon", "report", "resched", "annul"))):
        return None
    visible_bill = canonical_labelled_support_bill(
        {**raw, "performer": None}, nodes, html, url, when)
    roster = visible_bill.get("performer")
    if not roster or len(roster) != 2 or not visible_bill.get("genre"):
        return None
    lead, guest = [normal(p["name"]) for p in roster]
    original = raw.get("performer")
    if original not in (None, "", []):
        entries = original if isinstance(original, list) else [original]
        if (len(entries) not in (1, 2)
                or any(not isinstance(p, dict)
                       or p.get("@type") not in ("MusicGroup", "Person")
                       or normal(p.get("name")) != normal(roster[i]["name"])
                       for i, p in enumerate(entries))):
            return None
        roster = entries + roster[len(entries):]
    parsed = _PresentedBlocks(allow_decorative_svg=True)
    try:
        parsed.feed(html)
        parsed.close()
    except (ValueError, RecursionError, TypeError):
        return None
    if parsed.tainted:
        return None
    room = normal(venue["name"])
    if room.startswith("le "):
        room = room[3:]
    statements = []
    support_fields = 0
    for tag, text in parsed.blocks:
        if normal(text) in visible.END_SECTION:
            break
        value = normal(text)
        if re.search(r"\b(?:hors les murs|autre salle|changement de lieu|deplacee?|"
                     r"autre lieu|annulation|report|remplacee?)\b", value):
            return None
        if value in {"lieu", "salle", "adresse", "location", "venue", "lieu du concert"}:
            return None
        if value == "premiere partie":
            support_fields += 1
        if tag == "p" and re.search(r"\bconcert (?:a|au|aux|at) ", value):
            statements.append(text)
    if support_fields != 1 or len(statements) != 1 or len(statements[0]) > 500:
        return None
    sentence = normal(statements[0])
    pattern = (r"(?:.{1,80} )?\b" + re.escape(lead)
               + r" (?:.{1,100} )?concert (?:a|au) " + re.escape(room)
               + r" le \d{1,2} [a-z]+ 20\d\d avec " + re.escape(guest)
               + r" en premiere partie")
    if (not re.fullmatch(pattern, sentence) or visible._date_in(sentence) != when
            or re.search(r"\b(?:ne|ni|pas|sans|not|never|anciennement)\b", sentence)):
        return None
    return {**visible_bill, "performer": roster}


def complete_visible_official_place(raw, nodes, url, venue, html, when, *,
                                    fetch=None, cache=None):
    """Complete an incomplete Place from the event's OWN visible venue credit.

    First use the existing exact structured-address contract. If it cannot
    identify the room, an exclusive registered venue origin, one canonical
    dated Event, a matching H1, an explicit dated concert-at-room sentence
    and the exact published footer address can jointly fill missing fields.
    A unique visible same-origin practical link can replace a missing postal
    footer only after the same exact dated event credit. Neither page alone
    grants source authority.
    """
    exact = complete_missing_official_place_name(raw, nodes, url, venue)
    if exact is not raw:
        return exact
    if (len(nodes) != 1 or not isinstance(raw, dict)
            or raw.get("url") not in (None, url)
            or discover.iso_day(raw.get("startDate")) != when
            or not official_source.official_origin(venue, url, exclusive=True)
            or not isinstance(html, str) or not 0 < len(html) <= probe.MAX_BYTES
            or discover.reject_listing(raw.get("name"))):
        return raw
    place = raw.get("location")
    # An explicitly empty object is a real JSON-LD format used by some
    # official sites. Only a canonical individual event may use this
    # branch; the full visible room/date/footer proof below still applies.
    empty_place = isinstance(place, dict) and not place
    if empty_place and raw.get("url") != url:
        return raw
    if (not isinstance(place, dict)
            or place.get("name") not in (None, "")
            or (not empty_place and not bridge._event_types(place.get("@type")) & {"Place", "MusicVenue"})
            or any(v not in (None, "", [], {}) for k, v in place.items()
                   if k not in {"@type", "name", "address", "country",
                                "addressCountry", "streetAddress", "postalCode",
                                "addressLocality"})):
        return raw
    from venue_address_osm_source import eligible_address
    import existing_venue_geo_evidence as geo
    import official_html_evidence as visible
    from automation.concerts.open_world_visible_cards import _PresentedBlocks, _footer_location
    if not eligible_address(venue) or geo.eligible(venue):
        return raw
    address = place.get("address")
    if address in (None, ""):
        address = {}
    if not isinstance(address, dict):
        return raw
    if (address.get("@type") not in (None, "", "PostalAddress",
                                      "https://schema.org/PostalAddress",
                                      "http://schema.org/PostalAddress")
            or any(v not in (None, "", [], {}) for k, v in address.items()
                   if k not in {"@type", "streetAddress", "postalCode",
                                "addressLocality", "addressCountry"})):
        return raw
    for field, expected in (("streetAddress", venue["address"]),
                            ("postalCode", venue["postalCode"]),
                            ("addressLocality", venue["city"])):
        for obj in (place, address):
            if obj.get(field) not in (None, "") and normal(obj[field]) != normal(expected):
                return raw
    for country in (place.get("country"), place.get("addressCountry"),
                    address.get("addressCountry")):
        if country in (None, ""):
            continue
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        if normal(country) not in {"fr", "france", "republique francaise"}:
            return raw
    title, room = normal(raw.get("name")), normal(venue.get("name"))
    if not title or not room:
        return raw
    # An empty location on the exclusive registered physical venue's
    # canonical event can also be resolved by its own explicitly labelled
    # concert card. No footer dependency for this route: the registered
    # venue identity already supplies the independently known postal address.
    if empty_place:
        support = _dated_support_place(raw, nodes, html, url, when, venue)
        if support is not None and _visible_support_address(html, venue):
            return {**support, "location": {
                "@type": "Place", "name": venue["name"], "address": {
                    "@type": "PostalAddress", "streetAddress": venue["address"],
                    "postalCode": venue["postalCode"], "addressLocality": venue["city"],
                    "addressCountry": "FR"}}}
        card = _explicit_single_artist_concert_card(raw, nodes, html, url, when)
        if card is not None:
            artist, label, fields = card
            performer = raw.get("performer")
            entries = performer if isinstance(performer, list) else [performer]
            # Do not let a conflicting or additional structured performer
            # turn this single-act card into an inferred complete bill.
            consistent = performer in (None, "", [], {}) or (
                len(entries) == 1 and
                isinstance(entries[0], (dict, str)) and
                normal(entries[0].get("name") if isinstance(entries[0], dict)
                       else entries[0]) == normal(artist))
            def other_location():
                for j, field in enumerate(fields):
                    value = normal(field)
                    if re.search(r"\b(?:hors les murs|autre salle|autre lieu|"
                                 r"off site|offsite|change of venue|changement de lieu|"
                                 r"changement de salle|deplacee?)\b", value):
                        return True
                    if value in {"lieu", "salle", "adresse", "venue", "location",
                                 "lieu du concert", "salle du concert"}:
                        if j+1 >= len(fields) or normal(fields[j+1]) not in {
                                room, normal(venue["address"]),
                                normal(venue["address"] + " " + venue["postalCode"] + " " + venue["city"])}:
                            return True
                    # A different explicit concert-at-venue statement must
                    # remain held; tour/biography text is not location proof.
                    if re.search(r"\b(?:concert|show)\s+(?:a|au|aux|at)\s+", value) and not re.search(
                            r"\b(?:concert|show)\s+(?:a|au|aux|at)\s+(?:la |le |les )?"
                            + re.escape(room) + r"\b", value):
                        return True
                return False
            if consistent and not other_location():
                completed = {**raw, "location": {
                    "@type": "Place", "name": venue["name"], "address": {
                        "@type": "PostalAddress", "streetAddress": venue["address"],
                        "postalCode": venue["postalCode"], "addressLocality": venue["city"],
                        "addressCountry": "FR",
                    }}}
                if raw.get("genre") in (None, "", []):
                    completed["genre"] = [label]
                # This narrow empty-Place path already checked the explicit
                # musical role, the exact artist and the canonical event.
                # Do not broaden the separate headliner + support reader.
                # Preserve a typed roster; only repair missing/untyped names
                # and never promote an arbitrary linked profile.
                if performer in (None, "", [], {}):
                    completed["performer"] = [{"@type": "MusicGroup", "name": artist}]
                elif not bridge.official_named_bill(performer):
                    entry = entries[0]
                    if isinstance(entry, str):
                        entry = {"name": entry}
                    if (entry.get("@type") in (None, "", [])
                            or bridge._event_types(entry.get("@type")) == {"Organization"}):
                        person = {"@type": "MusicGroup", "name": artist}
                        if entry.get("genre") not in (None, "", []):
                            person["genre"] = entry["genre"]
                        completed["performer"] = [person]
                return completed
    parser = _PresentedBlocks(allow_decorative_svg=True)
    try:
        parser.feed(html)
        parser.close()
        if parser.tainted:
            return raw
    except (ValueError, TypeError, RecursionError):
        return raw
    headings = [(i, t) for i, (k, t) in enumerate(parser.blocks) if k == "h1"]
    if len(headings) != 1 or normal(headings[0][1]) != title:
        return raw
    section = []
    for kind, value in parser.blocks[headings[0][0]+1:]:
        if normal(value) in visible.END_SECTION | {
                "a voir aussi", "vous devriez aimer", "autres evenements",
                "nous vous recommandons egalement", "we also recommend"}:
            break
        section.append((kind, value))
    if len(section) > 160 or any(
            re.search(r"\b(?:annulee?|reportee?|cancelled|postponed|rescheduled)\b", normal(v))
            for _, v in section):
        return raw
    # An empty Place with an opening act must have passed the complete
    # labelled-bill replay above. Never let a weaker venue sentence fill
    # the Place and a separate parser select a contradictory roster.
    if empty_place and any(re.search(
            r"\b(?:premieres? parties?|1re partie|1ere partie|support act|"
            r"opening act|first support|special guests?)\b", normal(value))
            for _, value in section):
        return raw
    # The explicit event sentence must carry the artist/title, the exact
    # room and the full event day together. Other dates in a biography
    # are not concert dates, and a competing venue/date statement holds.
    credits = []
    pattern = (r"\b(?:concert|show)\s+(?:a|au|aux|at)\s+(?:la |le |les )?"
               + re.escape(room) + r"\s+(?:le|on)\s+")
    # Also handle a venue whose catalogue name already includes its article.
    for kind, value in section:
        if kind != "p" or len(value) > 2000:
            continue
        plain = normal(value)
        if re.search(r"\b(?:concert|show)\s+(?:a|au|aux|at)\s+", plain):
            credits.append((value, plain))
    if len(credits) != 1:
        return raw
    value, plain = credits[0]
    if (not visible._contains(plain, title) or not re.search(pattern, plain)
            or visible._date_in(value) != when
            or re.search(r"\b(?:pas|sans|ne|ni|not|never|anciennement)\b", plain)):
        return raw
    if not _footer_location(html, venue["city"], venue["address"], venue["postalCode"]):
        # The event itself already identified the exact room and day.
        # A separate practical page may supply the missing postal credit,
        # not a new artist, date, location name or source authority.
        # Do not replace a conflicting visible postal footer.
        if fetch is None or raw.get("url") != url:
            return raw
        try:
            footer = geo.NamedFooterBlocks()
            footer.feed(html)
            footer.close()
            if any(geo.POSTAL_LOOKING.search(value) for _, value in footer.blocks):
                return raw
            site = geo._standalone_practical_address(
                html, url, venue, fetch, {} if cache is None else cache)
            if (normal(site.get("address")) != normal(venue["address"])
                    or normal(site.get("postalCode")) != normal(venue["postalCode"])
                    or normal(site.get("city")) != normal(venue["city"])):
                return raw
        except (ValueError, TypeError, KeyError, OSError, TimeoutError, RecursionError):
            return raw
    return {**raw, "location": {**({"@type": "Place"} if empty_place else place),
        "name": venue["name"], "address": {
        **address, "@type": "PostalAddress", "streetAddress": venue["address"],
        "postalCode": venue["postalCode"], "addressLocality": venue["city"],
        "addressCountry": "FR",
    }}}


def _event_identity(raw, event, venue, artists, *, accept_generic=False,
                    html=None, allow_visible_address=False,
                    allow_incomplete_official_venue=False,
                    address_diagnostics=None):
    """Verify first-party date, status, complete bill and physical location."""
    types = bridge._event_types(raw.get("@type")) if isinstance(raw, dict) else set()
    require("MusicEvent" in types or (accept_generic and "Event" in types),
            "first-party music event schema required")
    require(not discover.reject_listing(raw.get("name")),
            "festival, cancelled or non-concert title is not a concert")
    canonical = raw.get("url")
    require(canonical is None or canonical == event["officialUrl"],
            "individual event canonical URL differs")
    require(discover.iso_day(raw.get("startDate")) == event["date"],
            "official event date differs")
    status = str(raw.get("eventStatus") or "").casefold()
    require(not any(s in status for s in (
        "cancel", "postpon", "resched", "report", "annul")),
        "official concert not confirmed")
    lineup = bridge.official_named_bill(raw.get("performer"))
    require(lineup is not None and bool(lineup[0]), "named official artists missing")
    names, _unnamed = lineup
    require(normal(" + ".join(names)) == normal(event.get("title")),
            "signed title differs from individual MusicEvent bill")
    require([normal(x) for x in names] ==
            [normal(artists[aid]["name"]) for aid in event.get("artistIds", [])],
            "artist IDs or names differ from individual official MusicEvent")
    location = raw.get("location")
    require(isinstance(location, dict) and (
            normal(location.get("name")) == normal(venue["name"])
            or (allow_incomplete_official_venue and
                official_place_city_suffix(raw, venue, event["officialUrl"]))),
            "first-party event names another venue")
    addr = location.get("address")
    if (allow_incomplete_official_venue
            and _official_incomplete_venue_address(raw, event, venue)):
        pass  # No venue mutation; the separate geographic preflight owns it.
    elif isinstance(addr, str) and addr and accept_generic:
        if not _exact_text_postal_address(
                raw, event, venue, diagnostics=address_diagnostics,
                unique_event_on_page=allow_visible_address) and not (
                    allow_visible_address and _partial_text_address_from_visible_event(
                        raw, event, venue, html, diagnostics=address_diagnostics)):
            if address_diagnostics is not None:
                address_diagnostics.add("structured_text_address_unconfirmed")
            require(False, "physical venue address absent")
    elif addr in (None, "") and allow_visible_address and accept_generic:
        require(_missing_address_from_own_visible_event(
                    raw, event, venue, html, diagnostics=address_diagnostics),
                "physical venue address absent")
    else:
        if not isinstance(addr, dict) and accept_generic and address_diagnostics is not None:
            address_diagnostics.add("ambiguous_event_nodes" if addr in (None, "")
                                    else "structured_address_type_unsupported")
        require(isinstance(addr, dict), "physical venue address absent")
        country = addr.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        if not (accept_generic and _exact_location_description(location, venue)):
            require(normal(country) in {"fr", "france", "republique francaise"},
                    "event takes place outside France")
            require(normal(addr.get("addressLocality")) == normal(venue["city"]) and
                    str(addr.get("postalCode")).strip() == venue.get("postalCode"),
                    "first-party postal address differs from published venue")
            # Missing street number is acceptable. It must still identify the site.
            require(normal(addr.get("streetAddress")) == normal(venue.get("address")),
                    "official street conflicts with published venue")
    return names


def _event(raw, event, venue, artists, *, accept_generic=False,
           fetch=None, cache=None, html=None, allow_visible_address=False,
           allow_incomplete_official_venue=False, profile_scan_day=None,
           address_diagnostics=None, encyclopedia_snapshot=None, archive_day=None,
           editorial_day=None):
    """Verify one complete first-party concert event; never join event evidence."""
    names = _event_identity(raw, event, venue, artists, accept_generic=accept_generic,
                            html=html, allow_visible_address=allow_visible_address,
                            allow_incomplete_official_venue=allow_incomplete_official_venue,
                            address_diagnostics=address_diagnostics)
    genres, scope = event_genres(raw, event["officialUrl"],
                                 fetch=fetch if accept_generic else None,
                                 cache=cache, html=html, profile_scan_day=profile_scan_day)
    if encyclopedia_snapshot is not None:
        # Only the explicit, opt-in official-source proof can use this path.
        # Do not replace a venue's own genre assertions, including conflicting
        # out-of-scope labels, with a directory admission.
        require(not genres and raw.get("genre") in (None, "", []),
                "encyclopedia proof cannot replace an explicit official genre")
        people = raw.get("performer")
        people = people if isinstance(people, list) else [people]
        require(all(isinstance(p, dict) and p.get("genre") in (None, "", [])
                    for p in people),
                "encyclopedia proof cannot replace performer genre")
        if archive_day is not None:
            require(event.get("genres") == [] and editorial_day is None
                    and encyclopedia_snapshot.archive_artist_for_bill(
                raw, official_url=event["officialUrl"], today=archive_day),
                "archive identity not independently corroborated")
            genres = []
        elif editorial_day is not None:
            require(event.get("genres") == [] and encyclopedia_snapshot.editorial_artist_for_bill(
                raw, official_url=event["officialUrl"], today=editorial_day),
                "manual editorial identity not independently corroborated")
            genres = []
        else:
            genres = encyclopedia_snapshot.cc0_genres_for_bill(
                raw, official_url=event["officialUrl"])
            require(bool(genres) and event.get("genres") == genres,
                    "encyclopedia genre not independently corroborated")
    else:
        require(bool(triage.genre_evidence({
            "classification": genres,
            "genreEvidenceScope": scope,
            "officialDetailFound": True,
        })), "no explicit metal/rock/punk event-or-artist genre")
    # Different support artists may have different styles. Do not infer that
    # all performers belong to a single genre or require individual tags.
    require(all(normal(g) in {normal(x) for x in genres}
                for g in event.get("genres", [])),
            "signed genre differs from first-party MusicEvent")
    return names, genres


def validate(approval, venues, artists, today, *, fetch=None, music_snapshot=None):
    """Publisher-bound source admission: fully re-fetch and compare the signed bill."""
    if fetch is None:
        fetch = safe_fetch
    require(isinstance(approval, dict)
            and approval.get("reviewDecision") == "approved"
            and approval.get("reviewedBy") == "independent-official-verifier",
            "independent event review missing")
    event = approval.get("event")
    require(isinstance(event, dict)
            and event.get("sourceType") == "salle"
            and event.get("status") == "confirmed"
            and event.get("time") is None,
            "only confirmed venue concerts without invented start time")
    require(event.get("date") >= today.isoformat(), "event expired")
    try:
        checked = dt.date.fromisoformat(approval.get("reviewedAt"))
        require(dt.timedelta(days=0) <= today - checked <= dt.timedelta(days=7),
                "first-party verification stale or future")
    except (ValueError, TypeError):
        raise ValueError("Unlisted official source: invalid review date")
    require(isinstance(event.get("artistIds"), list)
            and event["artistIds"]
            and len(set(event["artistIds"])) == len(event["artistIds"]),
            "named artist bill malformed")
    new = approval.get("newArtists") or []
    require(isinstance(new, list) and
            all(isinstance(row, dict) and row.get("id") not in artists
                and isinstance(row.get("name"), str) for row in new),
            "unverified new artist")
    resolved = dict(artists)
    resolved.update({a["id"]: a for a in new})
    require(len(resolved) == len(artists) + len(new)
            and all(aid in resolved for aid in event["artistIds"]),
            "unknown or duplicated new artist identity")
    venue = venues.get(event.get("venueId"))
    require(isinstance(venue, dict)
            and venue.get("id") == event["venueId"],
            "event physical venue is not published")
    proofset = approval.get("officialEvidence")
    require(isinstance(proofset, list) and len(proofset) == 1
            and isinstance(proofset[0], dict),
            "exact source-identity proof required")
    proof = proofset[0]
    is_single_osm = proof.get("proofType") == OSM_SINGLE_PROFILE
    is_address = proof.get("proofType") == OSM_ADDRESS_PROFILE
    is_official = proof.get("proofType") == OFFICIAL_SOURCE_PROFILE
    is_openagenda = proof.get("proofType") == OPENAGENDA_PROFILE
    encyclopedia = "encyclopediaGenreSource" in proof
    if encyclopedia:
        from scripts.music_publisher_authenticated_snapshot import Snapshot
        require(is_official and isinstance(music_snapshot, Snapshot)
                and proof["encyclopediaGenreSource"] in (ENCYCLOPEDIA_GENRE_SOURCE, *MEMBERSHIP_SOURCES)
                and proof.get("officialGenreLabels") == [],
                "authenticated encyclopedia proof required")
    has_openagenda_export = (is_openagenda and
                             "officialOpenAgendaUid" in proof)
    required_fields = (OPENAGENDA_EXPORT_PROOF_FIELDS
                       if has_openagenda_export else
                       OPENAGENDA_PROOF_FIELDS if is_openagenda else
                       OFFICIAL_SOURCE_PROOF_FIELDS if is_official else
                       OSM_ADDRESS_PROOF_FIELDS if is_address else
                       OSM_SINGLE_PROOF_FIELDS if is_single_osm else
                       PROOF_FIELDS)
    if encyclopedia:
        required_fields = required_fields | {"encyclopediaGenreSource"}
    require(set(proof) == required_fields,
            "wrong first-party source evidence fields")
    require(proof["url"] == event.get("officialUrl")
            and proof["proofType"] in {
                PROFILE, OSM_SINGLE_PROFILE, OSM_ADDRESS_PROFILE,
                OFFICIAL_SOURCE_PROFILE, OPENAGENDA_PROFILE}
            and proof["checkedAt"] == approval.get("reviewedAt")
            and proof["checkedFields"] == (
                ARCHIVE_CHECKED if proof.get("encyclopediaGenreSource") in MEMBERSHIP_SOURCES else
                OPENAGENDA_CHECKED if is_openagenda else
                ADDRESS_CHECKED if is_address else CHECKED)
            and (proof["officialOpenAgendaEventUrl"] == event.get("officialUrl")
                 and openagenda.is_openagenda_event_url(
                     proof["officialOpenAgendaEventUrl"])
                 if is_openagenda else
                 proof["officialVenueSourceUrl"] ==
                 official_source.official_origin(venue, event["officialUrl"])
                 and bool(proof["officialVenueSourceUrl"])
                 if is_official else
                 proof["publishedVenueGeoSource"] == venue.get("geoSource")
                 if is_address else
                 proof["namedOsmUrl"] == venue.get("geoSource")),
            "first-party source evidence differs")
    origin = url_host(event["officialUrl"])
    witness = proof.get("corroboratingEventUrl")
    if not (is_single_osm or is_address or is_official or is_openagenda):
        witness_host = url_host(witness)
        require(cross.domain(witness_host) != cross.domain(origin),
                "cross-domain witness is controlled by the same source apex")
    cache = {}
    # Verify named public OSM feature AND its website attribution on each
    # prospective publication. This also detects later ownership changes.
    if is_openagenda:
        # OpenAgenda itself is the one public source of this exact event.
        # Never require an unrelated site to repeat the announcement.
        pass
    elif is_official:
        # Source identity is bound to a published venue's own official agenda;
        # OSM is not an event witness and must not be re-fetched for each show.
        pass
    elif is_address:
        feature, homepage = address_identity(
            venue, event["officialUrl"], fetch, cache)
        require(feature == proof["namedOsmUrl"]
                and homepage == proof["sourceWebsite"],
                "fresh named-site OSM identity or official website changed")
    else:
        osm_identity(venue, event["officialUrl"], fetch, cache)
    if has_openagenda_export:
        body = fetch(openagenda.official_export_url(
            proof["officialOpenAgendaUid"],
            proof["officialOpenAgendaEventUid"]), cache)
        names, genres = openagenda.verified_export(
            body, event["officialUrl"], event["date"], venue,
            agenda_uid=proof["officialOpenAgendaUid"],
            event_uid=proof["officialOpenAgendaEventUid"],
            address_fetch=lambda u: fetch(u,cache))
    else:
        html = fetch(event["officialUrl"], cache)
        require(isinstance(html, str) and
                100 <= len(html) <= probe.MAX_BYTES,
                "individual first-party HTML missing")
    if is_openagenda:
        if not has_openagenda_export:
            names, genres = openagenda.verified_bill(
                html, event["officialUrl"], event["date"], venue)
        require([normal(x) for x in names] ==
                [normal(resolved[aid]["name"])
                 for aid in event.get("artistIds", [])]
                and normal(" + ".join(names)) == normal(event.get("title"))
                and genres == proof["officialGenreLabels"]
                and names == proof["officialArtistNames"]
                and all(normal(label) in {normal(g) for g in genres}
                        for label in event.get("genres", [])),
                "fresh OpenAgenda concert differs from signed official page")
        return True
    events = individual_event_nodes(
        html, accept_generic=(is_single_osm or is_address or is_official))
    if encyclopedia:
        # Use the original unique structured node only: no synthetic roster,
        # visible-address fallback, or incomplete address in this pilot.
        require(len(events) == 1, "unique original structured event required")
        names, genres = _event(events[0], event, venue, resolved,
                               fetch=fetch, cache=cache, html=html,
                               encyclopedia_snapshot=music_snapshot,
                               archive_day=today if proof["encyclopediaGenreSource"] == ARCHIVE_SOURCE else None,
                               editorial_day=today if proof["encyclopediaGenreSource"] == EDITORIAL_SOURCE else None)
        require(names == proof["officialArtistNames"] and genres == event["genres"],
                "independent encyclopedia event differs from signed proof")
        return True
    # Reconstruct the same first-party visible evidence during the LIVE
    # Publisher recheck, AFTER OSM attribution was verified afresh.
    sparse_detail = None
    if is_single_osm or is_address or is_official:
        sparse_detail = sparse_visible_event_detail(
            html, events, event["officialUrl"], event["date"], venue)
    if (is_single_osm or is_address or is_official) and sparse_detail is None:
        import event_site_pair_recheck as paired
        attested = []
        for raw in events:
            raw = complete_visible_official_place(
                raw, events, event["officialUrl"], venue, html, event["date"],
                fetch=fetch, cache=cache)
            raw = complete_untyped_structured_bill(
                raw, events, html, event["officialUrl"], event["date"],
                city=venue.get("city"))
            raw = canonical_labelled_support_bill(
                raw, events, html, event["officialUrl"], event["date"])
            raw = canonical_dated_artist_badge(raw, events, html, event["officialUrl"], event["date"])
            if raw.get("performer") in (None, "", []):
                names = paired._visible_artist_genres_from_this_event(
                    html, raw.get("name"))
                if names is None:
                    names = visible_named_bill(html, raw.get("name"), city=venue.get("city"))
                if names is None:
                    names = canonical_named_artist_introduction(
                        raw, events, html, event["officialUrl"], event["date"])
                if names is not None:
                    raw = {**raw, "performer": names}
            attested.append(raw)
        events = attested
    valid = []
    rejected = set()
    address_diagnostics = set()
    if (not events or sparse_detail is not None) and (is_single_osm or is_address or is_official):
        from automation.concerts import open_world_visible_cards
        detail = sparse_detail
        if not events:
            diagnostics = {}
            detail = open_world_visible_cards.verified_detail(
                html, venue['name'], venue['city'], event['date'],
                address=venue.get('address'), postal=venue.get('postalCode'),
                diagnostics=diagnostics)
            if detail is None and is_official and diagnostics.get("visibleDetail") in {
                    "single_h1_missing", "city_or_exact_footer_address_missing"}:
                from automation.concerts import rex_paired_official_recheck as rex
                detail = rex.replay(html, event["officialUrl"], event["date"], venue, fetch, cache)
        if detail is not None:
            names, genres = detail
            require(normal(' + '.join(names)) == normal(event.get('title'))
                    and [normal(n) for n in names] ==
                    [normal(resolved[aid]['name']) for aid in event['artistIds']]
                    and all(normal(g) in {normal(x) for x in genres}
                            for g in event.get('genres', [])),
                    'fresh visible concert differs from signed event')
            valid.append(detail)
    for raw in ([] if sparse_detail is not None else events):
        try:
            valid.append(_event(raw, event, venue, resolved,
                                accept_generic=(is_single_osm or is_address or is_official),
                                fetch=fetch, cache=cache, html=html,
                                allow_visible_address=_unique_address_event(events, event["officialUrl"]),
                                allow_incomplete_official_venue=is_official,
                                profile_scan_day=checked,
                                address_diagnostics=address_diagnostics))
        except (ValueError, KeyError, TypeError) as exc:
            rejected.add(_replay_reason(exc))
            continue
    if len(valid) != 1:
        reason = ("multiple_matching_events" if len(valid) > 1 else
                  next((code for _, code in reversed(_REPLAY_REASONS)
                        if code in rejected),
                       "invalid_event_node" if rejected else "no_matching_visible_or_structured_event"))
        if reason == "venue_address_missing" and address_diagnostics:
            raise AddressReplayHeld(
                "Unlisted official source: no unique exact first-party MusicEvent: " + reason,
                address_diagnostics)
        require(False, "no unique exact first-party MusicEvent: " + reason)
    names, genres = valid[0]
    require(names == proof["officialArtistNames"]
            and genres == proof["officialGenreLabels"],
            "independent live event differs from signed first-party proof")
    if not (is_single_osm or is_address or is_official):
        # The legacy two-domain proof still requires its fresh witness.
        corroboration = fetch(witness, cache)
        matched = cross_live.event_page_witness(
            corroboration, url=witness, date=event["date"],
            lead_artist=names[0], city=venue["city"], venue=venue["name"])
        require(normal(names[0]) in {normal(x) for x in matched["names"]},
                "independent event witness does not include named lead artist")
    # For OSM_SINGLE_PROFILE, trust comes from the freshly re-fetched,
    # independently named OSM feature AND this exact attributed venue-origin
    # MusicEvent. Neither a registry claim nor an OSM hostname by itself is
    # an event-level or artist-genre proof.
    return True
