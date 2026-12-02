"""Screen signed archive matches against private Wikidata genre leads.

This is NOT independent raw entity verification or an editorial admission.
Historical Wikidata discovery hints may be incomplete or stale. A positive
match is only a priority for independent qualification. No tags are treated
as genre evidence. Keep candidate rows private and export only aggregates.
"""
from collections import Counter
import datetime as dt
import re

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_genre_taxonomy as taxonomy
from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_wikidata_research_batch as research
from scripts import musicbrainz_current_match_hints as current

ELECTRONIC = re.compile(
    r"\b(techno|gabber|hardstyle|hardtek|frenchcore|hardcore dance|"
    r"electronic dance|hardcore electro|electro hardcore|electronic hardcore|"
    r"hardcore electronic|hardcore edm)\b")


def normalized_hints(values):
    scope.require(isinstance(values, list) and len(values) <= 100
                  and all(scope.exact(v) for v in values))
    return frozenset(scope.exact(v) for v in values)


def archive_genres(row):
    values = row.get("genres")
    if values is None or values == []:
        return "missing_genres", frozenset()
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        return "invalid_genres", frozenset()
    if not all(isinstance(v, dict) and scope.exact(v.get("name"))
               and type(v.get("count")) is int and v["count"] > 0
               for v in values):
        return "invalid_genres", frozenset()
    labels = frozenset(scope.exact(v["name"]) for v in values)
    if any(ELECTRONIC.search(taxonomy.label_key(v)) for v in labels):
        return "electronic_conflict", frozenset()
    return "available", labels


def screen(checkpoint, *, today, archive, expected_sha):
    scope.require(type(today) is dt.date)
    pairs = research.hints(checkpoint, today=today)
    as_of = dt.date.fromisoformat(checkpoint["research"]["asOf"])
    scope.require(today - as_of <= current.MAX_OBSERVATION_AGE
                  and 1 <= len(pairs) <= dump.MAX_TARGETS)
    rows = checkpoint["research"]["wikidataCandidates"]
    expected = {p["musicbrainzId"]: p["wikidataId"] for p in pairs}
    leads = {}
    for mid, qid in expected.items():
        row = rows[qid]
        leads[mid] = (normalized_hints(row.get("labels")),
                      normalized_hints(row.get("genreHints")))
    observations = {}
    def observe(row):
        observations[row["id"]] = archive_genres(row)
    result = dump.scan(archive, set(expected), expected_sha, observe=observe)
    counters = Counter()
    candidates = []
    matched = 0
    for identity in result["identities"]:
        mid, qid = identity["musicbrainzId"], identity["wikidataId"]
        if expected[mid] != qid:
            continue
        matched += 1
        names, wd_genres = leads[mid]
        if scope.exact(identity["name"]) not in names:
            counters["name_mismatch"] += 1
            continue
        reason, mb_genres = observations[mid]
        if reason != "available":
            counters[reason] += 1
            continue
        shared = sorted(q for q, label in taxonomy.GENRES.items()
                        if taxonomy.matches(label, wd_genres)
                        and taxonomy.matches(label, mb_genres))
        if not shared:
            counters["no_shared_genre"] += 1
            continue
        counters["shared_genre"] += 1
        candidates.append({"wikidataId": qid, "musicbrainzId": mid,
                           "genreQidHints": shared})
    scope.require(sum(counters.values()) == matched)
    return {"schema": "grossesondes.music.private-genre-screen.v1",
            "sourceSha256": result["sourceSha256"], "observedOn": today.isoformat(),
            "researchAsOf": as_of.isoformat(), "rowsScanned": result["rowsScanned"],
            "candidatePairs": len(pairs), "matchedPairsCount": matched,
            "outcomes": {k: counters[k] for k in (
                "name_mismatch", "missing_genres", "invalid_genres",
                "electronic_conflict", "no_shared_genre", "shared_genre")},
            "privateCandidates": sorted(candidates, key=lambda x: (
                x["wikidataId"], x["musicbrainzId"])),
            "genreEvidenceLicenses": dict(contract.GENRE_EVIDENCE_LICENSES),
            "commercialReuseCleared": False, "identityAuthenticated": False,
            "genreAuthenticated": False, "requiresIndependentVerification": True,
            "eventPublicationAllowed": False}


def metrics(report):
    """Fixed aggregate allowlist; never export private candidate rows."""
    return {k: report[k] for k in (
        "schema", "sourceSha256", "observedOn", "researchAsOf", "rowsScanned",
        "candidatePairs", "matchedPairsCount", "outcomes", "genreEvidenceLicenses",
        "commercialReuseCleared", "identityAuthenticated", "genreAuthenticated",
        "requiresIndependentVerification", "eventPublicationAllowed")}
