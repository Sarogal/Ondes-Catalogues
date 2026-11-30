"""Index earlier private directory observations without network or approval.

Wikidata and MusicBrainz observations remain separate, even when their labels
match. MusicBrainz supplemental genres are counted, not copied into a new
database. No event or genre is authenticated, and no URL is fetched.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from festival_music_encyclopedia import name_key, mbid, website, date

SCHEMA = "grossesondes.music.existing-directory-index.v1"
SOURCES = {
    "wikidata": ("grossesondes.concert.wikidata-research.v1", "qid"),
    "musicbrainz": ("grossesondes.concert.musicbrainz-research.v1", "mbid"),
}
MAX_ENTRIES = 50_000


def observations(report, source, today):
    import re
    schema, field = SOURCES[source]
    if (not isinstance(report, dict) or report.get("schema") != schema
            or report.get("publicationAllowed") is not False
            or type(report.get("approvalsProposed")) is not int
            or report["approvalsProposed"] != 0
            or not isinstance(report.get("entries"), dict)
            or len(report["entries"]) > MAX_ENTRIES):
        raise ValueError("Invalid private directory memory")
    rows = []
    for key, row in report["entries"].items():
        if not isinstance(row, dict) or row.get("status") != "hypothesis":
            continue
        if row.get("publicationAllowed") is not False or row.get("identityVerified") is not False:
            continue
        label = row.get("artistName")
        normalized = name_key(label)
        checked = date(row.get("checkedAt"))
        ident = row.get(field)
        valid_id = (isinstance(ident, str) and re.fullmatch(r"Q[1-9][0-9]{0,15}", ident)
                    if source == "wikidata" else mbid(ident))
        if not normalized or normalized != name_key(key) or not valid_id or not checked or checked > today.isoformat():
            continue
        hints = row.get("homepageHints", [])
        genres = row.get("genres", [])
        rows.append({"source": source, "externalId": ident, "observedName": label,
                     "observedAt": checked, "normalizedName": normalized,
                     "homepageHintCount": sum(bool(website(x)) for x in hints) if isinstance(hints, list) else 0,
                     "hasSupplementalGenreHint": source == "musicbrainz" and
                         isinstance(genres, list) and any(name_key(x) for x in genres),
                     "identityAuthenticated": False, "genreAuthenticated": False,
                     "publicationAllowed": False})
    return rows


def build(encyclopedia, festival_research, wikidata, musicbrainz, today):
    if type(today) is not dt.date:
        raise ValueError("Invalid observation date")
    from festival_music_encyclopedia import ENCYCLOPEDIA, SCHEMA as FESTIVAL_SCHEMA
    for report, schema, field in ((encyclopedia, ENCYCLOPEDIA, "artists"),
                                  (festival_research, FESTIVAL_SCHEMA, "festivalNames")):
        if (not isinstance(report, dict) or report.get("schema") != schema
                or report.get("publicationAllowed") is not False
                or type(report.get("approvalsProposed")) is not int
                or report["approvalsProposed"] != 0 or not isinstance(report.get(field), dict)):
            raise ValueError("Invalid encyclopedia contract")
    rows = observations(wikidata, "wikidata", today) + observations(musicbrainz, "musicbrainz", today)
    concert = defaultdict(set)
    festivals = defaultdict(set)
    for ident, record in encyclopedia["artists"].items():
        if not isinstance(record, dict) or record.get("artistId") != ident or record.get("status") == "retired":
            continue
        aliases = record.get("aliases", [])
        for label in [record.get("name")] + (aliases if isinstance(aliases, list) else []):
            if name_key(label):
                concert[name_key(label)].add(ident)
    for ident, record in festival_research["festivalNames"].items():
        if not isinstance(record, dict) or record.get("festivalNameId") != ident or record.get("archived") is not False:
            continue
        labels = record.get("observedNames", [])
        for label in labels if isinstance(labels, list) else []:
            if name_key(label):
                festivals[name_key(label)].add(ident)
    owners = defaultdict(set)
    buckets = defaultdict(list)
    for row in rows:
        key = row["normalizedName"]
        owners[(row["source"], row["externalId"])].add(key)
        buckets[key].append(row)
    result = {}
    for key, entries in sorted(buckets.items()):
        identifiers = defaultdict(set)
        for row in entries:
            identifiers[row["source"]].add(row["externalId"])
        collision = any(len(ids) > 1 for ids in identifiers.values())
        shared = any(len(owners[(r["source"], r["externalId"])]) > 1 for r in entries)
        result[key] = {"observations": sorted(entries, key=lambda x: (x["source"], x["externalId"], x["observedName"])),
                       "possibleConcertArtistIds": sorted(concert[key]),
                       "possibleFestivalNameIds": sorted(festivals[key]),
                       "directoryNameOverlap": len(identifiers) == 2,
                       "identifierConflictOrAlias": collision or shared,
                       "identityAuthenticated": False, "genreAuthenticated": False,
                       "concertVerified": False, "publicationAllowed": False}
    return {"schema": SCHEMA, "asOf": today.isoformat(), "nameBuckets": result,
            "counts": {"directoryObservations": len(rows), "normalizedNames": len(result),
                       "namesInBothDirectories": sum(x["directoryNameOverlap"] for x in result.values()),
                       "namesOutsideCurrentCatalogues": sum(not x["possibleConcertArtistIds"] and not x["possibleFestivalNameIds"] for x in result.values()),
                       "identifierConflictOrAliasNames": sum(x["identifierConflictOrAlias"] for x in result.values())},
            "publicationAllowed": False, "approvalsProposed": 0}
