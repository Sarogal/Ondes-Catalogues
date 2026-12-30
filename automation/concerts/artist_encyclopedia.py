#!/usr/bin/env python3
"""Private persistent music encyclopedia; identities and evidence, never authority.

Catalogue IDs are the stable spine. Event genres remain event observations.
Unknown website profiles are keyed by exact artist name AND source URL, not
merged into a known artist on a spelling match. Retired IDs cannot reactivate
themselves. The current manifest and independently verified artist report are
the only source of active official individual genre evidence here.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import artist_genre_knowledge as knowledge
import artist_genre_preflight as preflight
import open_world_artist_genre as open_world
import open_world_frontier as frontier
import open_world_site_research as sites

SCHEMA = "grossesondes.concert.artist-encyclopedia.v1"
MAX_RECORDS = 50_000


def day(value, today):
    try:
        date = dt.date.fromisoformat(value)
        return date if date <= today and date.isoformat() == value else None
    except (ValueError, TypeError):
        return None


def labels(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 20:
        return []
    if not all(knowledge._relevant_genre(v) for v in values):
        return []
    return sorted(set(values), key=lambda v: (v.casefold(), v))


def valid_name(value):
    # The published catalogue already owns its identities. Preserve short,
    # non-Latin and punctuation-only band names, not just search tokens.
    return (isinstance(value, str) and 1 <= len(value) <= 160
            and value == value.strip() and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value))


def names(values):
    if not isinstance(values, list) or len(values) > 100:
        return []
    return sorted({v for v in values if valid_name(v)}, key=lambda v: (v.casefold(), v))


def profile_key(name, url):
    # No normalisation that would merge accented/punctuated homonyms.
    return hashlib.sha256(json.dumps([name, url], ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")).hexdigest()


def _concert_nominations(catalogue, records, old, today, *, aliases, collisions,
                         excluded_events, event_ids):
    """Keep traceable, private multi-artist nominations; never grant scope.

    Catalogue artist IDs identify billed references, not verified external
    identities. A source URL belongs to the event, not to an artist website.
    Retired IDs, explicit exclusions and corrected lineups invalidate receipts.
    """
    nominations = defaultdict(dict)
    kind = "confirmed_published_multi_artist_bill"
    def date_valid(value):
        try:
            return dt.date.fromisoformat(value).isoformat() == value
        except (ValueError, TypeError):
            return False

    def title_valid(value):
        return (isinstance(value, str) and 1 <= len(value) <= 1000
                and value == value.strip()
                and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value))

    def eligible(aid):
        row = records.get(aid)
        if not row or row["status"] == "retired":
            return False
        key = knowledge.words(row["name"])
        return bool(key and key not in collisions and
                    (key not in aliases or aliases[key] == aid))

    for event in catalogue["events"]:
        if not isinstance(event, dict) or event.get("status") != "confirmed":
            continue
        eid, ids = event.get("id"), event.get("artistIds")
        title, event_date, url = event.get("title"), event.get("date"), event.get("officialUrl")
        if (not isinstance(eid, str) or not 1 <= len(eid) <= 160
                or event_ids[eid] != 1 or eid in excluded_events
                or not isinstance(ids, list) or not 2 <= len(ids) <= 30
                or any(not isinstance(aid, str) or aid not in records
                       or records[aid]["status"] != "catalogue_identity" for aid in ids)
                or len(set(ids)) != len(ids)
                or not title_valid(title) or not date_valid(event_date)
                or not url or sites.safe_page(url) != url):
            continue
        for aid in ids:
            if eligible(aid):
                nominations[aid][eid] = {
                    "eventId": eid, "artistId": aid, "artistName": records[aid]["name"],
                    "eventTitle": title, "eventDate": event_date, "sourceUrl": url,
                    "firstObserved": today.isoformat(), "evidenceKind": kind,
                    "requiresEditorialReview": True, "eventPublicationAllowed": False,
                }
    for aid, row in records.items():
        previous = old.get(aid)
        if (not eligible(aid) or not isinstance(previous, dict)
                or previous.get("artistId") != aid or previous.get("name") != row["name"]):
            continue
        history = previous.get("concertAdmissionNominations", [])
        if not isinstance(history, list) or len(history) > MAX_RECORDS:
            continue
        for receipt in history:
            if (not isinstance(receipt, dict) or set(receipt) != {
                    "eventId", "artistId", "artistName", "eventTitle", "eventDate",
                    "sourceUrl", "firstObserved", "evidenceKind", "requiresEditorialReview",
                    "eventPublicationAllowed"}):
                continue
            eid = receipt["eventId"]
            observed = day(receipt["firstObserved"], today)
            url = receipt["sourceUrl"]
            if (not isinstance(eid, str) or not 1 <= len(eid) <= 160
                    or eid in excluded_events or observed is None or receipt["artistId"] != aid
                    or receipt["artistName"] != row["name"] or receipt["evidenceKind"] != kind
                    or receipt["requiresEditorialReview"] is not True
                    or receipt["eventPublicationAllowed"] is not False
                    or not title_valid(receipt["eventTitle"]) or not date_valid(receipt["eventDate"])
                    or not url or sites.safe_page(url) != url):
                continue
            live = nominations[aid].get(eid)
            if live is not None:
                live["firstObserved"] = min(live["firstObserved"], observed.isoformat())
            elif eid not in event_ids:
                nominations[aid][eid] = dict(receipt)
    return {aid: [receipt for _, receipt in sorted(items.items())]
            for aid, items in nominations.items()}


def build(catalogue, manifest, today, *, official=None, unverified=None, prior=None):
    if (type(today) is not dt.date or not isinstance(catalogue, dict)
            or catalogue.get("schemaVersion") != 1
            or not isinstance(catalogue.get("artists"), list)
            or not isinstance(catalogue.get("events"), list)
            or not isinstance(manifest, dict)
            or manifest.get("schema") != preflight.SOURCE_SCHEMA
            or not isinstance(manifest.get("sources"), list)):
        raise ValueError("invalid encyclopedia inputs")
    retired = catalogue.get("retiredArtistIds", [])
    if not isinstance(retired, list) or not all(isinstance(v, str) for v in retired):
        raise ValueError("invalid retired artist identities")
    retired = set(retired)
    old = {}
    if (isinstance(prior, dict) and prior.get("schema") == SCHEMA
            and prior.get("publicationAllowed") is False
            and prior.get("approvalsProposed") == 0
            and isinstance(prior.get("artists"), dict)):
        old = prior["artists"]
    records = {}
    for artist in catalogue["artists"]:
        if not isinstance(artist, dict):
            raise ValueError("invalid catalogue artist")
        aid, name = artist.get("id"), artist.get("name")
        if (not isinstance(aid, str) or not 1 <= len(aid) <= 160
                or not valid_name(name) or aid in records
                or aid in retired):
            raise ValueError("invalid or retired catalogue artist")
        previous = old.get(aid, {})
        first = day(previous.get("firstSeen"), today) if isinstance(previous, dict) else None
        records[aid] = {"artistId": aid, "name": name, "aliases": names(artist.get("aliases", [])),
                        "status": "catalogue_identity", "firstSeen": (first or today).isoformat(),
                        "lastSeen": today.isoformat(), "individualGenreEvidence": [],
                        "singleArtistEventGenreHints": [], "officialSourceUrls": [],
                        "publicationAllowed": False}
    # Keep identities after their public event disappears; inactive records
    # retain only identity and observation dates, never active genre authority.
    for aid, row in old.items():
        if aid in records or not isinstance(row, dict) or row.get("artistId") != aid:
            continue
        if (not isinstance(aid, str) or not 1 <= len(aid) <= 160
                or not valid_name(row.get("name"))):
            continue
        first, last = day(row.get("firstSeen"), today), day(row.get("lastSeen"), today)
        if first is None or last is None or first > last:
            continue
        records[aid] = {"artistId": aid, "name": row["name"], "aliases": names(row.get("aliases", [])),
                        "status": "retired" if aid in retired or row.get("status") == "retired" else "archived",
                        "firstSeen": first.isoformat(), "lastSeen": last.isoformat(),
                        "individualGenreEvidence": [], "singleArtistEventGenreHints": [],
                        "officialSourceUrls": [], "publicationAllowed": False}
    if len(records) > MAX_RECORDS:
        raise ValueError("encyclopedia exceeds bounded record capacity")
    current = {aid for aid, row in records.items() if row["status"] == "catalogue_identity"}
    aliases, collisions = knowledge._aliases(catalogue)
    sources = []
    for src in manifest["sources"]:
        if not isinstance(src, dict):
            continue
        aid, url = src.get("artistId"), src.get("url")
        if (not isinstance(aid, str) or aid not in current or src.get("sourceRole") != "artist_official"
                or src.get("enabled") is not True or not url
                or sites.safe_page(url) != url):
            continue
        name = knowledge.words(records[aid]["name"])
        if not name or name in collisions or aliases.get(name) != aid:
            continue
        sources.append(src)
        records[aid]["officialSourceUrls"].append(url)
    # Reuse the preflight's existing strict freshness, manifest and identity
    # validation; this report cannot make an unregistered fact official.
    facts = preflight.retained_facts(official, sources, [], catalogue, today)
    for fact in facts:
        aid = fact["artistId"]
        records[aid]["individualGenreEvidence"].append({
            "genres": labels(fact["genres"]), "sourceUrl": fact["sourceUrl"],
            "manifestSourceUrl": fact["manifestSourceUrl"], "verifiedAt": fact["verifiedAt"],
            "evidenceKind": fact["evidenceKind"], "scope": "individual_artist_not_event",
            "publicationAllowed": False})
    hints = defaultdict(set)
    for event in catalogue["events"]:
        if not isinstance(event, dict) or event.get("status") != "confirmed":
            continue
        ids = event.get("artistIds")
        if (not isinstance(ids, list) or len(ids) != 1
                or not isinstance(ids[0], str) or ids[0] not in current):
            continue
        # A previous event genre is NOT the genre of its sole artist.
        hints[ids[0]].update(labels(event.get("genres")))
    for aid in current:
        row = records[aid]
        row["officialSourceUrls"] = sorted(set(row["officialSourceUrls"]))
        row["singleArtistEventGenreHints"] = sorted(hints[aid], key=lambda v: (v.casefold(), v))
    # Editorial admission of a canonical artist is not an event approval.
    # A previous confirmed, explicitly relevant solo bill establishes scope
    # membership, not a claim that every event genre is the artist's genre.
    # Never infer membership for supporting artists from a mixed lineup.
    exclusions = catalogue.get("editorialExclusions", [])
    if not isinstance(exclusions, list) or not all(
            isinstance(row, dict) and isinstance(row.get("eventId"), str)
            for row in exclusions):
        raise ValueError("invalid editorial exclusions")
    excluded_events = {row["eventId"] for row in exclusions}
    event_ids = defaultdict(int)
    for event in catalogue["events"]:
        if isinstance(event, dict) and isinstance(event.get("id"), str):
            event_ids[event["id"]] += 1
    solo_admissions = defaultdict(set)
    for event in catalogue["events"]:
        if not isinstance(event, dict) or event.get("status") != "confirmed":
            continue
        eid, ids = event.get("id"), event.get("artistIds")
        if (not isinstance(eid, str) or not eid or len(eid) > 160
                or event_ids[eid] != 1 or eid in excluded_events
                or not isinstance(ids, list) or len(ids) != 1
                or not isinstance(ids[0], str) or ids[0] not in current
                or not labels(event.get("genres"))):
            continue
        aid = ids[0]
        # The published artist ID AND named bill must agree. Alias collisions
        # and a title naming an unrelated artist cannot establish membership.
        title = knowledge.words(event.get("title"))
        if title and aliases.get(title) == aid and title not in collisions:
            solo_admissions[aid].add(eid)
    # Retain traceable observations, not the previous report's decision.
    # Historical records are private evidence for future independent review;
    # neither a receipt nor an old 'accepted' flag is Publisher authorization.
    solo_receipts = defaultdict(dict)
    for event in catalogue["events"]:
        if not isinstance(event, dict):
            continue
        eid, ids = event.get("id"), event.get("artistIds")
        if (not isinstance(eid, str) or not isinstance(ids, list)
                or len(ids) != 1 or not isinstance(ids[0], str)
                or eid not in solo_admissions.get(ids[0], set())):
            continue
        aid = ids[0]
        solo_receipts[aid][eid] = {
            "eventId": eid, "artistId": aid, "artistName": records[aid]["name"],
            "eventTitle": event["title"], "eventGenres": labels(event["genres"]),
            "firstObserved": today.isoformat(),
            "evidenceKind": "confirmed_published_solo_bill",
            "publicationAllowed": False,
        }
    for aid, row in records.items():
        previous = old.get(aid)
        if (row["status"] == "retired" or not isinstance(previous, dict)
                or previous.get("artistId") != aid
                or previous.get("name") != row["name"]):
            continue
        history = previous.get("editorialAdmissionHistory", [])
        if not isinstance(history, list) or len(history) > MAX_RECORDS:
            continue
        # A conflicting current identity, including an alias on another
        # artist, invalidates the historical match.
        name = knowledge.words(row["name"])
        if not name or name in collisions or (
                name in aliases and aliases[name] != aid):
            continue
        for receipt in history:
            if not isinstance(receipt, dict):
                continue
            eid = receipt.get("eventId")
            observed = day(receipt.get("firstObserved"), today)
            if (not isinstance(eid, str) or not 1 <= len(eid) <= 160
                    or eid in excluded_events or observed is None
                    or receipt.get("artistId") != aid
                    or receipt.get("artistName") != row["name"]
                    or receipt.get("evidenceKind") != "confirmed_published_solo_bill"
                    or receipt.get("publicationAllowed") is not False
                    or not valid_name(receipt.get("eventTitle"))
                    or not labels(receipt.get("eventGenres"))
                    or knowledge.words(receipt["eventTitle"]) not in {
                        knowledge.words(n) for n in [row["name"], *row["aliases"]]
                    }):
                continue
            live = solo_receipts[aid].get(eid)
            if live is not None:
                live["firstObserved"] = min(live["firstObserved"], observed.isoformat())
            elif eid not in event_ids:
                # The event disappeared from the active catalogue. Keep its
                # history, but do not use prior JSON as a publication proof.
                solo_receipts[aid][eid] = {
                    "eventId": eid, "artistId": aid, "artistName": row["name"],
                    "eventTitle": receipt["eventTitle"],
                    "eventGenres": labels(receipt["eventGenres"]),
                    "firstObserved": observed.isoformat(),
                    "evidenceKind": "confirmed_published_solo_bill",
                    "publicationAllowed": False,
                }
        # If an event ID still exists but no longer qualifies, do not retain
        # its old observation; corrections and exclusions take precedence.
    nominations = _concert_nominations(catalogue, records, old, today, aliases=aliases,
        collisions=collisions, excluded_events=excluded_events, event_ids=event_ids)
    for aid, row in records.items():
        row["concertAdmissionNominations"] = nominations.get(aid, [])
        row["editorialAdmissionHistory"] = [
            receipt for _, receipt in sorted(solo_receipts[aid].items())
        ]
        name = knowledge.words(row["name"])
        unambiguous = (aid in current and bool(name)
                       and aliases.get(name) == aid and name not in collisions)
        basis = []
        if unambiguous and any(item["genres"] for item in row["individualGenreEvidence"]):
            basis.append("verified_individual_genre")
        if unambiguous and solo_admissions.get(aid):
            basis.append("confirmed_published_solo_bill")
        row["editorialEligibility"] = {
            "status": ("accepted" if basis else "pending" if aid in current
                       else "inactive"),
            "basis": basis,
            "publishedSoloEventIds": sorted(solo_admissions[aid]) if unambiguous else [],
            "historicalSoloEventIds": sorted(set(solo_receipts[aid]) - solo_admissions[aid]),
            "historicalAdmissionRequiresIndependentReview": bool(set(solo_receipts[aid]) - solo_admissions[aid]),
            "scope": "artist_music_only",
            "eventPublicationAllowed": False,
        }
    unresolved = {}
    if (isinstance(unverified, dict) and unverified.get("schema") == open_world.SCHEMA
            and unverified.get("publicationAllowed") is False
            and unverified.get("approvalsProposed") == 0
            and isinstance(unverified.get("facts"), dict)):
        for fact in open_world._memory(unverified).values():
            name, url = fact.get("artistName"), fact.get("sourceUrl")
            genre_url = fact.get("genreEvidenceUrl")
            first, last = day(fact.get("firstVerifiedAt"), today), day(fact.get("lastVerifiedAt"), today)
            if (not name or frontier.readable_name(name) != name
                    or not url or sites.safe_page(url) != url
                    or not genre_url or sites.safe_page(genre_url) != genre_url
                    or fact.get("identityKey") != frontier.identity("artist", name)
                    or first is None or last is None or first > last
                    or fact.get("eventDateLocationAndLineupProved") is not False
                    or not labels(fact.get("genres"))):
                continue
            key = profile_key(name, url)
            unresolved[key] = {"name": name, "sourceUrl": url,
                               "genreEvidenceUrl": genre_url, "genreHints": labels(fact["genres"]),
                               "firstObserved": first.isoformat(), "lastObserved": last.isoformat(),
                               "fresh": (today - last).days <= open_world.PROFILE_REFRESH_DAYS,
                               "officialDomainVerified": False, "publicationAllowed": False}
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "artists": dict(sorted(records.items())),
            "unresolvedProfiles": dict(sorted(unresolved.items())),
            "counts": {"catalogueIdentities": len(current),
                       "archivedIdentities": sum(v["status"] == "archived" for v in records.values()),
                       "retiredIdentities": sum(v["status"] == "retired" for v in records.values()),
                       "withVerifiedIndividualGenres": sum(bool(v["individualGenreEvidence"]) for v in records.values()),
                       "editoriallyAcceptedArtists": sum(v["editorialEligibility"]["status"] == "accepted" for v in records.values()),
                       "artistsWithConcertAdmissionNominations": sum(bool(v["concertAdmissionNominations"]) for v in records.values()),
                       "nonAdmittedArtistsWithConcertAdmissionNominations": sum(
                           bool(v["concertAdmissionNominations"])
                           and v["editorialEligibility"]["status"] != "accepted" for v in records.values()),
                       "artistsWithAdmissionHistory": sum(bool(v["editorialAdmissionHistory"]) for v in records.values()),
                       "withSingleArtistEventGenreHints": sum(bool(v["singleArtistEventGenreHints"]) for v in records.values()),
                       "withRegisteredArtistSources": sum(bool(v["officialSourceUrls"]) for v in records.values()),
                       "unresolvedProfiles": len(unresolved)},
            "publicationAllowed": False, "approvalsProposed": 0,
            "note": "Persistent private identity and research index, not a Publisher authorization."}


def main():
    parser = argparse.ArgumentParser()
    for arg in ("catalogue", "manifest", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    for arg in ("official", "unverified", "international", "visual-batch", "visual-names", "music-research"):
        parser.add_argument("--" + arg, type=Path)
    args = parser.parse_args()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    def optional(path):
        try:
            return read(path) if path else None
        except (OSError, ValueError):
            return None
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    official = optional(args.official)
    report = build(read(args.catalogue), read(args.manifest), today,
                   official=official, unverified=optional(args.unverified),
                   prior=optional(args.out))
    if args.international:
        try:
            import music_visual_library_view as visual
            batch = read(args.visual_batch) if args.visual_batch and args.visual_batch.exists() else None
            report["visualLibrary"] = visual.build(report, official, batch,
                                                    read(args.international), today=today,
                                                    names=optional(args.visual_names))
            report["visualLibraryOutcome"] = "refreshed"
        except (OSError, ValueError, TypeError, KeyError, RecursionError, AttributeError):
            # Source memories keep history. Never expose a stale active view.
            report["visualLibraryOutcome"] = "held"
    if args.international and args.music_research:
        try:
            import music_encyclopedia_active_profiles as profiles
            report["commonProfiles"] = profiles.build(report, read(args.international),
                                                       read(args.music_research), today=today,
                                                       names=optional(args.visual_names))
            report["commonProfilesOutcome"] = "refreshed"
        except (OSError, ValueError, TypeError, KeyError, RecursionError, AttributeError):
            report["commonProfilesOutcome"] = "held"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.out.parent,
                                     delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(report, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.replace(temp, args.out)
        finally:
            temp.unlink(missing_ok=True)
    print("Private artist encyclopedia updated; no publication authority.")


if __name__ == "__main__":
    main()
