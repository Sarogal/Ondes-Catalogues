#!/usr/bin/env python3
"""Read-only first-party artist genre discovery for the PRIVATE Concerts intake.

Loads the committed artist tour source registry, independently fetches permitted
official artist pages, checks fresh structured MusicGroup/Person musician tags
and writes explicit, dated artist-level evidence to PRIVATE Git only.
This is NOT an approval, and DOES NOT change the publisher or candidate genre.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import artist_genre_knowledge as knowledge
import artist_official_bio as official_bio
import discover

SCHEMA = "grossesondes.concert.artist-genre-source-preflight.v1"
SOURCE_SCHEMA = "grossesondes.concert.artist_tour_sources.v1"


MAX_EVIDENCE_AGE = dt.timedelta(days=60)
# A verified individual profile is reusable research knowledge, not a
# per-concert proof. Keep its original verification date and refresh after
# fourteen days instead of fetching the same artist on every daily cycle.
PROFILE_REFRESH_AGE = dt.timedelta(days=14)


def retained_facts(prior, candidates, selected, catalogue, today):
    """Keep only fresh, unselected evidence bound to a current official source.

    Private research hints only: a previously observed profile does not grant
    publication authority. An attempted recheck replaces or invalidates its
    old observation; an unselected source keeps its original verification date.
    """
    if (not isinstance(prior, dict) or prior.get("schema") != SCHEMA
            or prior.get("publicationAllowed") is not False
            or prior.get("approvalsProposed") != 0
            or not isinstance(prior.get("verifiedArtists"), list)):
        return []
    eligible = {(s["artistId"], s["url"]) for s in candidates}
    attempted = {(s["artistId"], s["url"]) for s in selected}
    artists = {a["id"]: a for a in catalogue["artists"]
               if isinstance(a, dict) and isinstance(a.get("id"), str)}
    aliases, collisions = knowledge._aliases(catalogue)
    kept = {}
    duplicate = set()
    for row in prior["verifiedArtists"]:
        if not isinstance(row, dict):
            continue
        try:
            checked = dt.date.fromisoformat(row["verifiedAt"])
            aid = row["artistId"]
            url = row["sourceUrl"]
            kind = row["evidenceKind"]
            # Legacy structured facts can be tied to their exact manifest
            # URL; a legacy linked biography cannot reconstruct that binding.
            manifest = row.get("manifestSourceUrl")
            if manifest is None and kind == "first-party-artist-structured-profile":
                manifest = url
            key = (aid, manifest)
            if key not in eligible or key in attempted:
                continue
            artist = artists[aid]
            name = knowledge.words(artist["name"])
            a, b = urlsplit(manifest), urlsplit(url)
            if (not dt.timedelta(0) <= today - checked <= MAX_EVIDENCE_AGE
                    or row.get("schema") != knowledge.SCHEMA
                    or row.get("artistName") != artist["name"]
                    or not name or name in collisions or aliases.get(name) != aid
                    or row.get("scope") != "individual_artist_not_event"
                    or row.get("publicationAllowed") is not False
                    or row.get("approvalsProposed") != 0
                    or row.get("eventDateLocationAndLineupProved") is not False
                    or kind not in knowledge.OFFICIAL_ARTIST_EVIDENCE_KINDS
                    or a.scheme != "https" or b.scheme != "https"
                    or not a.hostname or a.netloc.casefold() != b.netloc.casefold()
                    or a.username or a.password or b.username or b.password or b.fragment
                    or (kind in {"first-party-artist-structured-profile",
                                 "first-party-artist-visible-direct-description"}
                        and (a.path.rstrip("/") != b.path.rstrip("/") or a.query != b.query))
                    or not isinstance(row.get("genres"), list)
                    or not row["genres"]
                    or not all(knowledge._relevant_genre(g) for g in row["genres"])):
                continue
            if key in kept:
                duplicate.add(key)
            kept[key] = dict(row, manifestSourceUrl=manifest)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return [kept[k] for k in sorted(kept) if k not in duplicate]


def _direct_official_description(source, catalogue, page, actual_url, today):
    """Private artist evidence on an exact documented official page."""
    url = source["url"]
    expected, actual = urlsplit(url), urlsplit(actual_url)
    if (expected.scheme != "https" or actual.scheme != "https"
            or not expected.hostname or expected.netloc.casefold() != actual.netloc.casefold()
            or expected.username or expected.password or actual.username or actual.password
            or expected.path.rstrip("/") != actual.path.rstrip("/")
            or expected.query != actual.query or expected.fragment or actual.fragment):
        raise ValueError("Official artist page changed URL")
    artists = [a for a in catalogue["artists"] if isinstance(a, dict)
               and a.get("id") == source["artistId"]]
    if len(artists) != 1:
        raise ValueError("Ambiguous artist ID")
    artist = artists[0]
    aliases, collisions = knowledge._aliases(catalogue)
    names = [knowledge.words(n) for n in [artist.get("name"), *(artist.get("aliases") or [])]
             if isinstance(n, str) and knowledge.words(n)]
    if not names or any(n in collisions or aliases.get(n) != artist["id"] for n in names):
        raise ValueError("Ambiguous artist alias")
    # Do not override a structured musician profile that was refused.
    reader = knowledge._StructuredScripts()
    reader.feed(page)
    reader.close()
    if len(reader.scripts) > 30:
        raise ValueError("Too many structured profiles")
    for script in reader.scripts:
        try:
            parsed = json.loads(script)
        except (ValueError, TypeError):
            continue
        if any(knowledge._is_musical_profile(node) for node in knowledge._nodes(parsed)):
            raise ValueError("Structured artist profile not independently proven")
    genres = official_bio.direct_artist_description(page, artist["name"])
    if not genres or not all(knowledge._relevant_genre(g) for g in genres):
        raise ValueError("Unconfirmed individual genre")
    return {
        "schema": knowledge.SCHEMA,
        "artistId": artist["id"], "artistName": artist["name"],
        "genres": genres, "sourceUrl": actual_url,
        "verifiedAt": today.isoformat(),
        "evidenceKind": "first-party-artist-visible-direct-description",
        "scope": "individual_artist_not_event",
        "publicationAllowed": False, "approvalsProposed": 0,
        "eventDateLocationAndLineupProved": False,
    }


def build(sources, catalogue, today, *, fetch=discover.download,
          robots=discover.robots_allow, limit=6, scan_slot=0, prior=None):
    if (not isinstance(sources, dict)
            or sources.get("schema") != SOURCE_SCHEMA
            or not isinstance(sources.get("sources"), list)
            or not isinstance(catalogue, dict)
            or catalogue.get("schemaVersion") != 1
            or not isinstance(catalogue.get("artists"), list)
            or not isinstance(today, dt.date)
            or not isinstance(limit, int) or not 1 <= limit <= 12
            or scan_slot not in (0, 1, 2)):
        raise ValueError("Invalid committed artist source or catalogue")
    artists = {a.get("id") for a in catalogue["artists"]
               if isinstance(a, dict) and isinstance(a.get("id"), str)}
    candidates = []
    for source in sources["sources"]:
        if not isinstance(source, dict):
            continue
        if (source.get("sourceRole") != "artist_official"
                or source.get("enabled") is not True
                or source.get("artistId") not in artists):
            continue
        url = source.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        candidates.append(source)
    # The current manifest and unambiguous catalogue identity must still
    # bind each saved fact. A removed source, stale or conflicting fact
    # cannot suppress fresh research or grant publication authority.
    candidates.sort(key=lambda s: (s["artistId"], s["url"]))
    remembered = retained_facts(prior, candidates, [], catalogue, today)
    fresh_keys = {(fact["artistId"], fact["manifestSourceUrl"])
                  for fact in remembered
                  if today - dt.date.fromisoformat(fact["verifiedAt"]) < PROFILE_REFRESH_AGE}
    due = [source for source in candidates
           if (source["artistId"], source["url"]) not in fresh_keys]
    # Rotate the remaining eligible sources. No profile is dropped because
    # it has no upcoming show in the current discovery batch.
    if due:
        offset = ((today.toordinal() * 3 + scan_slot) * limit) % len(due)
        selected = (due[offset:] + due[:offset])[:limit]
    else:
        selected = []
    counters = Counter()
    evidence = retained_facts(prior, candidates, selected, catalogue, today)
    retained_count = len(evidence)
    robots_cache = {}
    for source in selected:
        url = source["url"]
        try:
            if not robots(url, robots_cache):
                counters["robots_disallowed"] += 1
                continue
            page, actual_url = fetch(url, timeout=12, cap=900_000)
            try:
                fact = knowledge.independently_verify_artist_profile(
                    source, catalogue, page, actual_url, today)
                counters["structured_profile_verified"] += 1
            except ValueError:
                # Source-wide HTML fallback: discover ONE `Bio` link from
                # the exact official tour page, not a guessed artist URL.
                biography = official_bio.linked_official_biography(
                    page, url, actual_url)
                if biography is None:
                    fact = _direct_official_description(
                        source, catalogue, page, actual_url, today)
                    counters["direct_description_verified"] += 1
                else:
                    if not robots(biography, robots_cache):
                        counters["biography_robots_disallowed"] += 1
                        continue
                    bio_page, actual_bio = fetch(
                        biography, timeout=12, cap=600_000)
                    fact = official_bio.verify_official_biography(
                        source, catalogue, bio_page, actual_bio, biography, today)
                    counters["linked_biography_verified"] += 1
        except (ValueError, TypeError, KeyError):
            counters["profile_not_independently_proven"] += 1
            continue
        except Exception:
            # Do not disclose source URL or network exceptions in public logs.
            counters["network_or_source_unavailable"] += 1
            continue
        evidence.append(dict(fact, manifestSourceUrl=url))
        counters["official_artist_genre_verified"] += 1
    return {
        "schema": SCHEMA,
        "asOf": today.isoformat(),
        "sourceManifest": "committed-public-artist-tour-sources",
        "artistSourcesEligible": len(candidates),
        "artistSourcesChecked": len(selected),
        "artistSourcesDue": len(due),
        "artistSourcesReusedWithoutFetch": len(candidates) - len(due),
        "profileRefreshDays": PROFILE_REFRESH_AGE.days,
        "retainedEvidenceCount": retained_count,
        "newlyVerifiedEvidenceCount": len(evidence) - retained_count,
        "verifiedArtistCount": len({fact["artistId"] for fact in evidence}),
        "verifiedArtists": evidence,
        "reasonCounts": dict(sorted(counters.items())),
        "publicationAllowed": False,
        "approvalsProposed": 0,
        "note": (
            "Individual artist genres only. Event date, line-up, location "
            "and approval still need independent official proof."
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True, type=Path)
    parser.add_argument("--catalogue", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))
    local_now = dt.datetime.now(ZoneInfo("Europe/Paris"))
    scan_slot = 0 if local_now.hour < 12 else (1 if local_now.hour < 18 else 2)
    prior = None
    if args.out.is_file():
        try:
            prior = read(args.out)
        except (OSError, ValueError):
            # A damaged old diagnostic cannot prevent a fresh observation.
            pass
    # Private sidecar uses the very same fetches; no new network budget.
    import music_logo_preflight_reuse as visual_reuse
    report = visual_reuse.build(read(args.sources), read(args.catalogue),
                                local_now.date(), scan_slot=scan_slot, prior=prior)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n", encoding="utf-8")
    # NEVER print IDs, names, source URLs, or full records to public CI logs.
    print("Artist genre preflight: " + str(report["artistSourcesChecked"])
          + " pages official-source rechecked; "
          + str(report["verifiedArtistCount"])
          + " independently evidenced profiles; private diagnosis only.")


if __name__ == "__main__":
    main()
