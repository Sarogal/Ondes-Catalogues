"""Private, read-only view of admitted musical profiles and shared name references.

Use only the already validated CC0 Wikidata genre portion of international
admissions. Site hints remain navigation hints; never conflate homonyms,
authenticate an official domain, admit an artist or authorize an event.
"""
import argparse
import datetime as dt
import json
import os
import tempfile
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import music_encyclopedia_navigation as navigation
import music_admission_authority as authority
import source_admission_intake as sites
from scripts import music_publisher_admission_registry as history
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_international_admission_registry as registry
from scripts import music_international_genre_taxonomy as taxonomy
from scripts import music_logo_backfill as backfill
from scripts import music_country_reference as country_reference

SCHEMA = "grossesondes.music.active-profiles.v1"


def build(encyclopedia, admissions, discovery, *, today, names=None):
    scheduler.validate(admissions)
    international = admissions["admissions"]
    if (type(today) is not dt.date or encyclopedia.get("asOf") != today.isoformat()
            or not isinstance(discovery, dict)
            or discovery.get("schema") != "grossesondes.music.wikidata-cycle.v1"
            or discovery.get("publicationAllowed") is not False
            or discovery.get("approvalsProposed") != 0):
        raise ValueError("Invalid musical profile source")
    research = discovery["research"]
    if not isinstance(research.get("wikidataCandidates"), dict):
        raise ValueError("Missing discovery candidates")
    current = {q: a for q,a in international["artists"].items()
               if registry.observed_date(a["admittedAt"]) <= today}
    active = {**international, "artists": current}
    index = navigation.build(encyclopedia, research, active)
    document = json.loads((ROOT / "automation/music/publisher-admissions.json").read_text(encoding="utf-8"))
    _, _, revoked_events, revoked_artists = history.unpack(document["registry"])
    projection = authority.build(encyclopedia, research, active, today=today,
                                 revoked_events=revoked_events, revoked_artists=revoked_artists)
    origins = {}
    origin_outcome = "unavailable"
    if names is not None:
        try:
            if (names.get("schema") != "grossesondes.concert.wikidata-research.v1"
                    or names.get("publicationAllowed") is not False
                    or names.get("approvalsProposed") != 0):
                raise ValueError("Invalid origin source memory")
            origins = backfill.read(names, today=today)["groups"]
            origin_outcome = "read"
        except (ValueError, TypeError, KeyError, AttributeError):
            # Optional enrichment may fail closed without losing the admission audit.
            origin_outcome = "invalid"
    profiles = {}
    for q, artist in sorted(current.items()):
        sources = artist.get("genreEvidenceBySource", {})
        licenses = artist.get("genreEvidenceLicenses", {})
        genre_ids = sources.get("wikidata:P136", []) if licenses.get("wikidata:P136") == "CC0-1.0" else []
        row = research["wikidataCandidates"].get(q)
        hints = []
        if (isinstance(row, dict) and row.get("qid") == q
                and row.get("publicationAllowed") is False
                and row.get("identifierConflict") is False
                and row.get("musicbrainzIdHints") == [artist["musicbrainzId"]]
                and registry.observed_date(row["lastObserved"]) <= today):
            urls = row.get("websiteHints", [])
            if isinstance(urls, list) and len(urls) <= 30:
                hints = sorted({url for url in urls if isinstance(url, str)
                                and len(url) <= 1000 and sites.valid_https(url)})
        origin = backfill.country_origin(origins.get(q), artist, today=today)
        country = (country_reference.resolve(origin["countryWikidataId"])
                   if origin and today >= dt.date.fromisoformat(country_reference.REFERENCE_AS_OF) else None)
        resolved_origin = ({**origin, **country, "originEvidenceStatus": "wikidata_claim_only"}
                           if country else None)
        profiles[q] = {"wikidataId": q, "musicbrainzId": artist["musicbrainzId"],
                       "name": artist["name"], "artistType": artist["artistType"],
                       "admittedAt": artist["admittedAt"], "wikidataGenreQids": sorted(genre_ids),
                       "wikidataGenres": sorted(taxonomy.GENRES[g] for g in genre_ids),
                       **({"countryOriginHint": origin} if origin else {}),
                       **({"countryOriginResolved": resolved_origin} if resolved_origin else {}),
                       "websiteHints": hints, "officialWebsiteAuthenticated": False,
                       "scope": "artist_music_only", "eventPublicationAllowed": False}
    return {"schema": SCHEMA, "asOf": today.isoformat(), "internationalProfiles": profiles,
            "admissionAudit": projection, "countryOriginMemoryOutcome": origin_outcome,
            "nameIndex": index, "counts": {"internationalProfiles": len(profiles),
                "groups": sum(p["artistType"] == "Group" for p in profiles.values()),
                "withCC0Genre": sum(bool(p["wikidataGenres"]) for p in profiles.values()),
                "withCountryOriginHint": sum("countryOriginHint" in p for p in profiles.values()),
                "withCountryOriginLabel": sum("countryOriginResolved" in p for p in profiles.values()),
                "withUnresolvedCountryOriginHint": sum("countryOriginHint" in p and "countryOriginResolved" not in p
                                                       for p in profiles.values()),
                "groupsWithWebsiteHints": sum(p["artistType"] == "Group" and bool(p["websiteHints"])
                                              for p in profiles.values())},
            "publicationAllowed": False, "eventPublicationAllowed": False}


def refresh_file(target, admissions_path, discovery_path, *, today, names_path=None):
    """Update only the common view from the newly persisted seed, atomically.

    The first private artist projection is a required input to the seed cycle.
    Refreshing afterwards must not rerun discovery, replace local evidence or
    publish anything, and an invalid source must leave the entire file intact.
    """
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    current = read(target)
    if (not isinstance(current, dict)
            or current.get("schema") != "grossesondes.concert.artist-encyclopedia.v1"
            or current.get("publicationAllowed") is not False
            or current.get("approvalsProposed") != 0
            or current.get("asOf") != today.isoformat()
            or not isinstance(current.get("artists"), dict)):
        raise ValueError("Invalid local encyclopedia for common refresh")
    names = None
    if names_path is not None:
        try:
            names = read(names_path)
        except (OSError, ValueError):
            pass
    projection = build(current, read(admissions_path), read(discovery_path),
                       today=today, names=names)
    updated = dict(current, commonProfiles=projection, commonProfilesOutcome="refreshed")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                     delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(updated, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    return updated


def main():
    parser = argparse.ArgumentParser(description="Refresh private common music projection, offline")
    for arg in ("encyclopedia", "international", "music-research"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--visual-names", type=Path)
    args = parser.parse_args()
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    refresh_file(args.encyclopedia, args.international, args.music_research,
                 today=today, names_path=args.visual_names)
    print("Private common musical projection refreshed; no publication authority.")


if __name__ == "__main__":
    main()
