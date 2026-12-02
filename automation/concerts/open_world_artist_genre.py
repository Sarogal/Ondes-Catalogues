#!/usr/bin/env python3
"""Private, open-world artist-genre research without a closed artist registry.

Per-performer website links are untrusted NAVIGATION HINTS. An exact artist
self-description, safely fetched from the hinted domain, can enrich a
persistent research memory, but NEVER authenticates the artist's domain,
signs an approval or asserts that a concert is musically qualified.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import artist_genre_knowledge as knowledge
import artist_official_bio as bio
import open_world_frontier as frontier
import open_world_musicbrainz as mb
import open_world_wikidata as wd
import open_world_site_research as sites
import source_evidence_probe as probe
from triage import words

SCHEMA = "grossesondes.concert.open-world-artist-genre-research.v1"
MAX_SOURCES = 24
MAX_HTML = probe.MAX_BYTES


def batch_directory_hints(state, today, wikidata=None, musicbrainz=None):
    """Project fresh unambiguous batch observations into navigation hints only.

    An exact name remains a hypothesis, not a resolved artist identity.
    Check all observed label owners (including held records), and do not
    contradict existing named-directory identifiers. Never copy genres.
    """
    from wikidata_music_cycle import validate_state
    from festival_music_encyclopedia import MAX_WIKIDATA
    try:
        report = validate_state(state)["research"]
        rows = report["wikidataCandidates"]
        if not isinstance(rows, dict) or len(rows) > MAX_WIKIDATA:
            return {}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}
    owners = defaultdict(set)
    for qid, row in rows.items():
        if not isinstance(row, dict):
            continue
        labels = row.get("labels")
        if not isinstance(labels, list) or len(labels) > 100:
            continue
        for label in labels:
            if isinstance(label, str) and 1 <= len(label) <= 160:
                owners[mb.exact(label)].add(qid)
    def named_entry(directory, schema, key):
        if (isinstance(directory, dict) and directory.get("schema") == schema
                and directory.get("publicationAllowed") is False
                and directory.get("approvalsProposed") == 0
                and isinstance(directory.get("entries"), dict)):
            entry = directory["entries"].get(key)
            if isinstance(entry, dict) and mb.exact(entry.get("artistName")) == key:
                return entry
        return {}
    result = {}
    for qid, row in rows.items():
        if (not wd.valid_id(qid) or not isinstance(row, dict) or row.get("qid") != qid
                or any(row.get(flag) is not False for flag in (
                    "publicationAllowed", "identityAuthenticated", "genreAuthenticated",
                    "officialWebsiteAuthenticated", "concertVerified", "identifierConflict",
                    "externalNameAmbiguous", "localNameAmbiguous", "identityReviewRequired"))
                or not isinstance(row.get("labels"), list) or len(row["labels"]) > 100
                or not isinstance(row.get("websiteHints"), list) or len(row["websiteHints"]) > 20
                or not isinstance(row.get("musicbrainzIdHints"), list)
                or len(row["musicbrainzIdHints"]) > 1
                or not all(mb.valid_id(x) for x in row["musicbrainzIdHints"])):
            continue
        try:
            age = (today - dt.date.fromisoformat(row["lastObserved"])).days
        except (KeyError, ValueError, TypeError):
            continue
        if not 0 <= age <= 30:
            continue
        urls = sorted({url for raw in row["websiteHints"]
                       if (url := sites.safe_page(raw))})
        if not urls:
            continue
        for label in row["labels"]:
            key = mb.exact(label)
            if not key or owners.get(key) != {qid}:
                continue
            existing = named_entry(wikidata, wd.SCHEMA, key)
            if (existing.get("status") in {"ambiguous_or_incomplete", "identity_held"}
                    or (existing.get("status") == "hypothesis" and existing.get("qid") != qid)):
                continue
            other = named_entry(musicbrainz, mb.SCHEMA, key)
            if (other.get("status") == "hypothesis" and row["musicbrainzIdHints"]
                    and other.get("mbid") not in row["musicbrainzIdHints"]):
                continue
            result[key] = {"artistName": label, "qid": qid, "status": "hypothesis",
                           "checkedAt": row["lastObserved"], "homepageHints": urls,
                           "identityVerified": False, "publicationAllowed": False}
    return result


def candidate_sources(registry, today, *, musicbrainz=None, wikidata=None, music_state=None):
    """Follow only named, performer-specific links; ambiguous hosts stay held."""
    if (not isinstance(registry, dict)
            or registry.get("schema") != "grossesondes.concert.intake.v1"
            or not isinstance(registry.get("items"), dict)
            or not isinstance(today, dt.date) or isinstance(today, dt.datetime)):
        raise ValueError("Invalid private concert registry")
    hints = defaultdict(set)
    navigation = defaultdict(set)
    for record in registry["items"].values():
        if (not isinstance(record, dict)
                or record.get("status", "pending_review") != "pending_review"
                or not isinstance(record.get("candidate"), dict)):
            continue
        lead = record["candidate"]
        if lead.get("cancellationNotice") is True:
            continue
        try:
            if dt.date.fromisoformat(lead.get("date")) < today:
                continue
        except (ValueError, TypeError):
            continue
        named = {frontier.normalized(name): name
                 for name in frontier.observed_artists(lead)}
        if not named:
            continue
        for link in (lead.get("artistWebsiteHints")
                     if isinstance(lead.get("artistWebsiteHints"), list)
                     else []):
            if not isinstance(link, dict):
                continue
            key = frontier.normalized(link.get("name"))
            url = sites.safe_page(link.get("url"))
            if key in named and url:
                hints[key].add((named[key], url))
                navigation[(key, url)].add("registry")
        # A singular artist's own tour is also a lead, not an authority.
        if (str(lead.get("source") or "").startswith("artist_official_")
                or lead.get("source") == "open_world_artist_tour_research"):
            if len(named) == 1:
                name = next(iter(named.values()))
                url = sites.safe_page(lead.get("sourceUrl"))
                if url:
                    key = frontier.normalized(name)
                    hints[key].add((name, url))
                    navigation[(key, url)].add("registry")
    # Directory results are ONLY additional navigation hints for names
    # present in the live pending registry. Never import community genres.
    # Prefer event-attached links. A directory may also supply an explicit
    # homepage on the same origin when several direct paths are ambiguous.
    # Never replace a single direct link or resolve competing origins.
    direct_keys = set(hints)
    direct_origins = {}
    for key in direct_keys:
        urls = {u for _, u in hints[key]}
        origins = {urlsplit(u).netloc.casefold() for u in urls}
        has_homepage = any(urlsplit(u).path in ("", "/")
                           and not urlsplit(u).query and not urlsplit(u).fragment
                           for u in urls)
        if len(urls) > 1 and len(origins) == 1 and not has_homepage:
            direct_origins[key] = next(iter(origins))
    batch_entries = batch_directory_hints(music_state, today, wikidata, musicbrainz)
    batch_directory = {"schema": wd.SCHEMA, "publicationAllowed": False,
                       "approvalsProposed": 0, "entries": batch_entries}
    batch_used = set()
    for _, task in mb.candidate_tasks(registry, today).items():
        name = task[2]
        key = frontier.normalized(name)
        if not key:
            continue
        for channel, directory, schema, id_field, valid_id in (
                ("musicbrainz", musicbrainz, mb.SCHEMA, "mbid", mb.valid_id),
                ("wikidata", wikidata, wd.SCHEMA, "qid", wd.valid_id),
                ("wikidata", batch_directory, wd.SCHEMA, "qid", wd.valid_id)):
            if (not isinstance(directory, dict) or directory.get("schema") != schema
                    or directory.get("publicationAllowed") is not False
                    or directory.get("approvalsProposed") != 0
                    or not isinstance(directory.get("entries"), dict)):
                continue
            entry = directory["entries"].get(mb.exact(name))
            if (not isinstance(entry, dict) or entry.get("status") != "hypothesis"
                    or entry.get("identityVerified") is not False
                    or entry.get("publicationAllowed") is not False
                    or mb.exact(entry.get("artistName")) != mb.exact(name)
                    or not valid_id(entry.get(id_field))
                    or not isinstance(entry.get("homepageHints"), list)
                    or len(entry["homepageHints"]) > 20):
                continue
            try:
                age = (today - dt.date.fromisoformat(entry["checkedAt"])).days
            except (KeyError, TypeError, ValueError):
                continue
            if not 0 <= age <= 30:
                continue
            for raw in entry["homepageHints"]:
                url = sites.safe_page(raw)
                if not url:
                    continue
                # A directory can corroborate an exact existing URL without
                # replacing an event-attached hint or resolving a rival host.
                if key in direct_keys and key not in direct_origins:
                    if any(existing == url for _, existing in hints[key]):
                        navigation[(key, url)].add(channel)
                        if directory is batch_directory:
                            batch_used.add((key, url))
                    continue
                if key in direct_origins:
                    parts = urlsplit(url)
                    if (parts.netloc.casefold() != direct_origins[key]
                            or parts.path not in ("", "/")
                            or parts.query or parts.fragment):
                        continue
                hints[key].add((name, url))
                navigation[(key, url)].add(channel)
                if directory is batch_directory:
                    batch_used.add((key, url))
    selected, ambiguous = [], 0
    for name_key, values in sorted(hints.items()):
        urls = {u for _, u in values}
        # Multiple unrelated addresses for one text name may be homonyms.
        # Only a supplied, unambiguous homepage on the exact same HTTPS
        # origin can disambiguate navigation paths. Never invent a homepage,
        # merge subdomains, or treat the origin as authenticated identity.
        if len(urls) != 1:
            origins = {urlsplit(u).netloc.casefold() for u in urls}
            homepages = {u for u in urls if urlsplit(u).path in ("", "/")
                         and not urlsplit(u).query and not urlsplit(u).fragment}
            if len(origins) != 1 or not homepages:
                ambiguous += 1
                continue
            if len({u.rstrip("/") for u in homepages}) != 1:
                ambiguous += 1
                continue
            values = {(n, u) for n, u in values if u in homepages}
        display_name, url = sorted(values, key=lambda v: (not v[1].endswith("/"), v))[0]
        selected.append({
            "name": display_name,
            "identityKey": frontier.identity("artist", display_name),
            "url": url,
            "discoveryKind": "event-attached-hint" if name_key in direct_keys else "directory-hint",
            # Exact URL agreement only. These channels may copy each other;
            # never count them as independent official identity proofs.
            "navigationEvidenceKinds": sorted(navigation[(name_key, url)]),
            "batchWikidataHint": (name_key, url) in batch_used,
        })
    return selected, ambiguous


class MissingStructuredArtistGenre(ValueError):
    """No structured musician genre available for an explicit linked biography."""


def profile_genres(html, name):
    """Exact MusicGroup / musician Person identity, no event-wide genres."""
    if not isinstance(html, str) or not 0 < len(html) <= MAX_HTML:
        raise ValueError("Profile size is unsafe")
    reader = knowledge._StructuredScripts()
    reader.feed(html)
    reader.close()
    if len(reader.scripts) > 30:
        raise ValueError("Too many profile scripts")
    target = words(name)
    if not target:
        raise ValueError("Missing artist name")
    found = set()
    structured_claim = False
    for script in reader.scripts:
        try:
            parsed = json.loads(script)
        except (TypeError, ValueError):
            continue
        for node in knowledge._nodes(parsed):
            if not knowledge._is_musical_profile(node):
                continue
            if words(node.get("name")) != target:
                structured_claim = True
                continue
            if node.get("genre") not in (None, "", []):
                structured_claim = True
            genres = knowledge._genre_labels(node.get("genre"))
            if genres:
                found.add(tuple(sorted(genres, key=str.casefold)))
    if not found and not structured_claim:
        raise MissingStructuredArtistGenre("No structured individual genre")
    if len(found) != 1:
        raise ValueError("Absent or conflicting individual profile genre")
    return list(next(iter(found)))


def _corroborated_homepage_description(html, name):
    """Private navigation hint only: named title and named visible claim agree.

    Do not reuse this promotional wording as Publisher evidence. Require an
    explicit individual subgenre in both places, not a metadata keyword,
    third-party review, influence, or generic page title.
    """
    if not isinstance(html, str) or not 0 < len(html) <= 600_000:
        raise ValueError("Unsafe artist page")
    target = words(name)
    parser = bio._OfficialBio()
    parser.feed(html)
    parser.close()
    parts = parser.title.split("|")
    if len(parts) != 2 or not target or words(parts[0]) != target:
        raise ValueError("No exact artist homepage title")
    title = words(parts[1])
    forbidden = re.compile(r"\b(?:tribute|hommage|influences?|influenced|inspire|inspired|cover|covers|review)\b")
    if bio.NEGATION.search(title) or forbidden.search(title):
        raise ValueError("Non-assertive artist title")
    labels = set()
    for genre in bio.BIO_GENRES:
        if not re.match(r"(?:modern )?" + re.escape(genre) + r"(?: |$)", title):
            continue
        for paragraph in parser.paragraphs[:60]:
            # Only a leading, fully named claim; the dash separates the
            # assertion from elaboration. Never search a quoted review.
            clause = re.split(r"\s+[–—]\s+|[.!?]", paragraph[:650], maxsplit=1)[0]
            normalized = words(clause)
            if (bio.NEGATION.search(normalized) or forbidden.search(normalized)
                    or not paragraph.lstrip().casefold().startswith(name.casefold())):
                continue
            if re.fullmatch(
                    re.escape(target) + r" (?:is|are) redefining (?:modern )?"
                    + re.escape(genre), normalized):
                labels.add(genre.title())
    if len(labels) != 1:
        raise ValueError("No unique corroborated homepage description")
    return sorted(labels)


def _memory(prior):
    if prior is None:
        return {}
    if (not isinstance(prior, dict)
            or prior.get("schema") != SCHEMA
            or prior.get("publicationAllowed") is not False
            or prior.get("approvalsProposed") != 0
            or not isinstance(prior.get("facts"), dict)):
        raise ValueError("Untrusted previous artist research memory")
    return {k: dict(v) for k, v in prior["facts"].items()
            if (isinstance(k, str) and isinstance(v, dict)
                and v.get("evidenceKind") in {
                    "unverified-origin-artist-structured-profile",
                    "unverified-origin-artist-visible-linked-bio",
                    "unverified-origin-artist-visible-direct-description",
                }
                and v.get("officialDomainVerified") is False
                and v.get("publicationAllowed") is False)}


# Fresh profiles need not be downloaded three times a day. Failed profiles
# remain due the next day; neither result is a publication qualification.
PROFILE_REFRESH_DAYS = 14
PROFILE_RETRY_DAYS = 1

# Bounded private telemetry, never remote exception strings, URLs or HTML.
FETCH_STAGES = frozenset({"profile_fetch", "biography_fetch"})
PROFILE_HELD_STAGES = frozenset({
    "profile_fetch", "structured_profile_rejected", "biography_link_rejected",
    "biography_fetch", "biography_evidence_rejected", "direct_description_rejected",
})


# Retry extraction failures once per changed reader revision, but never
# bypass network cooldown or refresh already-read profiles early.
READER_RETRY_STAGES = frozenset({
    "structured_profile_rejected", "biography_link_rejected",
    "biography_evidence_rejected", "direct_description_rejected",
})
READER_REVISION = hashlib.sha256(
    b"".join(hashlib.sha256(Path(module.__file__).read_bytes()).digest()
             for module in (bio, knowledge))
    + hashlib.sha256(Path(__file__).read_bytes()).digest()
).hexdigest()


def _reader_retry_due(attempt):
    return (attempt.get("status") == "held"
            and attempt.get("heldStage") in READER_RETRY_STAGES
            and attempt.get("readerRevision") != READER_REVISION)


def _source_key(source):
    return hashlib.sha256(
        (source["identityKey"] + "|" + source["url"]).encode("utf-8")).hexdigest()[:24]


def _attempt_memory(prior, sources, facts, today):
    active = {_source_key(source) for source in sources}
    saved = prior.get("profileAttempts") if isinstance(prior, dict) else None
    attempts = {}
    if isinstance(saved, dict):
        for key in active:
            row = saved.get(key)
            if not isinstance(row, dict) or row.get("status") not in ("read", "held"):
                continue
            try:
                day = dt.date.fromisoformat(row.get("checkedAt"))
            except (TypeError, ValueError):
                continue
            if day <= today:
                attempts[key] = {"checkedAt": day.isoformat(), "status": row["status"]}
                stage = row.get("heldStage")
                if (row["status"] == "held" and isinstance(stage, str)
                        and stage in PROFILE_HELD_STAGES):
                    attempts[key]["heldStage"] = stage
                    code = row.get("fetchHoldCode")
                    if (stage in FETCH_STAGES and isinstance(code, str)
                            and code in probe.FETCH_HOLD_CODES):
                        attempts[key]["fetchHoldCode"] = code
                    revision = row.get("readerRevision")
                    if (isinstance(revision, str) and len(revision) == 64
                            and all(c in "0123456789abcdef" for c in revision)):
                        attempts[key]["readerRevision"] = revision
    elif saved is None:
        # Legacy migration: only a previously read exact profile can seed
        # scheduling. No genre, identity or authority is inferred from this.
        for key in active:
            fact = facts.get(key)
            if not isinstance(fact, dict):
                continue
            try:
                day = dt.date.fromisoformat(fact.get("lastVerifiedAt"))
            except (TypeError, ValueError):
                continue
            if day <= today:
                attempts[key] = {"checkedAt": day.isoformat(), "status": "read"}
    return attempts


def _due_sources(sources, attempts, today, slot, limit, *,
                 future_dates=None, genre_blocked_dates=None):
    if not sources:
        return [], 0
    offset = ((today.toordinal() * 3 + slot) * limit) % len(sources)
    rotated = sources[offset:] + sources[:offset]
    due = []
    for source in rotated:
        attempt = attempts.get(_source_key(source))
        if attempt is None:
            due.append((-1, source))
            continue
        day = dt.date.fromisoformat(attempt["checkedAt"])
        refresh = PROFILE_REFRESH_DAYS if attempt["status"] == "read" else PROFILE_RETRY_DAYS
        if (today - day).days >= refresh or _reader_retry_due(attempt):
            due.append((day.toordinal(), source))
    # Keep unvisited and oldest attempts first to avoid starvation. For
    # equally due artists, resolve the largest distinct future genre backlog
    # first. Duplicate observations of one artist/date count only once.
    # Rotation breaks remaining ties; this changes scheduling, not trust.
    future_dates = future_dates or {}
    genre_blocked_dates = genre_blocked_dates or {}
    def priority(row):
        age, source = row
        key = mb.exact(source["name"])
        return (age, -len(genre_blocked_dates.get(key, ())),
                -len(future_dates.get(key, ())),
                -len(source.get("navigationEvidenceKinds", ())))
    due.sort(key=priority)
    return [source for _, source in due[:limit]], len(due)


def build(registry, today, *, prior=None, slot=0, limit=18,
          fetch=probe.safe_fetch, musicbrainz=None, wikidata=None, music_state=None):
    if (slot not in (0, 1, 2) or type(limit) is not int
            or not 1 <= limit <= MAX_SOURCES):
        raise ValueError("Invalid bounded artist research cohort")
    sources, ambiguous = candidate_sources(registry, today, musicbrainz=musicbrainz,
                                           wikidata=wikidata, music_state=music_state)
    facts = _memory(prior)
    attempts = _attempt_memory(prior, sources, facts, today)
    future_dates, genre_blocked_dates = {}, {}
    mb.candidate_tasks(registry, today, future_dates=future_dates,
                       genre_blocked_dates=genre_blocked_dates)
    selection, due_count = _due_sources(
        sources, attempts, today, slot, limit, future_dates=future_dates,
        genre_blocked_dates=genre_blocked_dates)
    revision_retry_due = sum(_reader_retry_due(row) for row in attempts.values())
    revision_retries = sum(_reader_retry_due(attempts.get(_source_key(s), {}))
                           for s in selection)
    counters, cache, refreshed = Counter(), {}, 0
    held_stages = Counter()
    fetch_holds = Counter()
    for source in selection:
        url = source["url"]
        fact_key = _source_key(source)
        attempts[fact_key] = {"checkedAt": today.isoformat(), "status": "held"}
        stage = "profile_fetch"
        try:
            # safe_fetch independently re-resolves every hostname, pins TLS,
            # validates ALL public DNS IPs, obeys robots and rejects redirects.
            html = fetch(url, cache)
            identity_key = source["identityKey"]
            stage = "structured_profile_rejected"
            try:
                genres = profile_genres(html, source["name"])
                evidence_kind = "unverified-origin-artist-structured-profile"
                genre_url = url
            except MissingStructuredArtistGenre:
                # Follow ONLY an explicit same-host Bio/About link. Even a
                # convincing first-person biography is untrusted research
                # until domain ownership is independently authenticated.
                stage = "biography_link_rejected"
                link = bio.linked_official_biography(html, url, url)
                if link and sites.safe_page(link) == link:
                    stage = "biography_fetch"
                    page = fetch(link, cache)
                    synthetic_source = {
                        "artistId": identity_key, "sourceRole": "artist_official",
                        "enabled": True, "url": url,
                    }
                    synthetic_names = {
                        "artists": [{"id": identity_key, "name": source["name"],
                                     "aliases": []}]
                    }
                    stage = "biography_evidence_rejected"
                    fact = bio.verify_official_biography(
                        synthetic_source, synthetic_names, page,
                        link, link, today)
                    genres = fact["genres"]
                    genre_url = link
                    evidence_kind = "unverified-origin-artist-visible-linked-bio"
                else:
                    stage = "direct_description_rejected"
                    try:
                        genres = bio.direct_artist_description(html, source["name"])
                    except ValueError:
                        genres = _corroborated_homepage_description(html, source["name"])
                    genre_url = url
                    evidence_kind = "unverified-origin-artist-visible-direct-description"
            previous = facts.get(fact_key, {})
            facts[fact_key] = {
                "identityKey": identity_key,
                "artistName": source["name"],
                "sourceUrl": url,
                "genreEvidenceUrl": genre_url,
                "genres": genres,
                "firstVerifiedAt": previous.get("firstVerifiedAt",
                                                 today.isoformat()),
                "lastVerifiedAt": today.isoformat(),
                "evidenceKind": evidence_kind,
                "officialDomainVerified": False,
                "eventDateLocationAndLineupProved": False,
                "publicationAllowed": False,
            }
            attempts[fact_key]["status"] = "read"
            counters["selfDeclaredProfileRead"] += 1
            refreshed += 1
        except (ValueError, TypeError, KeyError, OSError, TimeoutError,
                RecursionError) as exc:
            counters["profileHeld"] += 1
            attempts[fact_key]["heldStage"] = stage
            if stage in READER_RETRY_STAGES:
                attempts[fact_key]["readerRevision"] = READER_REVISION
            held_stages[stage] += 1
            if stage in FETCH_STAGES:
                code = (exc.code if isinstance(exc, probe.FetchHeld) else
                        "network_error" if isinstance(exc, OSError) else
                        "unclassified_fetch_hold")
                if code not in probe.FETCH_HOLD_CODES:
                    code = "unclassified_fetch_hold"
                attempts[fact_key]["fetchHoldCode"] = code
                fetch_holds[code] += 1
    def recent_matching_fact(source):
        fact = facts.get(_source_key(source), {})
        try:
            age = (today - dt.date.fromisoformat(fact["lastVerifiedAt"])).days
        except (KeyError, TypeError, ValueError):
            return False
        return (0 <= age <= PROFILE_REFRESH_DAYS
                and fact.get("artistName") == source["name"]
                and fact.get("sourceUrl") == source["url"]
                and fact.get("identityKey") == source["identityKey"])

    # Count exact artist/date research coverage, NOT events or approvals.
    # A missing source and a source with no recent genre hint are different
    # bottlenecks. Do not expose names, URLs or evidence in these counters.
    blocked_keys = set(genre_blocked_dates)
    covered_keys = blocked_keys & {mb.exact(s["name"]) for s in sources}
    hinted_keys = covered_keys & {
        mb.exact(s["name"]) for s in sources if recent_matching_fact(s)
    }
    selected_keys = covered_keys & {mb.exact(s["name"]) for s in selection}
    def date_count(keys):
        return sum(len(genre_blocked_dates[key]) for key in keys)
    coverage = {
        "artistNames": len(blocked_keys),
        "artistNamesWithSource": len(covered_keys),
        "artistNamesWithoutSource": len(blocked_keys - covered_keys),
        "artistNamesWithRecentHint": len(hinted_keys),
        "artistNamesSelected": len(selected_keys),
        "artistDates": date_count(blocked_keys),
        "artistDatesWithSource": date_count(covered_keys),
        "artistDatesWithRecentHint": date_count(hinted_keys),
        "artistDatesSelected": date_count(selected_keys),
    }

    concordant = [s for s in sources if len(s["navigationEvidenceKinds"]) >= 2]
    return {
        "schema": SCHEMA,
        "asOf": today.isoformat(),
        "scanSlot": slot,
        "concordantNavigationSources": len(concordant),
        "concordantNavigationSourcesChecked": sum(
            len(s["navigationEvidenceKinds"]) >= 2 for s in selection),
        "concordantNavigationWithRecentGenreHint": sum(
            recent_matching_fact(s) for s in concordant),
        "candidateArtistSources": len(sources),
        "genreBlockedResearchCoverage": coverage,
        "batchWikidataHintSources": sum(s["batchWikidataHint"] for s in sources),
        "batchWikidataHintSourcesChecked": sum(s["batchWikidataHint"] for s in selection),
        "directoryHintSources": sum(s["discoveryKind"] == "directory-hint" for s in sources),
        "directoryHintSourcesChecked": sum(s["discoveryKind"] == "directory-hint" for s in selection),
        "ambiguousArtistSourcesHeld": ambiguous,
        "sourcesChecked": len(selection),
        # Artist/date pairs, not distinct concerts or future approvals.
        "selectedGenreBlockedArtistDates": sum(
            len(genre_blocked_dates.get(mb.exact(s["name"]), ()))
            for s in selection),
        "dueArtistSources": due_count,
        "readerRevision": READER_REVISION,
        "readerRevisionRetryPendingBefore": revision_retry_due,
        "readerRevisionRetries": revision_retries,
        "readerRevisionRetryPendingAfter": sum(
            _reader_retry_due(row) for row in attempts.values()),
        "profileSourcesInCooldown": len(sources) - due_count,
        "profileAttempts": dict(sorted(attempts.items())),
        "profilesRefreshed": refreshed,
        "memoryFactCount": len(facts),
        "reasonCounts": dict(sorted(counters.items())),
        "heldStageCounts": dict(sorted(held_stages.items())),
        "fetchHoldCounts": dict(sorted(fetch_holds.items())),
        "rememberedFetchHoldCounts": dict(sorted(Counter(
            row["fetchHoldCode"] for row in attempts.values()
            if row.get("status") == "held" and "fetchHoldCode" in row).items())),
        "rememberedHeldStageCounts": dict(sorted(Counter(
            row["heldStage"] for row in attempts.values()
            if row.get("status") == "held" and "heldStage" in row).items())),
        "facts": dict(sorted(facts.items())),
        "publicationAllowed": False,
        "approvalsProposed": 0,
        "officialDomainsAuthenticated": 0,
        "note": ("Self-declared genre research only. Verify official domain, "
                 "artist identity and event/date/place independently before "
                 "using a genre in approval or Publisher."),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--registry", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--musicbrainz", type=Path)
    p.add_argument("--wikidata", type=Path)
    p.add_argument("--music-state", type=Path)
    p.add_argument("--scan-slot", type=int, choices=(0, 1, 2), default=0)
    p.add_argument("--max-sources", type=int, default=18)
    args = p.parse_args()
    day = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    registry = json.loads(args.registry.read_text("utf-8"))
    prior = json.loads(args.out.read_text("utf-8")) if args.out.exists() else None
    def optional_directory(path):
        try:
            return json.loads(path.read_text("utf-8")) if path else None
        except (OSError, ValueError):
            return None
    result = build(registry, day, prior=prior, slot=args.scan_slot,
                   limit=args.max_sources,
                   musicbrainz=optional_directory(args.musicbrainz),
                   wikidata=optional_directory(args.wikidata),
                   music_state=optional_directory(args.music_state))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True)
        + "\n", encoding="utf-8")
    # Public runner logs must not reveal discovered names, URLs or profiles.
    print("Open-world artist research:", result["sourcesChecked"],
          "safe checks;", result["profilesRefreshed"],
          "self-described profiles retained in private untrusted memory; "
          "zero official origins authenticated or concerts approved.")


if __name__ == "__main__":
    main()
