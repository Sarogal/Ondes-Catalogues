"""Screen signed archive matches against private Wikidata genre leads.

This is NOT independent raw entity verification or an editorial admission.
Historical Wikidata discovery hints may be incomplete or stale. A positive
match is only a priority for independent qualification. No tags are treated
as genre evidence. Keep candidate rows private and export only aggregates.
"""
from collections import Counter
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_genre_taxonomy as taxonomy
from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_wikidata_research_batch as research
from scripts import musicbrainz_current_match_hints as current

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
    if contract.electronic_conflict(labels):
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
        if reason in ("invalid_genres", "electronic_conflict"):
            counters[reason] += 1
            continue
        if contract.electronic_conflict(wd_genres):
            counters["electronic_conflict"] += 1
            continue
        wd = {q for q, label in taxonomy.GENRES.items() if taxonomy.matches(label, wd_genres)}
        mb = {q for q, label in taxonomy.GENRES.items() if taxonomy.matches(label, mb_genres)}
        level, supported = contract.genre_decision(wd, mb, wd_present=bool(wd_genres),
                                                   mb_present=bool(mb_genres))
        counters[level] += 1
        if level in contract.QUALIFIED_LEVELS:
            sources = {}
            if wd:
                sources["wikidata:P136"] = sorted(wd)
            if mb:
                sources["musicbrainz:genre-associations"] = sorted(mb)
            candidates.append({"wikidataId": qid, "musicbrainzId": mid,
                               "genreQidHints": supported, "genreConfidence": level,
                               "genreEvidenceBySource": sources})
    scope.require(sum(counters.values()) == matched)
    return {"schema": "grossesondes.music.private-genre-screen.v2",
            "sourceSha256": result["sourceSha256"], "observedOn": today.isoformat(),
            "researchAsOf": as_of.isoformat(), "rowsScanned": result["rowsScanned"],
            "candidatePairs": len(pairs), "matchedPairsCount": matched,
            "outcomes": {k: counters[k] for k in (
                "name_mismatch", "invalid_genres", "electronic_conflict",
                "no_supported_genre", "other_genre_review", "shared_genre",
                "compatible_genres", "wikidata_only", "musicbrainz_only")},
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
