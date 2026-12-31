#!/usr/bin/env python3
"""Veille nationale des concerts. Ne publie jamais; écrit seulement des rapports locaux."""
from __future__ import annotations

import argparse
import datetime as dt
import html.parser
import hashlib
import json
import os
import re
import sys
import time
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import feeds
import official_rss_jsonld_bridge
import triage
import venue_adapters
import club_pages
import glazart_adapter
import trabendo_adapter
import maroquinerie_adapter
import boule_noire_adapter
import regional_clubs
import molotov_adapter
import ferrailleur_adapter
import malterie_adapter
import joker_adapter
import partner_calendars
import ticketmaster_venue_probes
import echo_system_adapter
import rocher_palmer_adapter
import cave_poetes_adapter
import carene_adapter
import hydrophone_adapter
import atabal_adapter
import brin_de_zinc_adapter
import bikini_adapter
import rockstore_adapter
import blacklab_adapter
import laiterie_adapter
import astrolabe_adapter
import le106_adapter
import antipode_adapter
import bonjour_minuit_adapter
import chatodo_adapter
import letempsmachine_adapter
import undercovered_official_adapter
import bateau_ivre_adapter
import echonova_adapter
import tetris_adapter
import cargo_adapter
import bbc_adapter
import mapado_adapter
import helloasso_organizer_adapter
import organizer_visible_itinerary
import adaptive_candidate_origins
import urllib.robotparser
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "common"))
from ondes_robots_policy import excluded_source, origin, parse_policy
from source_transport_observation import new_cost, observe, measure_download

CATALOG = "https://sarogal.github.io/Ondes-Catalogues/grossesondes/concerts.json"
FESTIVALS = "https://sarogal.github.io/Ondes-Catalogues/grossesondes/festivals.json"
# GitHub raw is the authoritative repository copy when Pages is temporarily unavailable.
CATALOG_RAW = "https://raw.githubusercontent.com/Sarogal/Ondes-Catalogues/main/docs/grossesondes/concerts.json"
FESTIVALS_RAW = "https://raw.githubusercontent.com/Sarogal/Ondes-Catalogues/main/docs/grossesondes/festivals.json"
TICKETMASTER = "https://app.ticketmaster.com/discovery/v2/events.json"
AGENT = "GrossesOndesConcertWatch/0.1 (discovery only)"
CATEGORIES = ("Metal", "Hard Rock", "Punk", "Hardcore")
GENRE = re.compile(
    r"\b(metal|hardcore|punk|grindcore|grind|deathcore|death metal|black metal|"
    r"doom|stoner|sludge|thrash|heavy metal|post.metal|hard rock|metalcore|"
    r"mathcore|powerviolence|screamo|skramz|blackgaze|d[- ]?beat)\b", re.I)
EVENT_URL = re.compile(r"(concert|event|evenement|spectacle|agenda|programmation|show|billet)", re.I)


def norm(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = value.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", value)


def today_fr():
    return dt.datetime.now(ZoneInfo("Europe/Paris")).date()


class EditorialRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Preserve urllib redirects except to the explicitly excluded source."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if excluded_source(newurl):
            raise ValueError("Source excluded by Ondes editorial collection policy")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class CadenceWaitIncomplete(TimeoutError):
    """No request was started because the local spacing could not be met."""


class ShortCadencePilot:
    """One explicitly selected origin, serial transport, 1..3s per request.

    This is a spacing pilot, not a replacement for the legacy permission
    decisions. Longer or unobservable policies are not activated here.
    """
    def __init__(self, root, *, clock=time.monotonic, sleeper=time.sleep):
        parsed = urllib.parse.urlsplit(root)
        self.origin = origin(root)
        if (self.origin is None or self.origin[0] != "https"
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment
                or excluded_source(root)):
            raise ValueError("Invalid short cadence pilot origin")
        self.clock, self.sleeper = clock, sleeper
        self.interval = 0
        self.last_completed = None
        self.waited_seconds = 0.0
        self.waited_requests = 0

    def matches(self, url):
        return origin(url) == self.origin

    def policy_read(self, root):
        if self.matches(root):
            self.interval = 0
            self.last_completed = self.clock()

    def observe(self, url, decision, legacy):
        if self.matches(url) and legacy:
            interval = decision.get("minimum_interval_seconds", 0)
            if decision.get("allowed") is True and type(interval) is int and 1 <= interval <= 3:
                self.interval = interval

    def before(self, url):
        if not self.matches(url) or not self.interval or self.last_completed is None:
            return
        remaining = self.last_completed + self.interval - self.clock()
        if remaining > 0:
            start = self.clock()
            self.sleeper(remaining)
            self.waited_seconds += max(0, self.clock() - start)
            self.waited_requests += 1
            if self.clock() < self.last_completed + self.interval:
                raise CadenceWaitIncomplete("short cadence wait incomplete")

    def completed(self, url):
        if self.matches(url):
            self.last_completed = self.clock()

    def summary(self):
        return {"mode": "short_cadence_pilot", "intervalSeconds": self.interval,
                "waitedRequests": self.waited_requests,
                "waitedSeconds": round(self.waited_seconds, 3)}


class ShortCadenceGroup:
    """At most two independently paced origins in the existing serial reader."""
    def __init__(self, roots, *, clock=time.monotonic, sleeper=time.sleep):
        if not isinstance(roots, (list, tuple)) or not 1 <= len(roots) <= 2:
            raise ValueError("Invalid short cadence group size")
        self.pilots = [(root, ShortCadencePilot(root, clock=clock, sleeper=sleeper))
                       for root in roots]
        if len({pilot.origin for _, pilot in self.pilots}) != len(self.pilots):
            raise ValueError("Duplicate short cadence origin")

    def policy_read(self, root):
        for _, pilot in self.pilots:
            pilot.policy_read(root)

    def observe(self, url, decision, legacy):
        for _, pilot in self.pilots:
            pilot.observe(url, decision, legacy)

    def before(self, url):
        for _, pilot in self.pilots:
            pilot.before(url)

    def completed(self, url):
        for _, pilot in self.pilots:
            pilot.completed(url)

    def summary(self):
        rows = []
        for root, pilot in self.pilots:
            row = pilot.summary()
            row.pop("mode")
            row["originDigest"] = hashlib.sha256(root.encode("utf-8")).hexdigest()
            rows.append(row)
        if len(rows) == 1:
            return {"mode": "short_cadence_pilot", **rows[0]}
        return {"mode": "short_cadence_group", "origins": rows}


class _CadenceRequestHandler(urllib.request.BaseHandler):
    """Run before each urllib request, including a followed redirect.

    urllib closes/drains the previous redirect response before reopening.
    The final response is accounted for by download() after its context exits.
    """
    handler_order = 400

    def __init__(self, pilot):
        self.pilot = pilot
        self.previous_url = None

    def http_request(self, request):
        if self.previous_url is not None:
            self.pilot.completed(self.previous_url)
            self.previous_url = None
        self.pilot.before(request.full_url)
        self.previous_url = request.full_url
        return request

    https_request = http_request

    def finish(self):
        if self.previous_url is not None:
            self.pilot.completed(self.previous_url)
            self.previous_url = None


def download(url, timeout=12, cap=3_000_000, *, cadence=None):
    if excluded_source(url):
        raise ValueError("Source excluded by Ondes editorial collection policy")
    with measure_download() as counter:
        req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json,text/html,application/ld+json,*/*"})
        pacing = _CadenceRequestHandler(cadence) if cadence is not None else None
        handlers = [EditorialRedirectHandler()]
        if pacing is not None:
            handlers.append(pacing)
        if counter is not None:
            handlers.append(counter)
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(req, timeout=timeout) as response:
                body = response.read(cap + 1)
                if len(body) > cap:
                    raise ValueError("Document trop volumineux")
                return body.decode(response.headers.get_content_charset() or "utf-8", errors="replace"), response.geturl()
        except urllib.error.HTTPError as error:
            # The pilot uses response completion, including non-200 responses.
            # This reader's consumers need only HTTPError metadata.
            if pacing is not None:
                error.close()
            raise
        finally:
            if pacing is not None:
                pacing.finish()


def json_url(url):
    """Cloud Pages first; repository-main raw as failover, never stale Infomaniak.

    A bad or unreachable source never counts as evidence; both failures abort
    discovery rather than comparing against an outdated local snapshot.
    """
    fallbacks = {CATALOG: CATALOG_RAW, FESTIVALS: FESTIVALS_RAW}
    last_error = None
    for source in (url, fallbacks.get(url)):
        if not source:
            continue
        try:
            content, _ = download(source, timeout=20, cap=8_000_000)
            data = json.loads(content)
            if not isinstance(data, (dict, list)):
                raise ValueError("Unexpected cloud document type")
            return data
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = exc
    raise RuntimeError("Neither GitHub Pages nor GitHub main catalogue is readable") from last_error


def artist_name(event, artists):
    ids = event.get("artistIds") or []
    if ids:
        return artists.get(ids[0], {}).get("name") or event.get("title", "")
    return event.get("title", "")


def published_venue_artist_hints(catalogue, day):
    """Public future bills by physical venue, for scheduling only.

    A promoter's canonical URL can differ from the venue's own detail URL.
    Both may announce the very same published show; do not spend scarce
    priority slots repeatedly rediscovering an already known artist at that
    venue. Such pages remain in the ordinary rotating pool (never excluded).
    This is NOT an approval, duplicate verdict or official-source signal.
    """
    if not isinstance(catalogue, dict) or not isinstance(day, dt.date):
        return {}
    artists = {str(a.get("id")): a.get("name")
               for a in catalogue.get("artists", []) if isinstance(a, dict)}
    venues = {str(v.get("id")): v
              for v in catalogue.get("venues", []) if isinstance(v, dict)}
    results = {}
    for event in catalogue.get("events", []):
        if (not isinstance(event, dict)
                or not isinstance(event.get("date"), str)
                or event["date"] < day.isoformat()
                or event.get("status") == "cancelled"):
            continue
        venue = venues.get(str(event.get("venueId")))
        if not venue:
            continue
        key = (norm(venue.get("name")), norm(venue.get("city")),
               str(venue.get("department")))
        if not key[0] or not key[1]:
            continue
        names = [artists.get(str(aid))
                 for aid in (event.get("artistIds") or [])]
        results.setdefault(key, set()).update(
            name for name in names if isinstance(name, str) and name.strip())
    return {key: frozenset(names) for key, names in results.items()}


def make_known_keys(catalogue):
    venues = {str(x["id"]): x for x in catalogue.get("venues", [])}
    artists = {str(x["id"]): x for x in catalogue.get("artists", [])}
    keys = set()
    for event in catalogue.get("events", []):
        venue = venues.get(str(event.get("venueId")), {})
        if event.get("date") and venue.get("city"):
            # Same-city artist is an ADVISORY collision only. The same artist
            # may appear at a different place (including a one-off outdoor
            # stage) without making it the already-published concert.
            common = (event["date"], norm(venue["city"]),
                      norm(artist_name(event, artists)))
            keys.add(common)
            if venue.get("name"):
                keys.add((common[0], common[1], norm(venue["name"]), common[2]))
        # Identical first-party detail URLs are a strong published-record
        # match, even when an agenda title omits supporting artists.
        source_url=event.get("officialUrl")
        if isinstance(source_url,str) and source_url.startswith("https://"):
            keys.add(("officialUrl",source_url))
    return keys


def mark_match(event, known):
    artist = event.get("leadArtist") or event.get("name") or ""
    day, city, name = (event.get("date"), norm(event.get("city")), norm(artist))
    location = norm(event.get("venue"))
    same_city_artist = (day, city, name) in known
    same_place_artist = (day, city, location, name) in known if location else False
    url = event.get("sourceUrl")
    same_url = isinstance(url, str) and ("officialUrl", url) in known
    # A bare legacy city/artist key cannot prove which venue was published.
    # Release its duplicate hold ONLY if the known catalogue also supplies
    # at least one named place for that same artist, city and day.
    has_named_reference = bool(same_city_artist and any(
        isinstance(key, tuple) and len(key) == 4
        and (key[0], key[1], key[3]) == (day, city, name)
        and bool(key[2]) for key in known))
    event["sameCityArtistCollisionAdvisory"] = bool(
        same_city_artist and location and has_named_reference
        and not same_place_artist and not same_url)
    event["possibleExistingConcert"] = bool(
        same_url or same_place_artist or
        (same_city_artist and (not location or not has_named_reference)))
    event["publicationAllowed"] = False
    event["reviewRequired"] = True
    return event


def reject_listing(title):
    """Bloque les annulations, réunions et festivals clairement nommés."""
    title = __import__("html").unescape(str(title or ""))
    title = unicodedata.normalize("NFKD", title.casefold()).encode("ascii", "ignore").decode()
    return bool(re.search(r"\b(annule|annulee|annulation|cancelled|canceled|reporte|reportee|postponed|festival|fest|reunion|atelier|conference|formation|cours)\b", title))


def iso_day(value):
    if not isinstance(value, str):
        return None
    try:
        return dt.date.fromisoformat(value[:10]).isoformat()
    except (ValueError, TypeError):
        return None


def event_status_cancelled(raw):
    status = ((raw.get("dates") or {}).get("status") or {}).get("code", "")
    status = str(status or raw.get("eventStatus") or "").casefold()
    return any(x in status for x in ("cancel", "postpon", "resched"))


def ticketmaster_candidate(raw, known, day):
    if event_status_cancelled(raw):
        return None
    starts = (raw.get("dates") or {}).get("start") or {}
    date = iso_day(starts.get("localDate"))
    venues = ((raw.get("_embedded") or {}).get("venues") or [])
    venue = venues[0] if venues else {}
    city = (venue.get("city") or {}).get("name", "")
    country = (venue.get("country") or {}).get("countryCode", "")
    attractions = ((raw.get("_embedded") or {}).get("attractions") or [])
    artist = (attractions[0].get("name") if attractions else None) or raw.get("name")
    name = raw.get("name") or artist
    if reject_listing(name):
        return None
    url = raw.get("url", "")
    if not date or date < day or country != "FR" or not city or not venue.get("name") or not artist:
        return None
    if not url.startswith("https://") or not raw.get("id"):
        return None
    labels = []
    for cat in raw.get("classifications") or []:
        for field in ("segment", "genre", "subGenre"):
            label = (cat.get(field) or {}).get("name")
            if label:
                labels.append(label)
    result = {
        "candidateId": "ticketmaster:" + str(raw["id"]),
        "source": "ticketmaster_api", "sourceUrl": url,
        "date": date, "localTime": starts.get("localTime"),
        "name": name, "leadArtist": artist, "venue": venue["name"],
        "city": city, "classification": sorted(set(labels)),
        "genreToConfirm": True, "sourceConfidence": "billetterie; à confirmer auprès du lieu",
    }
    return mark_match(result, known)


class EventHtml(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ld = []
        self.links = []
        self._script = False
        self._chunks = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type", "").split(";")[0].strip().casefold() == "application/ld+json":
            self._script = True
            self._chunks = []
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

    def handle_data(self, data):
        if self._script:
            self._chunks.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script:
            self.ld.append("".join(self._chunks))
            self._script = False


def flatten_ld(node):
    if isinstance(node, list):
        for item in node:
            yield from flatten_ld(item)
    elif isinstance(node, dict):
        types = node.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if any(str(t).rsplit("/", 1)[-1] in ("Event", "MusicEvent") for t in types):
            yield node
        for name in ("@graph", "itemListElement"):
            yield from flatten_ld(node.get(name, []))
        if "item" in node:
            yield from flatten_ld(node["item"])


def _resolve_event_performer_refs(document, event):
    """Resolve only explicit, unique performer references in this JSON-LD graph.

    Never infer a bill from nearby MusicGroup nodes or dereference URLs.
    Contradictory definitions, wrong types and partial inline assertions
    stay unresolved, so existing admission rules can reject the bill.
    """
    graph = (document.get("@graph") if isinstance(document, dict)
             else document if isinstance(document, list) else None)
    if not isinstance(graph, list):
        return event
    definitions = {}
    for node in graph:
        if not isinstance(node, dict) or set(node) == {"@id"}:
            continue
        key = node.get("@id")
        if isinstance(key, str) and key:
            definitions.setdefault(key, []).append(node)

    def resolve(value):
        if not isinstance(value, dict) or set(value) != {"@id"}:
            return value
        key = value["@id"]
        if not isinstance(key, str) or not key:
            return value
        matches = definitions.get(key, [])
        if len(matches) != 1:
            return value
        person = matches[0]
        if not official_rss_jsonld_bridge._event_types(
                person.get("@type")) & {"MusicGroup", "Person"}:
            return value
        return dict(person)

    performers = event.get("performer")
    if isinstance(performers, list):
        resolved = [resolve(p) for p in performers]
    else:
        resolved = resolve(performers)
    return {**event, "performer": resolved} if resolved != performers else event


def read_ld(html_text):
    parser = EventHtml()
    parser.feed(html_text)
    for script in parser.ld:
        try:
            document = json.loads(script)
            for event in flatten_ld(document):
                yield _resolve_event_performer_refs(document, event)
        except (ValueError, TypeError, json.JSONDecodeError):
            continue


def safe_name(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " + ".join(filter(None, (safe_name(x) for x in value)))
    if isinstance(value, dict):
        return str(value.get("name", ""))
    return ""


def explicit_music_event_keyword_genres(raw):
    """Read REVIEW-only genres from the event's own structured keyword tags.

    Schema.org MusicEvent sometimes exposes 'keywords' instead of 'genre'.
    Only exact, recognized subgenre labels qualify; descriptions, whole-site
    keywords, generic Rock, URL/HTML and free text cannot become evidence.
    No approval can result from this function.
    """
    if not isinstance(raw, dict):
        return []
    kinds = raw.get("@type", [])
    if isinstance(kinds, str):
        kinds = [kinds]
    if (not isinstance(kinds, list) or
            not any(isinstance(t, str) and
                    t.rsplit("/", 1)[-1] == "MusicEvent" for t in kinds)):
        return []
    keywords = raw.get("keywords", [])
    if isinstance(keywords, str):
        keywords = [keywords]
    if not isinstance(keywords, list) or len(keywords) > 40:
        return []
    recognized = {triage.words(g) for g in triage.POSITIVE_GENRES}
    labels, seen = [], set()
    for entry in keywords:
        if not isinstance(entry, str) or len(entry) > 300:
            continue
        for token in re.split(r"[,;|]", entry.replace(chr(10), ",")):
            tag = token.strip()
            key = triage.words(tag)
            if (not 2 <= len(tag) <= 80 or key not in recognized
                    or key in seen):
                continue
            seen.add(key)
            labels.append(tag)
            if len(labels) >= 20:
                return labels
    return labels


def venue_candidate(raw, source, page_url, known, day):
    date = iso_day(raw.get("startDate"))
    status = safe_name(raw.get("eventStatus")).casefold()
    if not date or date < day or ("cancel" in status or "postpon" in status):
        return None
    name = __import__("html").unescape(safe_name(raw.get("name")))
    if reject_listing(name):
        return None
    location = raw.get("location") or {}
    if isinstance(location, list):
        location = location[0] if location else {}
    if isinstance(location, str):
        location = {"name": location}
    address = location.get("address") or {}
    if isinstance(address, str):
        address = {}
    venue = safe_name(location) or source["name"]
    city = address.get("addressLocality") or source["city"]
    # Un agenda peut inclure des concerts d'autres salles : ne jamais
    # attribuer un événement extérieur à la salle en cours de vérification.
    source_venue = norm(source["name"])
    event_venue = norm(venue)
    source_city = norm(source["city"])
    event_city = norm(city)
    offsite = bool(
        (event_venue and source_venue
         and source_venue not in event_venue
         and event_venue not in source_venue)
        or (source_city and event_city and source_city != event_city)
    )
    # Official venue calendars may announce temporary stages or shows at
    # another hall. Archive these as research leads, not publishable events.
    if offsite:
        origin = source.get("url")
        if (not isinstance(origin, str)
                or urllib.parse.urlsplit(origin).scheme != "https"
                or not same_host(page_url, origin)):
            return None
        # The official agenda may contain an individually dated MusicEvent
        # without linking its own detail page. Discovery must preserve it as
        # a private search lead; publisher-level attestation is IMPOSSIBLE
        # until a real individual first-party page is independently found.
        types = official_rss_jsonld_bridge._event_types(raw.get("@type"))
        if "MusicEvent" not in types:
            return None
        if official_rss_jsonld_bridge.official_named_bill(
                raw.get("performer")) is None:
            return None
        country = address.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name") or country.get("@id")
        # Discovery must not require a postcode: a street performance or
        # temporary site can be legitimate before its address is proven.
        # Explicitly foreign events remain excluded.
        if (country is not None
                and norm(country) not in {
                    "fr", "france", "republiquefrancaise",
                }):
            return None
        if not address.get("addressLocality"):
            return None
    # Only an explicitly typed schema.org MusicGroup/Person is a named
    # performer. Many real official event pages expose a WordPress plugin's
    # generic {"@type": "Organization", "name": "Organization"} value
    # as performer; never turn that placeholder into a fictitious artist.
    # Keep the event title only as a discovery/review hint. It cannot satisfy
    # the independent official_named_bill() publisher verification.
    bill = official_rss_jsonld_bridge.official_named_bill(raw.get("performer"))
    artist = " + ".join(bill[0]) if bill is not None else name
    unnamed_support = bill[1] if bill is not None else None
    # The event's own structured genre is eligible for REVIEW triage only.
    # Do not promote keywords or the venue's generic description to evidence.
    event_genres = raw.get("genre", [])
    if isinstance(event_genres, str):
        event_genres = [event_genres]
    if not isinstance(event_genres, list):
        event_genres = []
    event_genres = [item.strip() for item in event_genres
                    if isinstance(item, str) and item.strip()][:20]
    provenance = "event_genre" if event_genres else None
    if not event_genres:
        event_genres = explicit_music_event_keyword_genres(raw)
        if event_genres:
            provenance = "event_keywords_review_only"
    keywords = " ".join(map(str, [raw.get("genre", ""), raw.get("keywords", ""), raw.get("description", "")]))
    if not name or not venue or not city:
        return None
    # Le titre peut être imprécis; aucune déduction automatique de la pertinence métal.
    relevant = bool(GENRE.search(unicodedata.normalize("NFKD", keywords).encode("ascii", "ignore").decode()))
    ref_url = raw.get("url") if isinstance(raw.get("url"), str) else ""
    if not ref_url.startswith("https://"):
        ref_url = page_url
    if offsite and not official_rss_jsonld_bridge.official_event_url(
            ref_url, source["url"]):
        # Ticketing partners never replace the first-party event page.
        ref_url = page_url
    # An external venue's department is NOT the source venue's department.
    postcode = str(address.get("postalCode") or "")
    department = source["department"]
    if offsite:
        if not re.fullmatch(r"[0-9]{5}", postcode):
            department = ""  # Unknown until independent geography succeeds.
        elif postcode.startswith(("97", "98")):
            department = postcode[:3]
        elif postcode.startswith("20"):
            department = ""  # Corsica's 2A/2B cannot be inferred from ZIP alone.
        else:
            department = postcode[:2]
    record = {
        "candidateId": (
            ("external:" if offsite else "venue:") + norm(source["name"])
            + ":" + date + ":" + norm(name)
            + (":" + norm(venue) if offsite else "")
        ),
        "source": ("agenda_officiel_lieu_a_verifier"
                   if offsite else "agenda_officiel_structuré"),
        "sourceUrl": ref_url, "sourcePage": page_url,
        "date": date, "name": name, "leadArtist": artist,
        "venue": venue, "city": city, "department": department,
        "classification": event_genres,
        "structuredGenreProvenance": provenance,
        "genreToConfirm": not relevant,
        "sourceConfidence": "agenda de salle; programmation et pertinence à contrôler",
    }
    if offsite:
        # Long multi-artist bills must not abort the ENTIRE private archive
        # because a discovered candidate ID exceeds intake_archive's cap.
        # A cryptographic suffix preserves stable per-event identity.
        if len(record["candidateId"]) > 220:
            full_id = record["candidateId"]
            record["candidateId"] = (
                full_id[:175] + ":" +
                hashlib.sha256(full_id.encode("utf-8")).hexdigest()[:20]
            )
        # The existing publisher has NO verifier for this quarantined source.
        record.update({
            "venueOutsideSource": True,
            "newVenueToReview": True,
            "sourceVenueName": source["name"],
            "sourceVenueCity": source["city"],
            "sourceVenueDepartment": source["department"],
            "sitePostalCodeFromOfficialEvent": postcode,
            "individualOfficialDetailMissing": not bool(
                official_rss_jsonld_bridge.official_event_url(
                    ref_url, source["url"])),
            "officialLocationIncomplete": not bool(
                re.fullmatch(r"[0-9]{5}", postcode)
                and address.get("addressCountry")),
            "publicationAllowed": False, "reviewRequired": True,
        })
    if bill is None:
        record["structuredPerformerProof"] = "missing_review_only"
    if unnamed_support is not None:
        record["unannouncedSupportLabel"] = unnamed_support
    return mark_match(record, known)


class RobotsObservationCache(dict):
    """Reuse legacy reads to compare policies; never influence collection."""
    def __init__(self, *, cadence=None):
        super().__init__()
        self.cadence = cadence
        self.policies = {}
        self.counts = {
            "checks": 0, "sameDecision": 0, "legacyAllowedCommonHeld": 0,
            "legacyHeldCommonAllowed": 0, "legacyAllowedCommonDeferred": 0,
            "legacyHeldCommonDeferred": 0, "observationErrors": 0,
        }
        self.outcomes = {}
        self.differences = {}
        self.dropped_differences = 0
        self.cadence_bands = {"1-3": 0, "4-10": 0, "11-60": 0, "61-86400": 0}
        self.cadence_seconds = {}

    def record(self, root, status, body, final):
        if self.cadence is not None:
            self.cadence.policy_read(root)
        try:
            # A different final URL is not the original robots response.
            # Do not infer the redirect chain from its final URL.
            self.policies[root] = (parse_policy(root + "/robots.txt", status, body)
                                   if final == root + "/robots.txt" else None)
        except Exception:
            self.policies[root] = None

    def observe(self, root, url, legacy):
        self.counts["checks"] += 1
        try:
            policy = self.policies.get(root)
            if policy is None:
                outcome = "ROBOTS_OBSERVATION_UNAVAILABLE"
                decision = {"allowed": False}
                self.counts["observationErrors"] += 1
                bucket = None
            else:
                decision = policy.verdict(AGENT, url, pacing=True)
                if self.cadence is not None:
                    self.cadence.observe(url, decision, legacy)
                outcome = decision["outcome"]
                if decision.get("minimum_interval_seconds", 0):
                    bucket = ("legacyAllowedCommonDeferred" if legacy
                              else "legacyHeldCommonDeferred")
                elif bool(decision["allowed"]) == legacy:
                    bucket = "sameDecision"
                else:
                    bucket = ("legacyAllowedCommonHeld" if legacy
                              else "legacyHeldCommonAllowed")
            self.outcomes[outcome] = self.outcomes.get(outcome, 0) + 1
            if bucket:
                self.counts[bucket] += 1
            interval = decision.get("minimum_interval_seconds", 0)
            if bucket in ("legacyAllowedCommonDeferred", "legacyHeldCommonDeferred"):
                band = ("1-3" if interval <= 3 else "4-10" if interval <= 10
                        else "11-60" if interval <= 60 else "61-86400")
                self.cadence_bands[band] += 1
            if bucket != "sameDecision":
                # A bounded origin digest can be matched against the private
                # source registry. It is not anonymization or a candidate URL.
                digest = hashlib.sha256(root.encode("utf-8")).hexdigest()
                if digest in self.differences or len(self.differences) < 128:
                    row = self.differences.setdefault(digest, {})
                    label = bucket or "observationErrors"
                    row[label] = row.get(label, 0) + 1
                    if interval:
                        self.cadence_seconds[digest] = max(
                            interval, self.cadence_seconds.get(digest, 0))
                else:
                    self.dropped_differences += 1
        except Exception:
            self.counts["observationErrors"] += 1

    def summary(self):
        return {"mode": "shadow_only", "additionalNetworkRequests": 0,
                **self.counts, "commonOutcomes": dict(sorted(self.outcomes.items())),
                "differencesByOriginDigest": {key: dict(value) for key, value in
                                              sorted(self.differences.items())},
                "differenceChecksBeyondCap": self.dropped_differences,
                "cadenceChecksByIntervalBand": dict(self.cadence_bands),
                "cadenceSecondsByOriginDigest": dict(sorted(self.cadence_seconds.items()))}


def robots_allow(url, cache):
    if excluded_source(url):
        return False
    p = urllib.parse.urlsplit(url)
    root = p.scheme + "://" + p.netloc
    if root not in cache:
        robot_url = root + "/robots.txt"
        try:
            cadence = getattr(cache, "cadence", None)
            text, final = (download(robot_url, timeout=7, cap=150_000, cadence=cadence)
                           if cadence is not None else download(robot_url, timeout=7, cap=150_000))
        except urllib.error.HTTPError as error:
            if isinstance(cache, RobotsObservationCache):
                cache.record(root, error.code, None, error.geturl())
            if error.code != 404:
                cache[root] = None
            else:
                cache[root] = True
        except Exception:
            cache[root] = None
            if isinstance(cache, RobotsObservationCache):
                cache.record(root, None, None, robot_url)
        else:
            if isinstance(cache, RobotsObservationCache):
                cache.record(root, 200, text, final)
            parser = urllib.robotparser.RobotFileParser()
            parser.parse(text.splitlines())
            cache[root] = parser
    policy = cache[root]
    allowed = policy is True or (policy is not None and policy.can_fetch(AGENT, url))
    if isinstance(cache, RobotsObservationCache):
        cache.observe(root, url, bool(allowed))
    return allowed


def same_host(link, root):
    a, b = urllib.parse.urlsplit(link), urllib.parse.urlsplit(root)
    return a.scheme == "https" and a.netloc.lower().removeprefix("www.") == b.netloc.lower().removeprefix("www.")


def record_detail_hold(diag, exc, official_url):
    """Keep bounded private diagnostics for rejected official detail pages.

    The rejection does NOT become a candidate or an approval.
    """
    diag["heldOrIrrelevant"] += 1
    reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:140]
    reasons = diag.setdefault("heldReasons", {})
    if len(reasons) >= 20 and reason not in reasons:
        reason = "Other rejection"
    reasons[reason] = reasons.get(reason, 0) + 1
    samples = diag.setdefault("heldReviewSamples", [])
    if len(samples) < 6:
        samples.append({"url": official_url, "reason": reason})


def scan_slot_for_hour(hour):
    """Three deterministic local-time slots without altering source quotas."""
    if not isinstance(hour, int) or not 0 <= hour <= 23:
        raise ValueError("Invalid local scan hour")
    return 0 if hour < 12 else 1 if hour < 18 else 2


def linked_first_party_dated_card_urls(page_html, source_url, today):
    """Follow dated official HTML cards even without schema.org or URL keywords.

    An event card containing its own <time datetime="YYYY-MM-DD"> and a
    visible named label is sufficient to NAVIGATE to a first-party detail.
    It is never proof of the concert, its music genre or its location.
    Robots, request quotas, redirect and independent publisher checks still
    apply at their existing stages.
    """
    if (not isinstance(page_html, str) or len(page_html) > 3_000_000
            or not isinstance(source_url, str)
            or not isinstance(today, dt.date)
            or isinstance(today, dt.datetime)):
        return []

    class DatedAnchors(html.parser.HTMLParser):
        INVISIBLE = frozenset({"script", "style", "template", "noscript", "svg"})

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.hidden_depth = 0
            self.current = None
            self.rows = []

        def handle_starttag(self, tag, attrs):
            if tag in self.INVISIBLE:
                self.hidden_depth += 1
                return
            if self.hidden_depth:
                return
            attributes = dict(attrs)
            if tag == "a" and self.current is None:
                style = str(attributes.get("style") or "")
                if ("hidden" in attributes
                        or attributes.get("aria-hidden") == "true"
                        or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                     style, re.I)):
                    return
                self.current = {"href": attributes.get("href"),
                                "dates": [], "text": []}
            elif tag == "time" and self.current is not None:
                day = iso_day(attributes.get("datetime"))
                if day:
                    self.current["dates"].append(day)

        def handle_data(self, data):
            if self.current is not None and not self.hidden_depth:
                self.current["text"].append(data)

        def handle_endtag(self, tag):
            if tag in self.INVISIBLE:
                self.hidden_depth = max(0, self.hidden_depth - 1)
                return
            if self.hidden_depth:
                return
            if tag == "a" and self.current is not None:
                self.rows.append(self.current)
                self.current = None

    parser = DatedAnchors()
    try:
        parser.feed(page_html)
        parser.close()
    except (ValueError, TypeError, RecursionError):
        return []

    links, seen = [], set()
    for anchor in parser.rows:
        href = anchor["href"]
        dates = set(anchor["dates"])
        label = " ".join(" ".join(anchor["text"]).split())
        if (not isinstance(href, str) or not href.strip()
                or len(dates) != 1 or next(iter(dates)) < today.isoformat()
                or not 5 <= len(label) <= 500
                or re.search(r"[^\W\d_]{3,}", label, re.UNICODE) is None
                or re.search(r"\b(?:annul[eé]|cancelled|postponed|report[eé])\b",
                             label, re.I)):
            continue
        link = urllib.parse.urljoin(source_url, href)
        if (official_rss_jsonld_bridge.official_event_url(link, source_url)
                and link != source_url and link not in seen):
            seen.add(link)
            links.append(link)
    return links


def linked_first_party_event_urls(page_html, source_url, today):
    """Official schema.org Event/MusicEvent links, independent of URL keywords.

    A real concert's first-party detail URL may be '/groupe-date-2027/'
    rather than '/concert/...'. Never let a path naming convention censor
    discovery. This function is ONLY candidate navigation: it cannot verify
    or publish a show, and cannot follow third-party or tracked URLs.
    """
    if (not isinstance(page_html, str) or len(page_html) > 3_000_000
            or not isinstance(source_url, str)
            or not isinstance(today, dt.date)
            or isinstance(today, dt.datetime)):
        return []
    links, seen = [], set()
    for event in read_ld(page_html):
        if not isinstance(event, dict):
            continue
        types = official_rss_jsonld_bridge._event_types(event.get("@type"))
        if not (types & {"MusicEvent", "Event"}):
            continue
        day = iso_day(event.get("startDate"))
        if not day or day < today.isoformat():
            continue
        if official_rss_jsonld_bridge.official_named_bill(
                event.get("performer")) is None:
            continue
        status = event.get("eventStatus") or ""
        if isinstance(status, dict):
            status = status.get("@id") or status.get("name") or ""
        if isinstance(status, str) and re.search(
                r"cancel|postpon|resched|annul|report", status, re.I):
            continue
        url = event.get("url")
        if (official_rss_jsonld_bridge.official_event_url(
                url, source_url) and url not in seen):
            seen.add(url)
            links.append(url)
    return links


DETAIL_HISTORY_SCHEMA = "grossesondes.concert.generic-detail-scheduling.v1"


def detail_key(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def load_detail_history(path):
    if path is None:
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(raw, dict) or raw.get("schema") != DETAIL_HISTORY_SCHEMA
                or raw.get("publicationAllowed") is not False
                or not isinstance(raw.get("sources"), dict)):
            return {}
        return {key: list(dict.fromkeys(items))
                for key, items in raw["sources"].items()
                if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key)
                and isinstance(items, list) and
                all(isinstance(i, str) and re.fullmatch(r"[0-9a-f]{64}", i)
                    for i in items)}
    except (OSError, ValueError, TypeError):
        return {}


def store_detail_history(path, history):
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".concert-detail-", suffix=".json",
                                      dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"schema": DETAIL_HISTORY_SCHEMA, "publicationAllowed": False,
                       "sources": history}, out, sort_keys=True)
            out.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def select_generic_official_detail_links(links, day, scan_slot, limit=3,
                                         known=None, artist_names=(),
                                         already_published_artist_names=(),
                                         recent_attempts=()):
    """Rotate bounded first-party details; give existing artists a discovery hint.

    Already published official URLs never displace unseen pages. On an
    independently reviewed first-party venue, at most two of six probes
    may be reserved for URLs naming *known catalogue artists*. The remaining
    capacity rotates across all other unseen shows, including unknown bands.
    Artist URLs only alter fetch order; they NEVER establish genre, event
    identity, venue authority or publication eligibility. Already published
    artist/venue pairs can also be announced under a different promoter URL;
    their first-party venue URLs stay in the rotating ordinary pool.
    """
    if (not isinstance(day, dt.date) or isinstance(day, dt.datetime)
            or scan_slot not in (0, 1, 2)
            or type(limit) is not int or not 0 <= limit <= 6):
        raise ValueError("Invalid official venue detail rotation")
    ordered = list(dict.fromkeys(link for link in links
                                  if isinstance(link, str) and link))
    if not ordered or not limit:
        return []

    rank = {key: i for i, key in enumerate(recent_attempts)}

    def rotate(pool, quota, stride=None):
        if not pool or not quota:
            return []
        offset = ((day.toordinal() * 3 + scan_slot)
                  * (stride if stride is not None else limit)) % len(pool)
        rotated = pool[offset:] + pool[:offset]
        if rank:
            # Unattempted pages first, then oldest attempts. Scheduling only.
            rotated.sort(key=lambda link: rank.get(detail_key(link), -1))
        return rotated[:quota]

    if not isinstance(known, (set, frozenset)):
        return rotate(ordered, limit)
    unseen = [link for link in ordered if ("officialUrl", link) not in known]
    published = [link for link in ordered if ("officialUrl", link) in known]

    # An index may list 40+ shows with an important far-future date at its
    # end. Use the public artist catalogue as a *navigation hint* only. Keep
    # four of six first-party reads for other artists so the national motor
    # remains open to previously unknown performers.
    hints = set()
    if (limit >= 3 and isinstance(artist_names, (list, tuple, set, frozenset))):
        for name in artist_names:
            if not isinstance(name, str):
                continue
            slug = re.sub(
                r"[^a-z0-9]+", "-",
                unicodedata.normalize("NFKD", name.casefold())
                .encode("ascii", "ignore").decode("ascii")
            ).strip("-")
            if len(slug) >= 4:
                hints.add("-" + slug + "-")
    # A prior official event from another domain may already be published
    # at this same venue. Avoid elevating its alternative URL above missing
    # shows. Demotion is not rejection: ordinary rotation still covers it.
    published_hints = set()
    if isinstance(already_published_artist_names,
                  (list, tuple, set, frozenset)):
        for name in already_published_artist_names:
            if not isinstance(name, str):
                continue
            slug = re.sub(
                r"[^a-z0-9]+", "-",
                unicodedata.normalize("NFKD", name.casefold())
                .encode("ascii", "ignore").decode("ascii")
            ).strip("-")
            if len(slug) >= 4:
                published_hints.add("-" + slug + "-")
    priority, ordinary = [], []
    for link in unseen:
        path = urllib.parse.unquote(urllib.parse.urlsplit(link).path)
        path_slug = "-" + re.sub(
            r"[^a-z0-9]+", "-",
            unicodedata.normalize("NFKD", path.casefold())
            .encode("ascii", "ignore").decode("ascii")
        ).strip("-") + "-"
        (priority if hints and any(h in path_slug for h in hints)
         and not any(h in path_slug for h in published_hints)
         else ordinary).append(link)

    if priority and ordinary:
        # Each lane advances by its own quota, without fixed-position
        # starvation or reading the same page twice within a scan slot.
        hinted = rotate(priority, min(2, limit), stride=min(2, limit))
        others = rotate(ordinary, limit - len(hinted),
                        stride=limit - len(hinted))
        selected = hinted + others
        if len(selected) < limit:
            remaining = [link for link in unseen if link not in set(selected)]
            selected += rotate(remaining, limit - len(selected))
    else:
        selected = rotate(unseen, limit)

    # Published pages can fill any remainder; the separate published-watch
    # workflow is still responsible for ongoing change detection.
    return selected + rotate(published, limit - len(selected))

def scan_venues(sources, known, day, report, max_p2=7, scan_slot=0,
                artist_names=(), published_artists_by_venue=None,
                detail_history=None, robots_observation=None,
                venue_identity_hints=(), origin_tracker=None):
    if scan_slot not in (0, 1, 2):
        raise ValueError("Only the three bounded local scan windows are allowed")
    sites = sources.get("venues") or []
    p1 = [s for s in sites if s["priority"] == "P1"]
    p2 = [s for s in sites if s["priority"] == "P2"]
    # Same number of P2 fetches per run; three daily runs discover distinct
    # venue cohorts instead of inspecting the same sites each time.
    start = ((day.toordinal() + scan_slot) * max_p2) % len(p2) if p2 else 0
    chosen = p1 + [p2[(start + i) % len(p2)] for i in range(min(max_p2, len(p2)))]
    collected = {}

    def remember(source, record):
        if origin_tracker is not None:
            origin_tracker.capture(source, record)
        collected[record["candidateId"]] = record
    robot_cache = robots_observation if robots_observation is not None else {}
    cadence = getattr(robot_cache, "cadence", None)

    cost_by_source = {}
    active_cost = None
    active_base = None
    deferred_rss = False

    def fetch_page(url, *args, observation_kind=None, **kwargs):
        kind = observation_kind or ("rss_detail" if deferred_rss else
                                    "root" if url == active_base else "auxiliary")
        with observe(active_cost, kind):
            if cadence is not None:
                return download(url, *args, cadence=cadence, **kwargs)
            return download(url, *args, **kwargs)

    def check_robots(url, cache):
        # The existing cache still decides whether any robots request is needed.
        with observe(active_cost, "robots"):
            return robots_allow(url, cache)

    # Defer RSS detail reads until all official feeds have been inspected.
    # This keeps the 12-page request budget while preventing early P1 venues
    # from consuming all requests before later venues get a chance.
    rss_probe_queue = []
    for source in chosen:
        base = source["url"]
        active_base = base
        active_cost = new_cost()
        cost_by_source[id(source)] = active_cost
        history_key = detail_key(base)
        recent = (detail_history.get(history_key, [])
                  if detail_history is not None else [])
        info = {"venue": source["name"], "url": base,
                "transportObservation": active_cost}
        if isinstance(source.get("id"), str):
            info["sourceId"] = source["id"]
        try:
            if not check_robots(base, robot_cache):
                raise RuntimeError("robots.txt indisponible ou accès non autorisé")
            first, final = fetch_page(base)
            # A reviewed organizer's own itinerary has a dedicated review-only
            # route. Do not treat the organizer city as a venue location or
            # follow external tickets during this P2 scan.
            if source.get("adapter") == organizer_visible_itinerary.PROFILE:
                rows = organizer_visible_itinerary.scan(
                    first, final, source, day, venue_identity_hints)
                for record in rows:
                    # The multi-date listing URL is not an event identifier.
                    match = mark_match(dict(record, sourceUrl=record["ticketUrl"]), known)
                    record["possibleExistingConcert"] = match["possibleExistingConcert"]
                    record["sameCityArtistCollisionAdvisory"] = match["sameCityArtistCollisionAdvisory"]
                    remember(source, record)
                info.update({"pagesChecked": 1, "candidatesDetected": len(rows),
                             "eventDetailLinksFound": len(rows),
                             "eventDetailPagesFetched": 0,
                             "organizerItineraryLeads": len(rows)})
                report.append(info)
                continue
            # Organizer ticket indexes are not venues. Consume their existing
            # P2 detail budget here, never generic navigation or feed probes.
            if source.get("adapter") == helloasso_organizer_adapter.PROFILE:
                rows, diag = helloasso_organizer_adapter.scan(
                    first, final, source, day, scan_slot,
                    allow=lambda url: check_robots(url, robot_cache), fetch=fetch_page)
                for record in rows:
                    mark_match(record, known)
                    remember(source, record)
                info.update({"adapterDiagnostic": diag,
                             "pagesChecked": 1 + diag["detailPagesRead"],
                             "candidatesDetected": len(rows),
                             "eventDetailLinksFound": diag["eventLinksFound"],
                             "eventDetailPagesFetched": diag["detailPagesRead"]})
                report.append(info)
                continue
            if not same_host(final, base):
                raise RuntimeError("redirection hors domaine, examen nécessaire")
            # This reviewed index carries individual IDs, civil dates and
            # named artist annotations. Use the already guarded index fetch;
            # shared ticket links and ephemeral widget context are not probes.
            import nautilus_openagenda_review
            if nautilus_openagenda_review.source_matches(source):
                rows = nautilus_openagenda_review.index_candidates(first, final, source, day)
                for row in rows:
                    mark_match(row, known)
                    remember(source, row)
                info.update({"pagesChecked": 1, "candidatesDetected": len(rows),
                             "eventDetailLinksFound": len(rows),
                             "eventDetailPagesFetched": 0, "htmlVisibleBillLeads": len(rows),
                             "nautilusIndexLeads": len(rows)})
                report.append(info)
                continue
            # Fixed-venue mixed programmes may expose dated article cards
            # whose artist links have no event keywords or datetime tags.
            # Discover from this already guarded P2 index, not from a guessed
            # genre or an entire festival edition. No new detail requests here.
            import fixed_venue_dated_programme
            if source.get("adapter") == fixed_venue_dated_programme.PROFILE:
                rows = fixed_venue_dated_programme.index_candidates(first, final, source, day)
                for record in rows:
                    mark_match(record, known)
                    remember(source, record)
                info.update({"pagesChecked": 1, "candidatesDetected": len(rows),
                             "eventDetailLinksFound": len(rows), "eventDetailPagesFetched": 0,
                             "htmlVisibleBillLeads": len(rows)})
                report.append(info)
                continue
            parser = EventHtml()
            parser.feed(first)
            pages = [(first, final)]
            # Navigation bornée vers les vraies fiches annoncées dans
            # schema.org, même si leur URL ne contient ni /concert/ ni
            # /evenement/. La source et la cible restent first-party HTTPS.
            # Le vérificateur et le publisher demeurent indépendants.
            links = linked_first_party_event_urls(first, base, day)
            for linked in linked_first_party_dated_card_urls(first, final, day):
                if linked not in links:
                    links.append(linked)
            for href in parser.links:
                next_url = urllib.parse.urljoin(final, href).split("#")[0]
                if same_host(next_url, base) and EVENT_URL.search(urllib.parse.urlsplit(next_url).path):
                    if next_url not in links and next_url != final:
                        links.append(next_url)
            # The code-reviewed generic venue contract accepts INDIVIDUAL
            # show pages only. Generic /agenda/, /programmation/ and filtered
            # listings previously consumed the three daily detail probes even
            # though they can never prove a concert via the HTML verifier.
            # This restricts reads ONLY for venues already present in the
            # immutable verified host/venue manifest. Other collectors keep
            # their existing navigation behaviour and network budget.
            import generic_music_event
            reviewed_generic_source = any(
                norm(source.get("name")) == norm(spec["name"])
                and norm(source.get("city")) == norm(spec["city"])
                and str(source.get("department")) == spec["department"]
                and urllib.parse.urlsplit(base).hostname == spec["host"]
                for spec in generic_music_event.SPECS.values()
            )
            if reviewed_generic_source:
                identity = {
                    "venue": source.get("name"), "city": source.get("city"),
                    "department": source.get("department"),
                }
                links = [
                    link for link in links
                    if generic_music_event.trusted_spec({
                        **identity, "sourceUrl": link,
                    }) is not None
                ]
            # The reviewed Drupal profile uses actual /agenda/<slug> event links.
            # Do not let menu/filter/archive URLs occupy its existing detail slots.
            import drupal_session_detail_review
            if drupal_session_detail_review.source_matches(source):
                links = [link for link in links if drupal_session_detail_review.detail_url(link)]
            # Keep the existing three probes, but use them on actual Bataclan
            # detail pages rather than menu and filtered programming links.
            import bataclan_detail_review
            bataclan_source = bataclan_detail_review.source_matches(source)
            if bataclan_source:
                links = bataclan_detail_review.detail_links(links)
            # The registered Machine concert index exposes complete civil
            # dates and named titles. Reuse its once-fetched HTML; the normal
            # three detail probes still rotate and respect robots/cadence.
            import machine_moulin_rouge_review
            machine_source = machine_moulin_rouge_review.source_matches(source)
            machine_rows = []
            if machine_source:
                machine_rows = machine_moulin_rouge_review.index_candidates(
                    first, final, source, day)
                links = machine_moulin_rouge_review.detail_links(links)
            # Prune only a successfully read index; other sources keep history.
            active = {detail_key(link) for link in links}
            recent = [key for key in recent if key in active]
            if detail_history is not None:
                detail_history[history_key] = recent
            for link in ([] if source.get("adapter") in (
                    "tetris_official_detail_review", "cargo_official_detail_review",
                    "bbc_official_detail_review",
                    "antipode_official_detail_review",
                    "bonjour_minuit_official_detail_review",
                    "grillen_official_detail_review",
                    "limoges_municipal_card_detail_review",
                    "bateau_ivre_official_detail_review",
                    "laiterie_official_detail_review",
                    "echonova_official_detail_review")
                         else select_generic_official_detail_links(
                             links, day, scan_slot,
                             limit=6 if reviewed_generic_source else 3,
                             known=known if reviewed_generic_source else None,
                             artist_names=artist_names if reviewed_generic_source
                             else (),
                             already_published_artist_names=(
                                 (published_artists_by_venue or {}).get(
                                     (norm(source.get("name")),
                                      norm(source.get("city")),
                                      str(source.get("department"))), ()
                                 ) if reviewed_generic_source else ()
                             ), recent_attempts=recent)):
                attempted = True
                if check_robots(link, robot_cache):
                    try:
                        text, url = fetch_page(link)
                        if same_host(url, base):
                            pages.append((text, url))
                    except CadenceWaitIncomplete:
                        attempted = False
                    except Exception:
                        pass
                # Preserve the existing fair rotation for denied/failed
                # paths, but never consume a deliberately unstarted retry.
                if detail_history is not None and attempted:
                    key = detail_key(link)
                    if key in recent:
                        recent.remove(key)
                    recent.append(key)
            count = 0
            if source.get("adapter") == "echonova_official_detail_review":
                # Exact first-party programme and at most six named details.
                # Rock/metal/punk must be confirmed on each individual page;
                # electronic "hardcore" is never sufficient.
                adapter = echonova_adapter
                urls = adapter.agenda_links(first, final)
                chosen_urls = adapter.select_urls(
                    urls, known, day.isoformat(),
                    source.get("maxDetailPagesPerRun", 6))
                diag = {
                    "method": "bounded_echonova_official_detail_review",
                    "agendaPagesRead": 1, "eventLinksFound": len(urls),
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "alreadyLikelyPublished": 0,
                    "heldOrIrrelevant": 0, "publicationAllowed": False,
                }
                for detail_url in chosen_urls:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        detail_html, actual = fetch_page(
                            detail_url, timeout=12, cap=1_000_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = adapter.candidate(
                                detail_html, actual, source, day.isoformat())
                        except (ValueError, TypeError, KeyError) as exc:
                            record_detail_hold(diag, exc, detail_url)
                            continue
                        mark_match(record, known)
                        diag["alreadyLikelyPublished"] += int(
                            record["possibleExistingConcert"])
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "bateau_ivre_official_detail_review":
                # WordPress event links contain an accented segment and are
                # therefore not picked up by the old ASCII generic scanner.
                # Two separately pinned sources: current-month programme and
                # 2027 index; no historical/paginated crawls, no publication.
                adapter = bateau_ivre_adapter
                urls = adapter.archive_links(first, final)
                chosen_urls = adapter.select_urls(
                    urls, known, day.isoformat(),
                    source.get("maxDetailPagesPerRun", 6),
                    scan_slot=scan_slot)
                diag = {
                    "method": ("pinned_current_programme_to_detail"
                               if source["url"] == adapter.CURRENT
                               else "single_2027_annual_official_archive_to_detail"),
                    "agendaPagesRead": 1, "eventLinksFound": len(urls),
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "alreadyLikelyPublished": 0,
                    "heldOrIrrelevant": 0, "publicationAllowed": False,
                }
                for detail_url in chosen_urls:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        html_detail, actual = fetch_page(
                            detail_url, timeout=12, cap=1_000_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            item = adapter.candidate(
                                html_detail, actual, source, day.isoformat())
                        except (ValueError, TypeError, KeyError) as exc:
                            record_detail_hold(diag, exc, detail_url)
                            continue
                        mark_match(item, known)
                        diag["alreadyLikelyPublished"] += int(
                            item["possibleExistingConcert"])
                        remember(source, item)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "grillen_official_detail_review":
                # Three first-party agenda pages maximum, nine named details.
                # A missing 2026/2027 year is a *held* lead, never guessed.
                adapter = undercovered_official_adapter
                all_urls = adapter.grillen_links(first, final)
                agenda_pages, agenda_errors = 1, 0
                for page_no in (1, 2):
                    page_url = adapter.GRILLEN_AGENDA + "&page=" + str(page_no)
                    try:
                        if not check_robots(page_url, robot_cache):
                            agenda_errors += 1
                            continue
                        page_body, actual = fetch_page(page_url, timeout=11, cap=850_000)
                        if actual != page_url:
                            agenda_errors += 1
                            continue
                        all_urls += adapter.grillen_links(page_body, actual)
                        agenda_pages += 1
                    except Exception:
                        agenda_errors += 1
                selected = adapter.select_urls(
                    all_urls, known, day.isoformat(),
                    source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "grillen_bounded_first_party_detail_year_check",
                    "agendaPagesRead": agenda_pages, "agendaErrors": agenda_errors,
                    "eventLinksFound": len(set(all_urls)), "detailPagesRead": 0,
                    "detailErrors": 0, "heldOrIrrelevant": 0,
                    "datedGenreLeads": 0, "alreadyLikelyPublished": 0,
                    "publicationAllowed": False,
                }
                for detail_url in selected:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        page, actual = fetch_page(detail_url, timeout=11, cap=850_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = adapter.grillen_detail(
                                page, actual, source, day.isoformat())
                        except (ValueError, KeyError, TypeError) as exc:
                            record_detail_hold(diag, exc, detail_url)
                            continue
                        mark_match(record, known)
                        diag["alreadyLikelyPublished"] += int(
                            record["possibleExistingConcert"])
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "limoges_municipal_card_detail_review":
                adapter = undercovered_official_adapter
                cards = adapter.limoges_cards(first, final, day.isoformat())
                # De-dup by exact first-party detail URL; a municipal agenda
                # may contain several venues, never relabel their events.
                card_by_url = {c["url"]: c for c in cards}
                urls = adapter.select_urls(
                    list(card_by_url), known, day.isoformat(),
                    source.get("maxDetailPagesPerRun", 5))
                diag = {
                    "method": "municipal_card_full_date_and_named_detail",
                    "agendaPagesRead": 1, "agendaErrors": 0,
                    "eventLinksFound": len(card_by_url),
                    "detailPagesRead": 0, "detailErrors": 0,
                    "heldOrIrrelevant": 0, "datedGenreLeads": 0,
                    "alreadyLikelyPublished": 0, "publicationAllowed": False,
                }
                for detail_url in urls:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        page, actual = fetch_page(detail_url, timeout=11, cap=800_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = adapter.limoges_detail(
                                page, card_by_url[detail_url],
                                source, day.isoformat())
                        except (ValueError, KeyError, TypeError) as exc:
                            record_detail_hold(diag, exc, detail_url)
                            continue
                        mark_match(record, known)
                        diag["alreadyLikelyPublished"] += int(
                            record["possibleExistingConcert"])
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "letempsmachine_official_detail_review":
                # The agenda is only a URL index. A detail must establish its
                # own full year, venue and genre; never infer musical start
                # from ticket times (the venue explicitly says 'doors').
                urls = letempsmachine_adapter.agenda_links(first, final)
                pages_checked, page_errors = 1, 0
                extra_url = letempsmachine_adapter.AGENDA + "&page=1"
                if (source.get("maxAgendaPagesPerRun", 2) >= 2
                        and letempsmachine_adapter.valid_agenda(extra_url)):
                    try:
                        if check_robots(extra_url, robot_cache):
                            extra_html, actual = fetch_page(
                                extra_url, timeout=11, cap=1_400_000)
                            if actual == extra_url:
                                urls += letempsmachine_adapter.agenda_links(
                                    extra_html, actual)
                                pages_checked += 1
                            else:
                                page_errors += 1
                        else:
                            page_errors += 1
                    except Exception:
                        page_errors += 1
                selected = letempsmachine_adapter.choose(
                    urls, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "bounded_letempsmachine_official_individual_pages",
                    "agendaPagesRead": pages_checked, "agendaErrors": page_errors,
                    "eventLinksFound": len(set(urls)),
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "alreadyLikelyPublished": 0,
                    "heldOrIrrelevant": 0, "publicationAllowed": False,
                }
                cached = {page_url: text for text, page_url in pages}
                for url in selected:
                    try:
                        if not check_robots(url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        if url in cached:
                            page, actual = cached[url], url
                        else:
                            page, actual = fetch_page(url, timeout=11, cap=1_000_000)
                        if actual != url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = letempsmachine_adapter.candidate(
                                page, url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        diag["alreadyLikelyPublished"] += int(
                            record["possibleExistingConcert"])
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "tetris_official_detail_review":
                # Le Tetris frequently omits the year: NEVER derive it from
                # current month, programme order or a previous publication.
                # Only first-party detail evidence can produce a dated lead.
                urls = tetris_adapter.agenda_links(first, final)
                selected = tetris_adapter.choose(
                    urls, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "bounded_tetris_first_party_detail_review",
                    "agendaPagesRead": 1, "eventLinksFound": len(urls),
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "undatedYearReviewLeads": 0,
                    "heldOrIrrelevant": 0, "alreadyLikelyPublished": 0,
                    "publicationAllowed": False,
                }
                for detail_url in selected:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        page, actual = fetch_page(
                            detail_url, timeout=11, cap=900_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = tetris_adapter.candidate(
                                page, detail_url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        remember(source, record)
                        diag["alreadyLikelyPublished"] += int(
                            record["possibleExistingConcert"])
                        if record["date"]:
                            diag["datedGenreLeads"] += 1
                        else:
                            diag["undatedYearReviewLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "cargo_official_detail_review":
                # The broad Concert menu mixes genres and venues. Only
                # individual official on-site details with a full ticket date
                # and distinct door/concert-start labels can produce leads.
                urls = cargo_adapter.agenda_links(first, final)
                selected = cargo_adapter.selected_urls(
                    urls, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "bounded_cargo_ticket_facts_detail_review",
                    "eventLinksFound": len(urls), "agendaPagesRead": 1,
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "heldOrIrrelevant": 0,
                    "possibleExisting": 0, "explicitConcertStart": 0,
                    "publicationAllowed": False,
                }
                for detail_url in selected:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        page, actual = fetch_page(detail_url, timeout=11, cap=1_000_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = cargo_adapter.candidate(
                                page, detail_url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        diag["possibleExisting"] += int(
                            record["possibleExistingConcert"])
                        diag["explicitConcertStart"] += int(
                            record["timeMeaning"] == "explicit_first_party_concert_start")
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "bbc_official_detail_review":
                # BBC WordPress listing gives first-party named detail URLs.
                # The individual H2 proves full day/month/year but its printed
                # 20:00 NEVER proves the musical start. All leads stay private.
                urls = bbc_adapter.official_links(first, final)
                selected = bbc_adapter.selected_urls(
                    urls, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "bounded_bbc_first_party_detail_review",
                    "eventLinksFound": len(urls), "agendaPagesRead": 1,
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "heldOrIrrelevant": 0,
                    "possibleExisting": 0, "unqualifiedDisplayClocks": 0,
                    "publicationAllowed": False,
                }
                for detail_url in selected:
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        page, actual = fetch_page(
                            detail_url, timeout=11, cap=1_000_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = bbc_adapter.candidate(
                                page, detail_url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        diag["possibleExisting"] += int(
                            record["possibleExistingConcert"])
                        diag["unqualifiedDisplayClocks"] += int(
                            record["announcedClock"] is not None)
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "chatodo_official_detail_review":
                # WordPress cards omit the YEAR: first-party individual pages
                # must prove year, genre, headline and exact Chato'do room.
                pages_seen, page_errors = 1, 0
                links = chatodo_adapter.official_links(first, final)
                for number in range(2, max(2, min(4, int(
                        source.get("maxAgendaPagesPerRun", 2))) + 1)):
                    page_url = chatodo_adapter.AGENDA + "page/" + str(number) + "/"
                    try:
                        if not chatodo_adapter.agenda_url(page_url) or not check_robots(
                                page_url, robot_cache):
                            page_errors += 1
                            continue
                        html_page, actual = fetch_page(
                            page_url, timeout=12, cap=1_500_000)
                        if actual != page_url:
                            page_errors += 1
                            continue
                        links += chatodo_adapter.official_links(html_page, actual)
                        pages_seen += 1
                    except Exception:
                        page_errors += 1
                selected = chatodo_adapter.selected_urls(
                    links, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {"method": "bounded_chatodo_first_party_individual_details",
                        "agendaPagesRead": pages_seen,
                        "agendaErrors": page_errors,
                        "eventLinksFound": len(set(links)),
                        "detailPagesRead": 0, "detailErrors": 0,
                        "datedGenreLeads": 0, "heldOrIrrelevant": 0,
                        "alreadyLikelyPublished": 0,
                        "publicationAllowed": False}
                cached = {u: t for t, u in pages}
                for url in selected:
                    try:
                        if not check_robots(url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        if url in cached:
                            detail, actual = cached[url], url
                        else:
                            detail, actual = fetch_page(url, timeout=11, cap=1_100_000)
                        if actual != url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            record = chatodo_adapter.candidate(
                                detail, url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        diag["alreadyLikelyPublished"] += int(
                            record["possibleExistingConcert"])
                        remember(source, record)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "astrolabe_official_detail_review":
                # Homepage is a curated current-event index; /agenda/ includes
                # many years of archives and is deliberately never scanned.
                urls = astrolabe_adapter.detail_urls(first, final)
                selected = astrolabe_adapter.selected_urls(
                    urls, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "bounded_astrolabe_first_party_event_details",
                    "eventLinksFound": len(urls),
                    "detailPagesChecked": 0,
                    "datedGenreLeads": 0,
                    "alreadyKnownUrls": sum(("officialUrl", u) in known for u in urls),
                    "heldOrIrrelevant": 0,
                    "fetchErrors": 0,
                    "publicationAllowed": False,
                }
                for event_url in selected:
                    try:
                        if not check_robots(event_url, robot_cache):
                            diag["fetchErrors"] += 1
                            continue
                        page, actual = fetch_page(event_url, timeout=10, cap=900_000)
                        if actual != event_url:
                            diag["fetchErrors"] += 1
                            continue
                        diag["detailPagesChecked"] += 1
                        try:
                            record = astrolabe_adapter.detail_candidate(
                                page, event_url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        remember(source, record)
                        count += 1
                        diag["datedGenreLeads"] += 1
                    except Exception:
                        diag["fetchErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "bonjour_minuit_official_detail_review":
                # Bonjour Minuit: index is ONLY an event URL index. Event
                # date/genre/room must all come from the named first-party
                # detail, not the agenda's door clocks or a biography.
                urls = bonjour_minuit_adapter.agenda_links(first, final)
                selected = bonjour_minuit_adapter.choose(
                    urls, known, day.isoformat(),
                    limit=source.get("maxDetailPagesPerRun", 8))
                diag = {
                    "method": "bounded_bonjour_minuit_named_first_party_details",
                    "agendaPagesRead": 1, "agendaErrors": 0,
                    "eventLinksFound": len(urls),
                    "detailPagesRead": 0, "detailErrors": 0,
                    "datedGenreLeads": 0, "alreadyLikelyPublished": 0,
                    "heldOrIrrelevant": 0, "soldOutReviewNotices": 0,
                    "cancellationReviewNotices": 0,
                    "publicationAllowed": False,
                }
                # One page / max eight nominated first-party detail requests.
                # No unverified load-more, archive, calendar or ticketing API.
                for detail_url in selected:
                    try:
                        if not bonjour_minuit_adapter.detail_url(detail_url) == detail_url or not check_robots(
                                detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        html, actual = fetch_page(detail_url, timeout=11, cap=900_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            item = bonjour_minuit_adapter.candidate(
                                html, detail_url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(item, known)
                        diag["alreadyLikelyPublished"] += int(
                            item["possibleExistingConcert"])
                        diag["soldOutReviewNotices"] += int(item["soldOutNotice"])
                        diag["cancellationReviewNotices"] += int(
                            item["cancellationNotice"])
                        remember(source, item)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "antipode_official_detail_review":
                # Antipode: the dated full-year agenda is the index. Every
                # event must have a matching first-party named page and exact
                # Antipode Grande Scène. The site has no verified pagination.
                cards = antipode_adapter.agenda_cards(
                    first, final, day.isoformat())
                distinct = {c["url"]: c for c in cards}
                limit = max(1,min(10,int(source.get("maxDetailPagesPerRun",8))))
                selected = antipode_adapter.selected_cards(
                    cards,known,day.isoformat(),limit=limit)
                diag = {
                    "method":"bounded_first_party_antipode_agenda_details",
                    "agendaPagesRead":1,"agendaErrors":0,
                    "datedGenreLinks":len(distinct),
                    "detailPagesRead":0,"detailErrors":0,
                    "datedGenreLeads":0,"alreadyLikelyPublished":0,
                    "cancellationReviewNotices":0,"soldOutReviewNotices":0,
                    "heldOrIrrelevant":0,"publicationAllowed":False,
                }
                # One detail per official link; never follow venue footers or
                # card recommendations and never use a guessed ?page= query.
                cached = {u: text for text,u in pages}
                for card in selected:
                    link = card["url"]
                    try:
                        if not antipode_adapter.official_link(link) == link or not check_robots(
                                link,robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        if link in cached:
                            detail,actual=cached[link],link
                        else:
                            detail,actual=fetch_page(link,timeout=11,cap=900_000)
                        if actual != link:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            item = antipode_adapter.candidate(
                                detail,link,card,source,day.isoformat())
                        except (ValueError,TypeError,KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(item,known)
                        diag["alreadyLikelyPublished"] += int(
                            item["possibleExistingConcert"])
                        diag["cancellationReviewNotices"] += int(
                            item["cancellationNotice"])
                        diag["soldOutReviewNotices"] += int(
                            item["soldOutNotice"])
                        remember(source, item)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "le106_official_agenda_review":
                # Le 106: agenda officiel paginé avec années explicites.
                # Le détail nominatif permet de retrouver les premières parties,
                # mais ne prouve JAMAIS l'heure de début musical.
                max_pages = max(1, min(3, int(source.get("maxAgendaPagesPerRun", 3))))
                max_rotation = max(1, min(5, int(source.get("agendaPageRotationMax", 5))))
                cards = le106_adapter.agenda_cards(first, final, day.isoformat())
                agenda_pages_read, agenda_errors = 1, 0
                for offset in range(min(max_pages - 1, max_rotation)):
                    page_number = 1 + ((day.toordinal() + offset) % max_rotation)
                    page_url = le106_adapter.AGENDA + "?page=" + str(page_number)
                    try:
                        if not le106_adapter.valid_agenda(page_url) or not check_robots(
                                page_url, robot_cache):
                            agenda_errors += 1
                            continue
                        page_html, actual = fetch_page(page_url, timeout=11, cap=1_500_000)
                        if actual != page_url:
                            agenda_errors += 1
                            continue
                        cards.extend(le106_adapter.agenda_cards(
                            page_html, page_url, day.isoformat()))
                        agenda_pages_read += 1
                    except Exception:
                        agenda_errors += 1
                distinct = {x["url"]: x for x in cards}
                limit = max(1, min(8, int(source.get("maxDetailPagesPerRun", 8))))
                selected = le106_adapter.selected_cards(
                    list(distinct.values()), known, day.isoformat(), limit=limit)
                diag = {
                    "method": "bounded_official_106_agenda_detail_review",
                    "agendaPagesRead": agenda_pages_read,
                    "agendaErrors": agenda_errors,
                    "datedGenreLinks": len(distinct),
                    "detailPagesRead": 0,
                    "detailErrors": 0,
                    "datedGenreLeads": 0,
                    "alreadyLikelyPublished": 0,
                    "publicationAllowed": False,
                }
                cached = {u: t for t, u in pages}
                for card in selected:
                    detail_url = card["url"]
                    try:
                        if not check_robots(detail_url, robot_cache):
                            diag["detailErrors"] += 1
                            continue
                        if detail_url in cached:
                            detail, actual = cached[detail_url], detail_url
                        else:
                            detail, actual = fetch_page(
                                detail_url, timeout=11, cap=900_000)
                        if actual != detail_url:
                            diag["detailErrors"] += 1
                            continue
                        diag["detailPagesRead"] += 1
                        try:
                            candidate = le106_adapter.candidate(
                                detail, detail_url, card, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            continue
                        mark_match(candidate, known)
                        diag["alreadyLikelyPublished"] += int(
                            candidate["possibleExistingConcert"])
                        remember(source, candidate)
                        diag["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diag["detailErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "laiterie_official_detail_review":
                # The official programme has several pages, but discovery
                # remains bounded to page one and one rotating later page.
                last = laiterie_adapter.max_agenda_page(first, final)
                page_number = (2 + (day.toordinal() + scan_slot) % (last - 1)) if last > 1 else None
                extra_agendas = []
                diag = {"method": "rotating_first_party_laiterie_details",
                        "lastAgendaPage": last, "agendaPagesChecked": 1,
                        "agendaErrors": 0, "eventLinksFound": 0,
                        "detailPagesChecked": 0, "datedGenreLeads": 0,
                        "alreadyKnownUrls": 0, "heldOrIrrelevant": 0,
                        "fetchErrors": 0, "publicationAllowed": False}
                if page_number:
                    second = f"https://www.artefact.org/la-laiterie/programmation/page/{page_number}/"
                    try:
                        if check_robots(second, robot_cache):
                            html2, actual2 = fetch_page(second, timeout=12, cap=1_200_000)
                            if actual2 == second:
                                extra_agendas.append((html2, actual2))
                                diag["agendaPagesChecked"] += 1
                            else:
                                diag["agendaErrors"] += 1
                        else:
                            diag["agendaErrors"] += 1
                    except Exception:
                        diag["agendaErrors"] += 1
                detail_urls = sorted({
                    u for html_text, site_url in [(first,final), *extra_agendas]
                    for u in laiterie_adapter.links(html_text,site_url)
                })
                # Prioritize unpublished evidence pages without treating
                # them as confirmed new events.
                unseen = [u for u in detail_urls if ("officialUrl", u) not in known]
                seen = [u for u in detail_urls if ("officialUrl", u) in known]
                diag["eventLinksFound"] = len(detail_urls)
                diag["alreadyKnownUrls"] = len(seen)
                limit = max(1, min(10, int(source.get("maxDetailPagesPerRun", 8))))
                head = min(3, len(unseen), limit)
                selected = unseen[:head]
                pool = unseen[head:] + seen
                if pool and len(selected) < limit:
                    slots = min(len(pool), limit-len(selected))
                    offset = ((day.toordinal() + scan_slot)*slots) % len(pool)
                    selected.extend(pool[(offset+i) % len(pool)] for i in range(slots))
                for url in selected:
                    try:
                        if not check_robots(url, robot_cache):
                            diag["fetchErrors"] += 1
                            continue
                        page, actual = fetch_page(url, timeout=10, cap=900_000)
                        if actual != url:
                            diag["fetchErrors"] += 1
                            continue
                        diag["detailPagesChecked"] += 1
                        try:
                            record = laiterie_adapter.details(
                                page, url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        remember(source, record)
                        count += 1
                        diag["datedGenreLeads"] += 1
                    except Exception:
                        diag["fetchErrors"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "blacklab_official_detail_review":
                # The Events Calendar at /agenda/: first party event details.
                # Only explicitly year-qualified date labels qualify.
                candidates = set(blacklab_adapter.detail_urls(first, final))
                diag = {
                    "method": "bounded_official_blacklab_individual_details",
                    "agendaPagesChecked": 1, "eventLinksFound": 0,
                    "detailPagesChecked": 0, "datedGenreLeads": 0,
                    "yearMissingOrIrrelevant": 0,
                    "unavailable": 0, "publicationAllowed": False,
                }
                next_page = "https://theblacklab.fr/agenda/liste/page/2/"
                if next_page in [
                        urllib.parse.urljoin(final, href)
                        for href in parser.links]:
                    try:
                        if check_robots(next_page, robot_cache):
                            extra, actual = fetch_page(
                                next_page, timeout=12, cap=900_000)
                            if actual == next_page:
                                candidates.update(
                                    blacklab_adapter.detail_urls(extra, actual))
                                diag["agendaPagesChecked"] += 1
                            else:
                                diag["unavailable"] += 1
                        else:
                            diag["unavailable"] += 1
                    except Exception:
                        diag["unavailable"] += 1
                links = sorted(candidates)
                unseen = [u for u in links if ("officialUrl", u) not in known]
                seen = [u for u in links if ("officialUrl", u) in known]
                diag["eventLinksFound"] = len(links)
                limit = max(1, min(12, int(source.get("maxDetailPagesPerRun", 10))))
                selected = unseen[:min(5, len(unseen), limit)]
                pool = unseen[len(selected):] + seen
                if pool and len(selected) < limit:
                    slots = min(len(pool), limit - len(selected))
                    offset = (day.toordinal() * slots) % len(pool)
                    selected.extend(pool[(offset+i) % len(pool)]
                                    for i in range(slots))
                for link in selected:
                    try:
                        if not check_robots(link, robot_cache):
                            diag["unavailable"] += 1
                            continue
                        page, actual = fetch_page(
                            link, timeout=10, cap=850_000)
                        if actual != link:
                            diag["unavailable"] += 1
                            continue
                        diag["detailPagesChecked"] += 1
                        try:
                            record = blacklab_adapter.detail_candidate(
                                page, link, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["yearMissingOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        remember(source, record)
                        count += 1
                        diag["datedGenreLeads"] += 1
                    except Exception:
                        diag["unavailable"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "rockstore_official_detail_review":
                # Rockstore /concerts/: link index covering 2026-2027.
                # Read bounded individual official details; avoid club nights
                # and do not derive a concert-start time from event clock text.
                urls = rockstore_adapter.detail_urls(first, final, day.isoformat())
                limit = max(1, min(14, int(source.get("maxDetailPagesPerRun", 12))))
                seen = [u for u in urls if ("officialUrl", u) in known]
                selected = rockstore_adapter.selected_details(
                    urls, known, day.isoformat(), limit,
                    scan_slot=scan_slot)
                diag = {
                    "method": "rotating_official_rockstore_individual_detail",
                    "officialEventLinks": len(urls),
                    "alreadyPublishedUrls": len(seen),
                    "detailPagesChecked": 0, "datedGenreLeads": 0,
                    "possibleExisting": 0, "unavailable": 0,
                    "heldOrIrrelevant": 0, "publicationAllowed": False,
                }
                for url in selected:
                    try:
                        if not check_robots(url, robot_cache):
                            diag["unavailable"] += 1
                            continue
                        body, actual = fetch_page(url, timeout=10, cap=800_000)
                        if actual != url:
                            diag["unavailable"] += 1
                            continue
                        diag["detailPagesChecked"] += 1
                        try:
                            record = rockstore_adapter.detail_candidate(
                                body, url, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            diag["heldOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        remember(source, record)
                        count += 1
                        diag["datedGenreLeads"] += 1
                        diag["possibleExisting"] += int(
                            record["possibleExistingConcert"])
                    except Exception:
                        diag["unavailable"] += 1
                info["adapterDiagnostic"] = diag
            if source.get("adapter") == "bikini_official_details_review":
                urls = bikini_adapter.detail_urls(first, final, day.isoformat())
                limit = max(1, min(24, int(source.get("maxDetailPagesPerRun", 24))))
                head_count = min(8, len(urls), limit)
                selected = urls[:head_count]
                rest = urls[head_count:]
                if rest and len(selected) < limit:
                    slots = min(limit - len(selected), len(rest))
                    start = (day.toordinal() * slots) % len(rest)
                    selected.extend(rest[(start + i) % len(rest)]
                                    for i in range(slots))
                diagnostic = {
                    "method": "bounded_official_bikini_individual_detail",
                    "officialEventLinks": len(urls),
                    "detailPagesChecked": 0,
                    "datedReviewLeads": 0,
                    "possibleExisting": 0,
                    "blockedOrUnavailable": 0,
                    "rejectedOrIrrelevant": 0,
                    "publicationAllowed": False,
                }
                for url in selected:
                    try:
                        if not check_robots(url, robot_cache):
                            diagnostic["blockedOrUnavailable"] += 1
                            continue
                        body, actual = fetch_page(url, timeout=10, cap=850_000)
                        if actual != url:
                            diagnostic["blockedOrUnavailable"] += 1
                            continue
                        diagnostic["detailPagesChecked"] += 1
                        try:
                            record = bikini_adapter.detail_candidate(
                                body, url, source, day.isoformat())
                        except (TypeError, ValueError, KeyError):
                            diagnostic["rejectedOrIrrelevant"] += 1
                            continue
                        mark_match(record, known)
                        remember(source, record)
                        count += 1
                        diagnostic["datedReviewLeads"] += 1
                        diagnostic["possibleExisting"] += int(
                            record["possibleExistingConcert"])
                    except Exception:
                        diagnostic["blockedOrUnavailable"] += 1
                info["adapterDiagnostic"] = diagnostic
            if source.get("adapter") in (
                    "backstage_individual_details", "forum_individual_details"):
                kind = ("backstage" if source["adapter"] ==
                        "backstage_individual_details" else "forum")
                # Exact agenda serves only as a *link index*. One-by-one
                # first-party pages must prove year, genre, venue and title.
                # No year inferred from today's date or calendar position.
                candidates = club_pages.detail_urls(first, final, kind)
                limit = max(1,min(8,int(source.get("maxDetailPagesPerRun",6))))
                start_index = day.toordinal() % len(candidates) if candidates else 0
                inspect_urls = [
                    candidates[(start_index+i)%len(candidates)]
                    for i in range(min(limit,len(candidates)))
                ]
                diagnostics = {
                    "method":"rotating_official_individual_event_pages",
                    "eventLinksFound":len(candidates),
                    "detailPagesChecked":0,
                    "detailErrors":0,
                    "undatedOrNotMetal":0,
                    "datedGenreLeads":0,
                    "likelyExisting":0,
                    "publicationAllowed":False
                }
                # First 3 generic event-detail fetches may already be cached.
                cache = {page_url:html_text for html_text,page_url in pages}
                for url in inspect_urls:
                    try:
                        if not check_robots(url, robot_cache):
                            diagnostics["detailErrors"] += 1
                            continue
                        if url in cache:
                            content,redirected=cache[url],url
                        else:
                            content,redirected=fetch_page(url,timeout=10,cap=650_000)
                        if redirected != url:
                            diagnostics["detailErrors"] += 1
                            continue
                        diagnostics["detailPagesChecked"] += 1
                        try:
                            record=club_pages.detail_candidate(
                                content,url,source,day.isoformat(),kind)
                        except (ValueError,TypeError,KeyError):
                            diagnostics["undatedOrNotMetal"] += 1
                            continue
                        mark_match(record, known)
                        if record["possibleExistingConcert"]:
                            diagnostics["likelyExisting"] += 1
                        remember(source, record)
                        diagnostics["datedGenreLeads"] += 1
                        count += 1
                    except Exception:
                        diagnostics["detailErrors"] += 1
                info["adapterDiagnostic"] = diagnostics
            if source.get("adapter") in (
                    "maroquinerie_official_detail_review",
                    "boule_noire_official_detail_review"):
                # Exactly first-party individual gig details, never generic
                # cards, album release dates or an inferred event year.
                mod = (maroquinerie_adapter
                       if source["adapter"] == "maroquinerie_official_detail_review"
                       else boule_noire_adapter)
                urls=mod.detail_links(first,final)
                calendar_dates=(maroquinerie_adapter.verified_calendar_dates(first,final)
                    if source.get('adapter')=='maroquinerie_official_detail_review'
                    else {})
                limit=max(1,min(8,int(source.get("maxDetailPagesPerRun",8))))
                # Check imminent gigs first, rotate the rest to cover the
                # whole venue's rolling programme without scraping it all.
                head=min(3,len(urls),limit)
                selected=list(urls[:head])
                rest=urls[head:]
                if rest and len(selected)<limit:
                    n=limit-len(selected)
                    offset=(day.toordinal()*n)%len(rest)
                    selected.extend(rest[(offset+i)%len(rest)]
                                    for i in range(min(n,len(rest))))
                diag={"method":"first_party_event_detail_review_only",
                      "eventLinksFound":len(urls),"detailPagesChecked":0,
                      "datedReviewLeads":0,"undatedOrIrrelevant":0,
                      "unavailable":0,"publicationAllowed":False}
                for link in selected:
                    try:
                        if not check_robots(link,robot_cache):
                            diag["unavailable"]+=1
                            continue
                        body,redirected=fetch_page(link,timeout=10,cap=800_000)
                        if redirected!=link:
                            diag["unavailable"]+=1
                            continue
                        diag["detailPagesChecked"]+=1
                        try:
                            if source["adapter"]=="maroquinerie_official_detail_review":
                                row=mod.detail_candidate(
                                    body,link,source,day.isoformat(),
                                    calendar_proof=calendar_dates.get(link))
                            else:
                                row=mod.detail_candidate(
                                    body,link,source,day.isoformat())
                        except (ValueError,TypeError,KeyError):
                            diag["undatedOrIrrelevant"]+=1
                            continue
                        mark_match(row,known)
                        remember(source, row)
                        diag["datedReviewLeads"]+=1
                        count+=1
                    except Exception:
                        diag["unavailable"]+=1
                info["adapterDiagnostic"]=diag
            if source.get("adapter") == "trabendo_official_detail_review":
                priority,other=trabendo_adapter.categorized_detail_links(
                    first,final)
                limit=max(1,min(8,int(source.get("maxDetailPagesPerRun",6))))
                inspected=[]
                if priority:
                    # Always review two earliest relevant listings; rotate
                    # remaining metal/hardcore/punk first and all others last.
                    recent=min(2,limit,len(priority))
                    inspected.extend(priority[:recent])
                    pool=priority[recent:]
                    slots=min(4,limit-len(inspected),len(pool))
                    if slots:
                        offset=(day.toordinal()*slots)%len(pool)
                        inspected.extend(pool[(offset+i)%len(pool)]
                                         for i in range(slots))
                    slots=min(limit-len(inspected),len(other))
                    if slots:
                        offset=(day.toordinal()*slots)%len(other)
                        inspected.extend(other[(offset+i)%len(other)]
                                         for i in range(slots))
                else:
                    slots=min(limit,len(other))
                    offset=(day.toordinal()*slots)%len(other) if other else 0
                    inspected.extend(other[(offset+i)%len(other)]
                                     for i in range(slots))
                diag={"method":"read_only_first_party_details_with_genre_prioritization",
                      "eventLinksFound":len(priority)+len(other),
                      "categoryRelevantLinks":len(priority),
                      "selectedForReview":len(inspected),
                      "detailPagesChecked":0,"datedReviewLeads":0,
                      "rejectedOrUnavailable":0,
                      "blockedOrRobotsUnavailable":0,
                      "fetchErrors":0,"redirected":0,
                      "validationRejected":0,"validationReasons":{},
                      "publicationAllowed":False}
                # Static internal diagnostic labels only: never copy an
                # exception containing a remote URL or private credentials
                # into a report or GitHub summary.
                reason_labels={
                    "Untrusted concert URL":"url_invalid",
                    "Venue identity mismatch":"venue_mismatch",
                    "Concert incomplete":"empty_content",
                    "Official unique Trabendo event title absent":"headline_missing",
                    "Unexpected Trabendo event identity":"headline_unexpected",
                    "Cancellation or venue change requires human review":"cancellation_or_relocation",
                    "No single dated official event card with matching title and genre":
                        "date_title_or_genre_not_correlated",
                }
                for link in inspected:
                    try:
                        allowed=check_robots(link,robot_cache)
                    except Exception:
                        allowed=False
                    if not allowed:
                        diag["blockedOrRobotsUnavailable"]+=1
                        diag["rejectedOrUnavailable"]+=1
                        continue
                    try:
                        content,actual=fetch_page(link,timeout=11,cap=900000)
                    except Exception:
                        diag["fetchErrors"]+=1
                        diag["rejectedOrUnavailable"]+=1
                        continue
                    if actual!=link:
                        diag["redirected"]+=1
                        diag["rejectedOrUnavailable"]+=1
                        continue
                    diag["detailPagesChecked"]+=1
                    try:
                        row=trabendo_adapter.detail_candidate(
                            content,link,source,day.isoformat())
                    except (ValueError,TypeError,KeyError) as exc:
                        reason=reason_labels.get(str(exc),"other_validation")
                        diag["validationRejected"]+=1
                        diag["rejectedOrUnavailable"]+=1
                        counts=diag["validationReasons"]
                        counts[reason]=counts.get(reason,0)+1
                        continue
                    mark_match(row,known)
                    remember(source, row)
                    diag["datedReviewLeads"]+=1
                    count+=1
                info["adapterDiagnostic"]=diag
            if source.get("adapter") == "glazart_official_detail_review":
                # Page d'agenda = index de liens UNIQUEMENT. Les fiches
                # individuelles doivent confirmer une date cohérente avec
                # l'URL et le titre officiel de concert. Aucun contenu du
                # collecteur ne vaut approbation pour la carte publique.
                candidate_links=glazart_adapter.detail_links(first,final)
                limit=max(1,min(8,int(source.get("maxDetailPagesPerRun",7))))
                shift=(day.toordinal()*limit)%len(candidate_links) if candidate_links else 0
                inspected=[candidate_links[(shift+i)%len(candidate_links)]
                           for i in range(min(limit,len(candidate_links)))]
                diagnostics={"method":"rotating_first_party_event_details_read_only",
                             "eventLinksFound":len(candidate_links),
                             "detailPagesChecked":0,"detailErrors":0,
                             "undatedOrWrongPage":0,"datedReviewLeads":0,
                             "likelyExisting":0,"lineupHints":0,
                             "publicationAllowed":False}
                cache={page_url:html_text for html_text,page_url in pages}
                for link in inspected:
                    try:
                        if not check_robots(link,robot_cache):
                            diagnostics["detailErrors"]+=1
                            continue
                        if link in cache:
                            detail,redirected=cache[link],link
                        else:
                            detail,redirected=fetch_page(link,timeout=10,cap=650_000)
                        if redirected!=link:
                            diagnostics["detailErrors"]+=1
                            continue
                        diagnostics["detailPagesChecked"]+=1
                        try:
                            row=glazart_adapter.detail_candidate(
                                detail,link,source,day.isoformat())
                        except (ValueError,TypeError,KeyError):
                            diagnostics["undatedOrWrongPage"]+=1
                            continue
                        mark_match(row,known)
                        if row.get("possibleExistingConcert"):
                            diagnostics["likelyExisting"]+=1
                        if row.get("artistNamesToVerify"):
                            diagnostics["lineupHints"]+=1
                        remember(source, row)
                        diagnostics["datedReviewLeads"]+=1
                        count+=1
                    except Exception:
                        diagnostics["detailErrors"]+=1
                info["adapterDiagnostic"]=diagnostics
            if source.get("adapter") in (
                    "rockneat_official_listing_review",
                    "maisonbleue_official_listing_review"):
                # These venue calendars are first-party leads, not event
                # approvals. Rock n' Eat does not label the genre per event;
                # Maison Bleue has an explicit full year and genre badge.
                kind = ("rockneat" if source["adapter"] ==
                        "rockneat_official_listing_review" else "maisonbleue")
                parser = (regional_clubs.rockneat if kind == "rockneat"
                          else regional_clubs.maison_bleue)
                leads = parser(
                    first, final, source, day.isoformat(),
                    cap=min(25,max(1,int(source.get("maxListingLeadsPerRun",20)))))
                for record in leads:
                    mark_match(record, known)
                    remember(source, record)
                    count += 1
                info["adapterDiagnostic"] = {
                    "method":"official_first_party_list_read_only",
                    "venueType":kind, "leads":len(leads),
                    "genreUnconfirmed":sum(x["genreToConfirm"] for x in leads),
                    "publicationAllowed":False,
                }
            if source.get("adapter") == "la_malterie_ical":
                # La liste Drupal peut masquer les noms des artistes; ses fiches
                # individuelles, elles, donnent titre et date complète.
                # Ne jamais déduire le genre des seules descriptions du lieu.
                links = malterie_adapter.detail_urls(first, final, limit=24)
                limit = max(1, min(10, int(source.get("maxDetailPagesPerRun", 9))))
                start_index = (day.toordinal() * limit) % len(links) if links else 0
                chosen_links = [links[(start_index + i) % len(links)]
                                for i in range(min(limit, len(links)))]
                diagnostics = {"method": "individual_official_pages",
                               "eventLinksFound": len(links),
                               "detailPagesRead": 0, "detailErrors": 0,
                               "datedGenreLeads": 0, "icsProbed": 0}
                existing_pages = {url: body for body, url in pages}
                for link in chosen_links:
                    try:
                        if not check_robots(link, robot_cache):
                            diagnostics["detailErrors"] += 1
                            continue
                        if link in existing_pages:
                            detail_html, detail_url = existing_pages[link], link
                        else:
                            detail_html, detail_url = fetch_page(
                                link, timeout=9, cap=650_000)
                            if not same_host(detail_url, final):
                                diagnostics["detailErrors"] += 1
                                continue
                        diagnostics["detailPagesRead"] += 1
                        for record in malterie_adapter.list_fallback_candidates(
                                detail_html, detail_url, source, day.isoformat()):
                            mark_match(record, known)
                            remember(source, record)
                            diagnostics["datedGenreLeads"] += 1
                            count += 1
                    except Exception:
                        diagnostics["detailErrors"] += 1
                # Une page sans accès ou sans genre lisible ne devient pas
                # un événement. Les ICS individuels bloqués ne sont plus sondés
                # quotidiennement; ils sont conservés dans le module de test.
                info["adapterDiagnostic"] = diagnostics
            if source.get("adapter") == "jokers_pub_home_and_detail":
                rows = joker_adapter.listing_candidates(
                    first, final, source, day.isoformat())
                diagnostics = {"datedListings": len(rows),
                               "detailPagesChecked": 0,
                               "genreTagsFound": 0,
                               "detailErrors": 0,
                               "layout": joker_adapter.diagnose_layout(first)}
                # Rotation : le classement des événements ne dépend pas des
                # résultats de l'extracteur ou d'un tri par genre supposé.
                limit = min(max(1, int(source.get("maxDetailPagesPerRun", 7))),
                            10)
                start_pos = (day.toordinal() * limit) % len(rows) if rows else 0
                check_ids = {(start_pos + i) % len(rows)
                             for i in range(min(limit, len(rows)))}
                for i, record in enumerate(rows):
                    if i in check_ids:
                        url = record["sourceUrl"]
                        try:
                            if check_robots(url, robot_cache):
                                detail_html, redirected = fetch_page(
                                    url, timeout=9, cap=450_000)
                                if same_host(redirected, final):
                                    record = joker_adapter.with_details(
                                        record, detail_html)
                                    diagnostics["detailPagesChecked"] += 1
                                    if record.get("classification"):
                                        diagnostics["genreTagsFound"] += 1
                        except Exception:
                            diagnostics["detailErrors"] += 1
                    mark_match(record, known)
                    remember(source, record)
                    count += 1
                info["adapterDiagnostic"] = diagnostics
            if source.get("adapter") == "echo_system_official_detail":
                # Official agenda cards show day/month but not YEAR. Fetch a
                # small rotating set of detail pages and use ONLY their
                # full dated genre/venue evidence; no direct approvals.
                candidates = echo_system_adapter.official_links(first, final)
                limit = max(1, min(8, int(source.get("maxDetailPagesPerRun", 8))))
                position = (day.toordinal() * limit) % len(candidates) if candidates else 0
                inspect_urls = [candidates[(position + i) % len(candidates)]
                                for i in range(min(limit,len(candidates)))]
                diagnostics = {"method":"first_party_individual_event_details",
                               "eventLinksFound":len(candidates),
                               "detailPagesRead":0,"detailErrors":0,
                               "datedMetalPunkLeads":0,"alreadyLikelyPublished":0}
                cache = {url:body for body,url in pages}
                for link in inspect_urls:
                    try:
                        if not check_robots(link, robot_cache):
                            diagnostics["detailErrors"] += 1
                            continue
                        if link in cache:
                            detail, redirected = cache[link], link
                        else:
                            detail, redirected = fetch_page(
                                link, timeout=10, cap=600_000)
                        if not same_host(redirected, final):
                            diagnostics["detailErrors"] += 1
                            continue
                        diagnostics["detailPagesRead"] += 1
                        try:
                            record = echo_system_adapter.detail_candidate(
                                detail, link, source, day.isoformat())
                        except (ValueError, TypeError, KeyError):
                            continue
                        mark_match(record, known)
                        if record.get("possibleExistingConcert"):
                            diagnostics["alreadyLikelyPublished"] += 1
                        remember(source, record)
                        diagnostics["datedMetalPunkLeads"] += 1
                        count += 1
                    except Exception:
                        # A network/robots failure is a held lead, not a
                        # reason to change the public catalogue.
                        diagnostics["detailErrors"] += 1
                info["adapterDiagnostic"] = diagnostics
            if source.get("adapter") == "atabal_official_detail":
                # WordPress official /agenda/concerts/ event link index.
                # The slug and the detail must agree on the full date;
                # genre comes only from the individual event's official page.
                cards=atabal_adapter.cards(first)
                eligible=[x for x in cards if x["date"]>=day.isoformat()]
                limit=max(1,min(12,int(source.get("maxDetailPagesPerRun",12))))
                # Prioritize official upcoming punk/metal acts already found
                # in the national gap audit, then rotate other live pages.
                # Priority alone never makes a concert publishable.
                priority_terms=("anestesia","burning-heads","mairu",
                                "frankie","iguana-death","svinkels")
                high=[x for x in eligible if any(t in x["slug"] for t in priority_terms)]
                other=[x for x in eligible if x not in high]
                high.sort(key=lambda x:(x["date"],x["url"]))
                other.sort(key=lambda x:(x["date"],x["url"]))
                take=high[:min(4,limit)]
                rest=high[len(take):]+other
                if rest and len(take)<limit:
                    n=limit-len(take)
                    offset=(day.toordinal()*n)%len(rest)
                    take.extend(rest[(offset+i)%len(rest)]
                                for i in range(min(n,len(rest))))
                stats={"method":"bounded_official_atabal_detail_review",
                       "eventLinksFound":len(cards),"detailPagesRead":0,
                       "detailErrors":0,"datedGenreLeads":0,
                       "alreadyLikelyPublished":0,"publicationAllowed":False}
                cache={u:t for t,u in pages}
                for card in take:
                    url=card["url"]
                    try:
                        if not check_robots(url,robot_cache):
                            stats["detailErrors"]+=1
                            continue
                        if url in cache:
                            details,redirected=cache[url],url
                        else:
                            details,redirected=fetch_page(url,timeout=11,cap=1_000_000)
                        if redirected!=url:
                            stats["detailErrors"]+=1
                            continue
                        stats["detailPagesRead"]+=1
                        try:
                            item=atabal_adapter.candidate(details,url,card,source,
                                                          day.isoformat())
                        except (ValueError,KeyError,TypeError):
                            continue
                        mark_match(item,known)
                        stats["alreadyLikelyPublished"]+=int(
                            item["possibleExistingConcert"])
                        remember(source, item)
                        stats["datedGenreLeads"]+=1
                        count+=1
                    except Exception:
                        stats["detailErrors"]+=1
                info["adapterDiagnostic"]=stats
            if source.get("adapter") == "hydrophone_spip_review":
                # Official SPIP cards do NOT include year. Do not derive the
                # year from current time, chronology, site footer or URL.
                # The exact-event allowlist requires full date from an
                # independently checked ticket distributor record.
                cards=hydrophone_adapter.agenda_cards(first)
                eligible=[x for x in cards if not x["festivalContext"]
                          and not x["blocked"]]
                limit=max(1,min(9,int(source.get("maxDetailPagesPerRun",9))))
                known_year=[c for c in eligible if
                    c["url"] in hydrophone_adapter.YEAR_PROOFS]
                others=[c for c in eligible if c not in known_year]
                if others:
                    offset=day.toordinal()%len(others)
                    others=(others[offset:]+others[:offset])
                inspect=(known_year+others)[:limit]
                stats={"method":"spip_individual_page_plus_exact_ticket_year",
                    "agendaCards":len(cards),"festivalAndNonconcertFiltered":
                    len(cards)-len(eligible),"yearUnverifiedCards":
                    sum(x["url"] not in hydrophone_adapter.YEAR_PROOFS
                        for x in eligible),"detailPagesRead":0,
                    "detailErrors":0,"yearUnverifiedDetailLeads":0,
                    "datedGenreLeads":0,"alreadyLikelyPublished":0,
                    "publicationAllowed":False}
                cached={u:t for t,u in pages}
                for card in inspect:
                    url=card["url"]
                    try:
                        if not check_robots(url,robot_cache):
                            stats["detailErrors"]+=1
                            continue
                        if url in cached:
                            body,final_url=cached[url],url
                        else:
                            body,final_url=fetch_page(url,timeout=12,cap=750_000)
                        if not same_host(final_url,base):
                            stats["detailErrors"]+=1
                            continue
                        stats["detailPagesRead"]+=1
                        try:
                            proposal=hydrophone_adapter.candidate(
                                body,url,card,source,day.isoformat())
                        except (ValueError,KeyError,TypeError) as e:
                            if "year" in str(e).lower():
                                stats["yearUnverifiedDetailLeads"]+=1
                            continue
                        mark_match(proposal,known)
                        stats["alreadyLikelyPublished"]+=int(
                            proposal["possibleExistingConcert"])
                        remember(source, proposal)
                        stats["datedGenreLeads"]+=1
                        count+=1
                    except Exception:
                        stats["detailErrors"]+=1
                info["adapterDiagnostic"]=stats
            if source.get("adapter") == "carene_spip_official_detail":
                # SPIP /-agenda-.html is paginated in pages of 25: only the
                # exact individual venue page can substantiate subgenre,
                # physical room and headline. Festivals remain quarantined.
                all_cards=carene_adapter.agenda_cards(first)
                pages_checked=1
                page_errors=0
                for offset in (25,):
                    second=carene_adapter.BASE+"?debut_agenda="+str(offset)
                    try:
                        if not check_robots(second,robot_cache):
                            page_errors+=1
                            continue
                        body,final_url=fetch_page(second,timeout=12,cap=1_200_000)
                        if final_url!=second:
                            page_errors+=1
                            continue
                        pages_checked+=1
                        all_cards.extend(carene_adapter.agenda_cards(body))
                    except Exception:
                        page_errors+=1
                distinct={x["url"]:x for x in all_cards}
                eligible=[x for x in distinct.values() if
                          x["date"]>=day.isoformat() and not x["festivalContext"]
                          and not x["cancellationNotice"]]
                eligible.sort(key=lambda x:(x["date"],x["url"]))
                limit=max(1,min(9,int(source.get("maxDetailPagesPerRun",9))))
                first_choices=eligible[:min(3,limit)]
                rest=eligible[len(first_choices):]
                if rest:
                    n=limit-len(first_choices)
                    start=(day.toordinal()*max(1,n))%len(rest)
                    first_choices.extend(rest[(start+i)%len(rest)]
                                         for i in range(min(n,len(rest))))
                stats={"method":"bounded_official_spip_agenda_detail",
                       "agendaPagesRead":pages_checked,"agendaErrors":page_errors,
                       "datedLinks":len(distinct),"festivalAndCanceledFiltered":
                       sum(int(x["festivalContext"] or x["cancellationNotice"])
                           for x in distinct.values()),
                       "detailPagesRead":0,"detailErrors":0,
                       "datedGenreLeads":0,"alreadyLikelyPublished":0,
                       "publicationAllowed":False}
                cached={u:t for t,u in pages}
                for card in first_choices:
                    url=card["url"]
                    try:
                        if not check_robots(url,robot_cache):
                            stats["detailErrors"]+=1
                            continue
                        if url in cached:
                            event_html,final_url=cached[url],url
                        else:
                            event_html,final_url=fetch_page(url,timeout=12,
                                                          cap=1_000_000)
                        if final_url!=url:
                            stats["detailErrors"]+=1
                            continue
                        stats["detailPagesRead"]+=1
                        try:
                            proposal=carene_adapter.candidate(event_html,url,
                                     card,source,day.isoformat())
                        except (TypeError,ValueError,KeyError):
                            continue
                        mark_match(proposal,known)
                        stats["alreadyLikelyPublished"]+=int(
                            proposal["possibleExistingConcert"])
                        remember(source, proposal)
                        stats["datedGenreLeads"]+=1
                        count+=1
                    except Exception:
                        stats["detailErrors"]+=1
                info["adapterDiagnostic"]=stats
            if source.get("adapter") == "cave_poetes_first_party_detail":
                # The official WordPress agenda has "unevt" cards. Some
                # cards are at Salle Watremez, some cancelled and several
                # are NOT punk despite the broad "Rock / Metal / Punk" label.
                cards=cave_poetes_adapter.cards(first)
                eligible=[x for x in cards if x["date"]>=day.isoformat()]
                limit=max(1,min(10,int(source.get("maxDetailPagesPerRun",9))))
                # Check near dates first, rotate the rest by local date to
                # reach small indie shows too without an unbounded crawl.
                eligible.sort(key=lambda x:(x["date"],x["url"]))
                lead=eligible[:min(2,limit)]
                rest=eligible[len(lead):]
                if rest:
                    slots=limit-len(lead)
                    offset=(day.toordinal()*max(1,slots))%len(rest)
                    lead.extend(rest[(offset+i)%len(rest)]
                                for i in range(min(slots,len(rest))))
                stats={"method":"official_cave_individual_detail_review",
                       "eventLinksFound":len(cards),
                       "detailPagesRead":0,"detailErrors":0,
                       "datedGenreLeads":0,"possibleExisting":0,
                       "publicationAllowed":False}
                cached={u:t for t,u in pages}
                for card in lead:
                    url=card["url"]
                    try:
                        if not check_robots(url,robot_cache):
                            stats["detailErrors"]+=1
                            continue
                        if url in cached:
                            detail,final_url=cached[url],url
                        else:
                            detail,final_url=fetch_page(url,timeout=11,cap=850_000)
                        if final_url!=url:
                            stats["detailErrors"]+=1
                            continue
                        stats["detailPagesRead"]+=1
                        try:
                            row=cave_poetes_adapter.candidate(
                                detail,url,card,source,day.isoformat())
                        except (ValueError,TypeError,KeyError):
                            continue
                        mark_match(row,known)
                        stats["possibleExisting"]+=int(row["possibleExistingConcert"])
                        remember(source, row)
                        stats["datedGenreLeads"]+=1
                        count+=1
                    except Exception:
                        stats["detailErrors"]+=1
                info["adapterDiagnostic"]=stats
            if source.get("adapter") == "rocher_palmer_official_detail":
                # Official Drupal agenda is paginated and contains workshops,
                # out-of-town events and unrelated genres. Each lead requires
                # matching date+headline+venue+genre on an individual page.
                # Bounded daily rotating pagination, strict robots and URLs.
                limit=max(1,min(8,int(source.get("maxDetailPagesPerRun",8))))
                max_pages=max(1,min(5,int(source.get("maxAgendaPagesPerRun",3))))
                cards=rocher_palmer_adapter.agenda_cards(first,final)
                pages_read=1
                unavailable=0
                extra_pages=list(range(1,max(2,int(source.get("agendaPageRotationMax",5)))))
                offset=day.toordinal()%len(extra_pages)
                for i in range(min(max_pages-1,len(extra_pages))):
                    number=extra_pages[(offset+i)%len(extra_pages)]
                    url=rocher_palmer_adapter.AGENDA+"?page="+str(number)
                    try:
                        if not check_robots(url,robot_cache):
                            unavailable+=1
                            continue
                        html_page,redirected=fetch_page(url,timeout=12,cap=1_500_000)
                        if redirected!=url:
                            unavailable+=1
                            continue
                        pages_read+=1
                        cards.extend(rocher_palmer_adapter.agenda_cards(
                            html_page,rocher_palmer_adapter.AGENDA))
                    except Exception:
                        unavailable+=1
                # Keep a stable single page per event; the rotation gives
                # later months coverage without harvesting all pages.
                all_cards=list({x["url"]:x for x in cards}.values())
                active=[x for x in all_cards if x["date"]>=day.isoformat()
                        and rocher_palmer_adapter.card_priority(x)>=0]
                priority=[x for x in active
                          if rocher_palmer_adapter.card_priority(x)>0]
                other=[x for x in active
                       if rocher_palmer_adapter.card_priority(x)==0]
                priority.sort(key=lambda x:(x["date"],x["url"]))
                other.sort(key=lambda x:(x["date"],x["url"]))
                # First two explicitly promising listings, then rotate both
                # promising and genre-unknown listings to avoid starvation.
                selected=priority[:min(2,limit)]
                remaining=priority[min(2,limit):]
                pool=remaining+other
                if pool and len(selected)<limit:
                    n=limit-len(selected)
                    start=(day.toordinal()*n)%len(pool)
                    selected.extend(pool[(start+i)%len(pool)]
                                    for i in range(min(n,len(pool))))
                diagnostics={"method":"bounded_official_agenda_individual_detail",
                             "agendaPagesRead":pages_read,
                             "agendaErrors":unavailable,
                             "eventLinksFound":len(all_cards),
                             "detailPagesRead":0,"detailErrors":0,
                             "datedGenreLeads":0,"alreadyLikelyPublished":0,
                             "publicationAllowed":False}
                cache={url:html_text for html_text,url in pages}
                for card in selected:
                    url=card["url"]
                    try:
                        if not check_robots(url,robot_cache):
                            diagnostics["detailErrors"]+=1
                            continue
                        if url in cache:
                            body,actual=cache[url],url
                        else:
                            body,actual=fetch_page(url,timeout=11,cap=1_000_000)
                        if actual!=url:
                            diagnostics["detailErrors"]+=1
                            continue
                        diagnostics["detailPagesRead"]+=1
                        try:
                            record=rocher_palmer_adapter.detail_candidate(
                                body,url,card,source,day.isoformat())
                        except (TypeError,ValueError,KeyError):
                            continue
                        mark_match(record,known)
                        diagnostics["alreadyLikelyPublished"]+=int(
                            record["possibleExistingConcert"])
                        remember(source, record)
                        diagnostics["datedGenreLeads"]+=1
                        count+=1
                    except Exception:
                        diagnostics["detailErrors"]+=1
                info["adapterDiagnostic"]=diagnostics
            if source.get("adapter") == "brin_de_zinc_billetweb_review":
                # Le programme public WordPress de la salle est peu extractible.
                # Sa billetterie liée est une source SECONDAIRE, jamais preuve
                # d'approbation. Un domaine ou robots refusé = 0 piste.
                ticket_url = source.get("ticketingUrl")
                diagnostics = {"method": "secondary_ticketing_read_only",
                               "status": "source_unavailable",
                               "datedMetalPunkLeads": 0}
                if ticket_url == brin_de_zinc_adapter.TICKETING:
                    try:
                        if not check_robots(ticket_url, robot_cache):
                            diagnostics["status"] = "blocked_by_robots"
                        else:
                            ticket_html, redirected = fetch_page(
                                ticket_url, timeout=11, cap=1_800_000)
                            leads = brin_de_zinc_adapter.candidates(
                                ticket_html, redirected, source, day.isoformat())
                            diagnostics["status"] = "readable"
                            for record in leads:
                                mark_match(record, known)
                                remember(source, record)
                                count += 1
                            diagnostics["datedMetalPunkLeads"] = len(leads)
                    except (ValueError, TimeoutError, OSError, urllib.error.URLError):
                        diagnostics["status"] = "source_unavailable_or_layout_changed"
                else:
                    diagnostics["status"] = "ticketing_url_not_allowlisted"
                info["adapterDiagnostic"] = diagnostics
            if source.get("adapter") == "le_rex":
                for record in venue_adapters.rex_candidates(first, final, source, day.isoformat()):
                    mark_match(record, known)
                    remember(source, record)
                    count += 1
            if source.get("adapter") == "le_molotov":
                for record in molotov_adapter.molotov_candidates(
                        first, final, source, day.isoformat()):
                    mark_match(record, known)
                    remember(source, record)
                    count += 1
            if source.get("adapter") == "le_ferrailleur":
                info["adapterDiagnostic"] = ferrailleur_adapter.diagnose_markup(first)
                for record in ferrailleur_adapter.extract_ferrailleur(
                        first, final, source, day.isoformat()):
                    mark_match(record, known)
                    remember(source, record)
                    count += 1
            # Existing individually fetched pages may have a complete
            # visible first-party event bill but no usable MusicEvent JSON-LD.
            # Reuse the SAME bounded network reads and separately reviewed
            # venue/host contract. These remain private discovery leads only:
            # no new verifier, publisher authority, or live write is granted.
            html_bill_detected = 0
            for body, url in ([] if source.get("adapter") in (
                              "antipode_official_detail_review",
                              "bonjour_minuit_official_detail_review",
                              "echonova_official_detail_review") else pages):
                # A scoped, visible event header can complete a title-only
                # lead, but never replace typed performer evidence or create
                # an independent proof. Preserve legacy discovery on mismatch.
                events = (list(read_ld(body)) if bataclan_source
                          and bataclan_detail_review.detail_url(url) else read_ld(body))
                for event in events:
                    candidate = venue_candidate(event, source, url, known, day.isoformat())
                    if candidate:
                        if isinstance(events, list) and len(events) == 1:
                            enriched = bataclan_detail_review.enrich(
                                candidate, body, url, source, event, day)
                            if enriched is not None:
                                candidate = mark_match(enriched, known)
                                html_bill_detected += 1
                        remember(source, candidate)
                        count += 1
                if source.get("detailProfile") == mapado_adapter.PROFILE:
                    mapado_candidate = mapado_adapter.candidate(body, url, source, day)
                    if mapado_candidate and not any(
                            r.get("sourcePage") == url or r.get("sourceUrl") == url
                            for r in collected.values()):
                        mark_match(mapado_candidate, known)
                        remember(source, mapado_candidate)
                        html_bill_detected += 1
                        count += 1
                # Read only pages already obtained by the ordinary scanner.
                # A scoped Drupal detail is a discovery lead, not a verifier.
                drupal_candidate = drupal_session_detail_review.candidate(body, url, source, day)
                if drupal_candidate and not any(
                        r.get("sourcePage") == url or r.get("sourceUrl") == url
                        for r in collected.values()):
                    mark_match(drupal_candidate, known)
                    remember(source, drupal_candidate)
                    html_bill_detected += 1
                    count += 1
                import generic_visible_bill
                html_candidate = generic_visible_bill.extract_candidate(
                    body, url, source, day, known)
                if (html_candidate is not None and
                        html_candidate["candidateId"] not in collected):
                    remember(source, html_candidate)
                    html_bill_detected += 1
                    count += 1
            if machine_source:
                machine_by_url = {row["sourceUrl"]: row for row in machine_rows}
                for body, url in pages[1:]:
                    detail = machine_moulin_rouge_review.detail_candidate(
                        body, url, source, day)
                    if detail is not None:
                        key = detail["sourceUrl"]
                        machine_by_url[key] = machine_moulin_rouge_review.reconcile(
                            machine_by_url.get(key), detail)
                # If a future layout also exposes a valid structured lead,
                # retain the existing route rather than creating duplicate IDs.
                existing_urls = {
                    machine_moulin_rouge_review.detail_url(row.get(field))
                    for row in collected.values() for field in ("sourceUrl", "sourcePage")
                }
                detailed = 0
                for url, row in machine_by_url.items():
                    if url in existing_urls:
                        continue
                    mark_match(row, known)
                    remember(source, row)
                    count += 1
                    if row["officialDetailFound"]:
                        html_bill_detected += 1
                        detailed += 1
                info["machineIndexLeads"] = len(machine_rows)
                info["machineDetailLeads"] = detailed
            # Flux officiels déclarés dans le HTML : un maximum de deux liens de chaque type.
            # Jamais de publication : chaque événement ICS et chaque actualité RSS sont des pistes.
            feed_stats = {"ics": 0, "rss": 0, "feedErrors": []}
            rss_leads = []
            all_links = feeds.feed_links(first, final, same_host)
            preferred_ics = source.get("preferred_ics_url")
            # Un flux officiel 'concerts uniquement' prévaut sur l'agenda général,
            # mais il n'atteste PAS que tous les événements sont du métal.
            if (preferred_ics and preferred_ics.startswith("https://") and
                    same_host(preferred_ics, final)):
                all_links["ics"] = [preferred_ics]
            for kind in ("ics", "rss"):
                for feed_url in all_links[kind]:
                    try:
                        if not check_robots(feed_url, robot_cache):
                            continue
                        feed_text, feed_final = fetch_page(feed_url, timeout=10, cap=2_000_000, observation_kind="feed")
                        if not same_host(feed_final, base):
                            continue
                        if kind == "ics":
                            candidates = feeds.ics_candidates(feed_text, source, feed_final, day.isoformat())
                        else:
                            candidates = feeds.rss_candidates(feed_text, source, feed_final)
                        for candidate in candidates:
                            if kind == "ics":
                                mark_match(candidate, known)
                            else:
                                rss_leads.append(candidate)
                            remember(source, candidate)
                        feed_stats[kind] += len(candidates)
                    except Exception as feed_error:
                        feed_stats["feedErrors"].append({
                            "type": kind, "errorType": type(feed_error).__name__
                        })
            # Keep undated RSS announcements archived, and defer their official
            # detail pages to the fair global source rotation AFTER all venues
            # have been scanned. RSS pubDate is never used as event date.
            rss_detail = {"attempted": 0, "dated": 0, "held": 0}
            info.update({"pagesChecked": len(pages), "candidatesDetected": count,
                         # Aggregates only: no concert names/URLs in public
                         # workflow logs or per-venue private metrics.
                         "eventDetailLinksFound": len(links),
                         "eventDetailPagesFetched": max(len(pages) - 1, 0),
                         "htmlVisibleBillLeads": html_bill_detected,
                         "feeds": feed_stats, "rssStructured": rss_detail})
            if rss_leads:
                rss_probe_queue.append((source, base, rss_leads, rss_detail))
        except Exception as err:
            info["error"] = type(err).__name__ + ": " + str(err)[:130]
        report.append(info)
    # Up to twelve HTTP detail probes per cycle, distributed fairly over ALL
    # discovered official feeds. No extra network calls versus the former cap.
    for source, base, stats, lead in official_rss_jsonld_bridge.select_venue_probes(
            rss_probe_queue, day, scan_slot, limit=12, per_venue=2):
        active_cost = cost_by_source[id(source)]
        active_base = base
        deferred_rss = True
        stats["attempted"] += 1
        try:
            link = lead["sourceUrl"]
            if not check_robots(link, robot_cache):
                stats["held"] += 1
                continue
            body, actual = fetch_page(link, timeout=10, cap=900_000)
            record = official_rss_jsonld_bridge.candidate_from_event_page(
                lead, body, actual, source, known, day,
                read_ld=read_ld, venue_candidate=venue_candidate, norm=norm,
                allow_generic_event=True)
            if record is None:
                stats["held"] += 1
                continue
            remember(source, record)
            stats["dated"] += 1
        except Exception:
            stats["held"] += 1
    return list(collected.values())


def scan_ticketmaster(key, known, day, report, max_pages=2, *, editorial_names=()):
    """Bounded rolling API audit; never request all genres in one daily burst.

    The observed Discovery API returned zero French classified events with
    date filters, but a valid unfiltered FR diagnostic showed 32 listings.
    Include ONLY explicitly metal/punk classified future French events from
    that index, with source status requiring independent confirmation.
    """
    if not key:
        report.append({"status":"not_configured","message":"Secret TICKETMASTER_API_KEY absent"})
        return []
    found={}
    horizon=day+dt.timedelta(days=240)
    classes=CATEGORIES
    keywords=("metal","metalcore","hardcore","punk","thrash","doom")
    plan=[
        ("classification",classes[day.toordinal()%len(classes)],True),
        ("keyword",keywords[day.toordinal()%len(keywords)],True),
        ("fr_unfiltered_genre_audit","",True),
    ]
    # Bounded additional artist-name queries, using exactly the same API,
    # pacing, 429 handling and candidate/publication controls.
    plan.extend(("editorial_artist", name, True) for name in editorial_names[:6])
    rate_limited=False
    for kind, term, collect in plan:
        if rate_limited:
            break
        pages=min(max(1,int(max_pages)),2) if kind not in ("fr_unfiltered_genre_audit", "editorial_artist") else 1
        for page in range(pages):
            params={"apikey":key,"countryCode":"FR",
                    "size":"100","page":str(page)}
            if kind!="fr_unfiltered_genre_audit":
                params["startDateTime"]=day.isoformat()+"T00:00:00Z"
                params["endDateTime"]=horizon.isoformat()+"T23:59:59Z"
            if kind=="classification":
                params["classificationName"]=term
            elif kind in ("keyword", "editorial_artist"):
                params["keyword"]=term
            url=TICKETMASTER+"?"+urllib.parse.urlencode(params)
            try:
                # Pace even empty responses. Existing loop only slept on
                # subsequent pages and could hit HTTP 429 during bursts.
                time.sleep(0.45)
                raw,_=download(url,timeout=15,cap=4_000_000)
                response=json.loads(raw)
                if not isinstance(response,dict) or response.get("fault"):
                    report.append({"queryKind":kind,"term":term,"page":page,
                                   "error":"api_fault"})
                    break
            except urllib.error.HTTPError as exc:
                report.append({"queryKind":kind,"term":term,"page":page,
                               "error":"HTTP "+str(exc.code)})
                if exc.code==429:
                    rate_limited=True
                break
            except Exception as exc:
                # Never print exception strings containing API URLs/keys.
                report.append({"queryKind":kind,"term":term,"page":page,
                               "errorType":type(exc).__name__})
                break
            events=((response.get("_embedded") or {}).get("events") or [])
            if not isinstance(events,list):
                report.append({"queryKind":kind,"term":term,"page":page,
                               "error":"invalid_events"})
                break
            accepted=0
            for evt in events:
                if not isinstance(evt,dict):
                    continue
                candidate=ticketmaster_candidate(evt,known,day.isoformat())
                if candidate is None:
                    continue
                if kind=="editorial_artist":
                    from automation.concerts.festival_music_encyclopedia import name_key
                    # A keyword hit alone is not attributable to the band.
                    attractions = (evt.get("_embedded") or {}).get("attractions") or []
                    if not any(isinstance(a, dict) and name_key(a.get("name")) == name_key(term)
                               for a in attractions):
                        continue
                if kind=="fr_unfiltered_genre_audit":
                    # No date/keyword search relevance: require an explicit
                    # genre from the event's classification, never infer one
                    # from a room name or a music keyword.
                    categories=" ".join(
                        str((entry.get(field) or {}).get("name",""))
                        for entry in evt.get("classifications",[])
                        if isinstance(entry,dict)
                        for field in ("genre","subGenre"))
                    if not GENRE.search(categories):
                        continue
                found[candidate["candidateId"]]=candidate
                accepted+=1
            page_info=response.get("page") or {}
            report.append({"queryKind":kind,"term":term,"page":page,
                           "received":len(events),
                           "genreDatedLeads":accepted,
                           "totalElements":page_info.get("totalElements"),
                           "diagnosticOnly":False})
            if len(events)<100 or (
                page_info.get("totalPages") and
                page+1>=int(page_info["totalPages"])
            ):
                break
    return list(found.values())


def scan_partner_ics(sources, known, day, report):
    """Flux publics de tiers : pistes uniquement, JAMAIS vérification officielle."""
    collected = {}
    robots_cache = {}
    if sources.get("schema") != "grossesondes.concert.partner-calendar.v1":
        raise ValueError("Registre des flux tiers invalide")
    for source in sources.get("feeds", [])[:10]:
        entry = {"source": source.get("id"), "kind": "third_party_public_ical"}
        url = source["url"]
        try:
            if not robots_allow(url, robots_cache):
                raise RuntimeError("robots.txt indisponible ou accès non autorisé")
            body, final = download(url, timeout=18, cap=2_000_000)
            if not same_host(final, url):
                raise RuntimeError("redirection hors domaine")
            records = partner_calendars.partner_ics_candidates(body, source, day.isoformat())
            for record in records:
                mark_match(record, known)
                collected[record["candidateId"]] = record
            entry["entries"] = len(records)
            entry["status"] = "leads_unverified"
        except Exception as exc:
            entry["error"] = type(exc).__name__
            entry["entries"] = 0
        report.append(entry)
    return list(collected.values())


def candidate_sort_key(candidate):
    return (candidate.get("date") or "9999-12-31",
            candidate.get("city") or "", candidate.get("name") or "")


def select_short_cadence_origins(metrics, source_file, now, limit=1):
    """Select at most two previously measured P1 origins, not arbitrary URLs."""
    if type(limit) is not int or limit not in (1, 2):
        raise ValueError("Invalid short cadence selection size")
    try:
        if metrics.get("schema") != "grossesondes.concert.intake.metrics.v1":
            return []
        generated = dt.datetime.fromisoformat(metrics["generatedAt"])
        age = (now - generated).total_seconds()
        if not 0 <= age <= 86400:
            return []
        observation = metrics["robotsPolicyObservation"]
        if (observation.get("status") != "observed"
                or observation.get("cadenceDurationStatus") != "observed"):
            return []
        durations = observation["cadenceSecondsByOriginDigest"]
        differences = observation["differencesByOriginDigest"]
        if (not isinstance(durations, dict) or not isinstance(differences, dict)
                or len(durations) > 128 or len(differences) > 128):
            return []
        candidates = []
        for source in source_file["venues"]:
            if source.get("priority") != "P1":
                continue
            url = urllib.parse.urlsplit(source["url"])
            root = url.scheme + "://" + url.netloc
            if (url.scheme != "https" or not url.hostname or url.username
                    or url.password or url.port not in (None, 443)
                    or excluded_source(root)):
                continue
            digest = hashlib.sha256(root.encode("utf-8")).hexdigest()
            interval = durations.get(digest)
            row = differences.get(digest, {})
            if type(interval) is not int or not 1 <= interval <= 3 or not isinstance(row, dict):
                continue
            checks = row.get("legacyAllowedCommonDeferred")
            if (type(checks) is not int or not 1 <= checks <= 100000
                    or set(row) != {"legacyAllowedCommonDeferred"}):
                continue
            candidates.append((checks * interval, interval, digest, root))
        selected, seen = [], set()
        for _, _, _, root in sorted(candidates):
            key = origin(root)
            if key is not None and key not in seen:
                selected.append(root)
                seen.add(key)
            if len(selected) == limit:
                break
        return selected
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return []



def select_short_cadence_origin(metrics, source_file, now):
    """Backward-compatible single-origin selection."""
    roots = select_short_cadence_origins(metrics, source_file, now)
    return roots[0] if roots else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--detail-history", type=Path)
    parser.add_argument("--editorial-archive-repo", type=Path)
    pilot_args = parser.add_mutually_exclusive_group()
    pilot_args.add_argument("--short-cadence-origin", help="Opt-in single HTTPS origin, spacing 1..3 seconds only")
    pilot_args.add_argument("--short-cadence-from-metrics", type=Path,
                            help="Opt-in selection from recent private duration metrics")
    parser.add_argument("--short-cadence-max-origins", type=int, choices=(1, 2),
                        default=1, help="Maximum selected origins from metrics only")
    args = parser.parse_args()
    dest = Path(args.output)
    dest.mkdir(parents=True, exist_ok=True)
    day = today_fr()
    try:
        catalog = json_url(CATALOG)
        if catalog.get("schemaVersion") != 1 or not isinstance(catalog.get("events"), list):
            raise ValueError("Schéma concerts inattendu")
        festivals = json_url(FESTIVALS)
        if not isinstance(festivals, (dict, list)):
            raise ValueError("Catalogue festivals invalide")
        source_file = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
        partner_sources = json.loads((ROOT / "partner-calendars.json").read_text(encoding="utf-8"))
        known = make_known_keys(catalog)
    except Exception as err:
        print("ÉCHEC FERMÉ : référence publique indisponible/invalide : " + type(err).__name__, file=sys.stderr)
        sys.exit(2)
    venues_checks, ticket_checks = [], []
    scan_slot = scan_slot_for_hour(
        dt.datetime.now(ZoneInfo("Europe/Paris")).hour)
    editorial_names = []
    editorial_status = "not_requested"
    if args.editorial_archive_repo:
        # Only the public committed, validated festival archives are used for
        # outbound queries. Manual profiles and private observations stay local.
        sys.path.insert(0, str(ROOT.parents[1]))
        try:
            from wikidata_music_cycle import committed_seed_archive
            from automation.concerts.music_editorial_profiles import search_names, rotating_names
            editorial_names = search_names(committed_seed_archive(args.editorial_archive_repo), day)
            editorial_status = "ready"
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            editorial_status = "unavailable"
    detail_history = load_detail_history(args.detail_history)
    pilot_origins = [args.short_cadence_origin] if args.short_cadence_origin else []
    pilot_requested = bool(pilot_origins or args.short_cadence_from_metrics is not None)
    if args.short_cadence_from_metrics is not None:
        try:
            with args.short_cadence_from_metrics.open("rb") as stream:
                raw_metrics = stream.read(4_000_001)
            if len(raw_metrics) <= 4_000_000:
                pilot_origins = select_short_cadence_origins(
                    json.loads(raw_metrics), source_file, dt.datetime.now(dt.timezone.utc),
                    limit=args.short_cadence_max_origins)
        except (OSError, ValueError, UnicodeError):
            pilot_origins = []
    cadence = ShortCadenceGroup(pilot_origins) if pilot_origins else None
    robots_observation = RobotsObservationCache(cadence=cadence)
    # Registry cities are hints only: independent verification still required.
    venue_identity_hints = list(catalog.get("venues", []))
    try:
        venue_identity_hints.extend(json.loads((ROOT / "venues-national.json").read_text(encoding="utf-8"))["venues"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    origin_tracker = adaptive_candidate_origins.Tracker()
    venue_started = time.monotonic()
    venue_candidates = scan_venues(
        source_file, known, day, venues_checks, scan_slot=scan_slot,
        artist_names=[a.get("name") for a in catalog.get("artists", [])
                      if isinstance(a, dict)] + editorial_names,
        published_artists_by_venue=published_venue_artist_hints(catalog, day),
        detail_history=detail_history, robots_observation=robots_observation,
        venue_identity_hints=venue_identity_hints, origin_tracker=origin_tracker)
    venue_elapsed = round(time.monotonic() - venue_started, 3)
    pilot_report = {"status": "not_requested"}
    if pilot_requested:
        pilot_report = {"status": "no_eligible_origin"}
    if cadence is not None:
        pilot_report = {"status": "observed", **cadence.summary()}
    partner_checks = []
    partner_candidates = scan_partner_ics(partner_sources, known, day, partner_checks)
    focused = rotating_names(editorial_names, day, scan_slot) if editorial_names else []
    api_candidates = scan_ticketmaster(os.environ.get("TICKETMASTER_API_KEY", "").strip(), known, day, ticket_checks,
                                      editorial_names=focused) if focused else scan_ticketmaster(
                                          os.environ.get("TICKETMASTER_API_KEY", "").strip(), known, day, ticket_checks)
    # Separate bounded probes for exact known small venues (not scraped tickets).
    # Ticketmaster venueId is discovered from their public API, NEVER guessed.
    scoped_checks = []
    scoped_candidates = []
    key = os.environ.get("TICKETMASTER_API_KEY", "").strip()
    try:
        probe_config = json.loads((ROOT / "ticketmaster-venues.json").read_text(encoding="utf-8"))
        def api_json(url):
            time.sleep(0.45)
            content, _ = download(url, timeout=16, cap=3_000_000)
            return json.loads(content)
        scoped_candidates, scoped_checks = ticketmaster_venue_probes.probe(
            probe_config, catalog, key, day, api_json,
            ticketmaster_candidate, known)
    except Exception as exc:
        # Never interpolate URL or exception string: URLs carry API secrets.
        scoped_checks = [{"status": "probe_unavailable", "errorType": type(exc).__name__}]
    api_ids = {x["candidateId"] for x in api_candidates}
    api_candidates.extend(x for x in scoped_candidates if x["candidateId"] not in api_ids)
    # Les flux RSS sont des pistes SANS date de concert : tri après les vrais événements.
    candidates = sorted(venue_candidates + partner_candidates + api_candidates, key=candidate_sort_key)
    classified, shortlist, triage_counts = triage.classify(candidates, catalog)
    review = {
        "schema": "grossesondes.concert.discovery.v1",
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "catalogue": {"url": CATALOG, "edition": catalog.get("edition"), "events": len(catalog["events"])},
        "festivalsReferenceRead": True,
        "publicationAllowed": False, "automaticPublication": False,
        "scanSlot": scan_slot,
        "venueChecks": venues_checks, "partnerChecks": partner_checks, "ticketmasterChecks": ticket_checks,
        "venueCandidateOrigins": origin_tracker.export(classified, partner_candidates + api_candidates, venues_checks),
        "robotsPolicyObservation": robots_observation.summary(),
        "shortCadencePilot": pilot_report,
        "venueScanElapsedSeconds": venue_elapsed,
        "ticketmasterVenueProbes": scoped_checks,
        "editorialArtistResearch": {"status": editorial_status, "eligibleNames": len(editorial_names),
                                    "selectedNames": len(focused)},
        "counts": {"venueCandidates": len(venue_candidates), "partnerCalendarLeads": len(partner_candidates), "ticketmasterCandidates": len(api_candidates),
                   "datedIcsEntriesUnverified": sum(x.get("source") == "agenda_ics" for x in candidates),
                   "icsCancellationNotices": sum(x.get("source") == "ics_cancellation_notice" for x in candidates),
                   "rssUndatedAnnouncements": sum(x.get("source") == "actualite_rss_non_datee" for x in candidates),
                   "structuredEventLeads": sum(x.get("source") == "agenda_officiel_structuré" for x in candidates),
                   "officialOffsiteVenueLeads": sum(
                       x.get("source") == "agenda_officiel_lieu_a_verifier"
                       for x in classified),
                   "offsiteLeadsAwaitingDetailPage": sum(
                       x.get("individualOfficialDetailMissing") is True
                       for x in classified),
                   "newVenueDiscoveryLeads": sum(
                       x.get("newVenueToReview") is True for x in classified),
                   "possibleExistingConcerts": sum(x.get("possibleExistingConcert", False) for x in classified),
                   "requiresHumanOrIndependentVerification": len(candidates),
                   "officiallyConfirmedNewMetalConcerts": 0},
        "triageCounts": triage_counts,
        "shortlistReviewCount": len(shortlist),
        # Never truncate candidates: private intake_archive verifies that triageCounts
        # exactly matches the archived list, and missing rows cannot be recovered
        # reliably during a later scan of rotating venue cohorts.
        "candidates": classified,
        "notes": ["Aucun candidat n'est publiable sans confirmation indépendante de date, genre, artistes, salle, et contrôle de festival.",
                  "Les salles P2 sont contrôlées par rotation. Une salle sans données structurées nécessite un collecteur adapté.",
                  "Le résultat ne modifie ni les catalogues ni GitHub Pages ni le WebFTP."],
    }
    (dest / "candidates.json").write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dest / "shortlist.json").write_text(json.dumps({
        "schema": "grossesondes.concert.shortlist.v1",
        "generatedAt": review["generatedAt"],
        "count": len(shortlist), "publicationAllowed": False,
        "notes": [
            "Chaque ligne reste à revérifier auprès de sa salle et de la source originale.",
            "Les doublons et annulations sont des alertes, pas des concerts à ajouter.",
            "Le filtre de genre ne classe aucun événement comme confirmé automatiquement."
        ],
        "candidates": shortlist
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = [
        "# Veille concerts — " + day.isoformat(),
        "",
        "Catalogue public de comparaison : " + str(len(catalog["events"])) + " événements.",
        "Salles inspectées : " + str(len(venues_checks)) + ".",
        "Pistes de salles (NON des concerts validés) : " + str(len(venue_candidates)) + ".",
        "Entrées ICS à confirmer : " + str(review["counts"]["datedIcsEntriesUnverified"]) + ".",
        "Pistes calendrier tiers à recouper (Secret Place) : " + str(len(partner_candidates)) + ".",
        "Alertes annulation ICS : " + str(review["counts"]["icsCancellationNotices"]) + ".",
        "Annonces RSS SANS date de concert : " + str(review["counts"]["rssUndatedAnnouncements"]) + ".",
        "Événements structurés à vérifier : " + str(review["counts"]["structuredEventLeads"]) + ".",
        "Nouveaux lieux possibles, en quarantaine privée : "
        + str(review["counts"]["newVenueDiscoveryLeads"]) + ".",
        "Concerts officiellement annoncés dans un lieu distinct de la source : "
        + str(review["counts"]["officialOffsiteVenueLeads"]) + ".",
        "Concerts dans des lieux distincts sans fiche individuelle : "
        + str(review["counts"]["offsiteLeadsAwaitingDetailPage"]) + ".",
        "Classement des pistes (aucune confirmation automatique) :",
        *["  - " + bucket + " : " + str(total) for bucket, total in sorted(triage_counts.items())],
        "À examiner en priorité : " + str(len(shortlist)) + " (annulations, doublons, genre ou festival).",
        "Nouveaux concerts métal confirmés automatiquement : 0.",
        "Candidats Ticketmaster : " + str(len(api_candidates)) + ".",
        "Sondes Ticketmaster par salle : " + str(len(scoped_checks)) +
        ", salles trouvées avec identité exacte : " + str(sum(x.get("matchedVenueCount") == 1 for x in scoped_checks)) + ".",
        "Déjà probablement présents : " + str(review["counts"]["possibleExistingConcerts"]) + ".",
        "Publication : **interdite**.",
        "",
        "## Sources en erreur",
    ]
    summary.extend("- " + e["venue"] + " : " + e["error"] for e in venues_checks if e.get("error"))
    summary.extend("- Flux tiers " + str(e["source"]) + " : " + e["error"] for e in partner_checks if e.get("error"))
    summary += ["", "## Liste courte à examiner", ""]
    for entry in shortlist[:30]:
        summary.append("- " + (entry.get("date") or "sans date") + " — " +
                       entry.get("city", "?") + " — " + entry.get("name", "?") + " (" +
                       entry["reviewBucket"] + ") — " + entry.get("sourceUrl", "sans lien"))
    (dest / "rapport.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    store_detail_history(args.detail_history, detail_history)
    print("Veille terminée :", len(venue_candidates), "pistes salles /", len(partner_candidates), "pistes calendriers tiers /", len(api_candidates), "candidats Ticketmaster. Aucun déploiement.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
