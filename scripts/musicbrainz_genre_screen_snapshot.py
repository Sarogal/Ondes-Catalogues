"""Validated private snapshot of MusicBrainz/Wikidata genre screening.

This is a non-authoritative queue, not the durable admission registry.
Only complete independently executed archive scans may replace a snapshot.
The caller owns authenticated input, serialization and private persistence.
No individual records may be exported to public logs or catalogues.
"""
import copy
import datetime as dt
from collections import Counter

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import musicbrainz_artist_dump as dump
from scripts import musicbrainz_match_history as history

SCHEMA = "grossesondes.music.private-genre-screen-snapshot.v1"
REPORT_SCHEMA = "grossesondes.music.private-genre-screen.v2"
OUTCOMES = {"name_mismatch", "invalid_genres", "electronic_conflict",
            "no_supported_genre", "other_genre_review", *contract.QUALIFIED_LEVELS}
REPORT_KEYS = {"schema", "sourceSha256", "observedOn", "researchAsOf",
               "rowsScanned", "candidatePairs", "matchedPairsCount", "outcomes",
               "privateCandidates", "genreEvidenceLicenses", "commercialReuseCleared",
               "identityAuthenticated", "genreAuthenticated",
               "requiresIndependentVerification", "eventPublicationAllowed"}


def validate_report(report):
    scope.require(isinstance(report, dict) and set(report) == REPORT_KEYS
                  and report["schema"] == REPORT_SCHEMA
                  and report["genreEvidenceLicenses"] == contract.GENRE_EVIDENCE_LICENSES
                  and report["commercialReuseCleared"] is False
                  and report["requiresIndependentVerification"] is True)
    history.private_flags(report)
    observed = history.day(report["observedOn"])
    research = history.day(report["researchAsOf"])
    scope.require(research <= observed and (observed-research).days <= 7
                  and history.digest(report["sourceSha256"]))
    n = history.count(report["candidatePairs"], dump.MAX_TARGETS)
    rows = history.count(report["rowsScanned"], dump.MAX_ROWS)
    matched = history.count(report["matchedPairsCount"], n)
    scope.require(n > 0 and rows > 0 and matched <= rows)
    outcomes = report["outcomes"]
    scope.require(isinstance(outcomes, dict) and set(outcomes) == OUTCOMES
                  and sum(history.count(v, matched) for v in outcomes.values()) == matched)
    candidates = report["privateCandidates"]
    scope.require(isinstance(candidates, list)
                  and len(candidates) == sum(outcomes[k] for k in contract.QUALIFIED_LEVELS))
    qs, ms, keys, counts = set(), set(), [], Counter()
    for row in candidates:
        scope.require(isinstance(row, dict) and set(row) == {
            "wikidataId", "musicbrainzId", "genreQidHints", "genreConfidence",
            "genreEvidenceBySource"})
        q, m = row["wikidataId"], row["musicbrainzId"]
        history.pair_key(q, m)
        scope.require(q not in qs and m not in ms)
        qs.add(q)
        ms.add(m)
        keys.append((q, m))
        sources = row["genreEvidenceBySource"]
        scope.require(isinstance(sources, dict) and bool(sources)
                      and set(sources).issubset(contract.GENRE_EVIDENCE_LICENSES))
        for values in sources.values():
            scope.require(isinstance(values, list) and bool(values)
                          and all(contract.qid(v) and v in contract.GENRES for v in values)
                          and values == sorted(set(values)))
        wd = set(sources.get("wikidata:P136", []))
        mb = set(sources.get("musicbrainz:genre-associations", []))
        level, genres = contract.genre_decision(wd, mb, wd_present=bool(wd), mb_present=bool(mb))
        scope.require(level in contract.QUALIFIED_LEVELS and row["genreConfidence"] == level
                      and row["genreQidHints"] == genres)
        counts[level] += 1
    scope.require(keys == sorted(keys)
                  and all(counts[k] == outcomes[k] for k in contract.QUALIFIED_LEVELS))


def validate(state):
    scope.require(isinstance(state, dict) and set(state) == {
        "schema", "inputSha256", "report"} and state["schema"] == SCHEMA
        and history.digest(state["inputSha256"]))
    validate_report(state["report"])


def replace(prior, report, *, today, input_sha, eligible_pairs):
    """Replace only the active queue, never alter admissions or match history."""
    scope.require(type(today) is dt.date and history.digest(input_sha))
    validate_report(report)
    scope.require(report["observedOn"] == today.isoformat()
                  and isinstance(eligible_pairs, list)
                  and len(eligible_pairs) == report["candidatePairs"])
    allowed = {history.pair_key(x["wikidataId"], x["musicbrainzId"]) for x in eligible_pairs}
    scope.require(len(allowed) == len(eligible_pairs)
                  and all(history.pair_key(x["wikidataId"], x["musicbrainzId"]) in allowed
                          for x in report["privateCandidates"]))
    if prior is not None:
        validate(prior)
        old = prior["report"]
        scope.require(history.day(old["observedOn"]) <= today
                      and history.day(old["researchAsOf"]) <= history.day(report["researchAsOf"]))
        if (prior["inputSha256"] == input_sha and old["sourceSha256"] == report["sourceSha256"]
                and old["observedOn"] == report["observedOn"]):
            scope.require(old == report)
    result = {"schema": SCHEMA, "inputSha256": input_sha, "report": copy.deepcopy(report)}
    validate(result)
    return result


def metrics(state):
    validate(state)
    report = state["report"]
    return {"candidatePairs": report["candidatePairs"],
            "matchedPairsCount": report["matchedPairsCount"],
            "screenedCandidates": len(report["privateCandidates"]),
            "outcomes": copy.deepcopy(report["outcomes"]),
            "identityAuthenticated": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False, "commercialReuseCleared": False}
