"""Private, non-authoritative history of complete MusicBrainz batch matches.

Pure state transition only. The caller must supply a trusted, complete report
from the verified archive scan, and the digest of its private input snapshot.
No network, file I/O, admission, genre evidence or event publication.
Historical observations never imply a currently matching identity.
"""
import copy
import datetime as dt
import re

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import musicbrainz_directory_batch as batch
from scripts import musicbrainz_artist_dump as dump

SCHEMA = "grossesondes.music.musicbrainz-private-match-history.v1"
MAX_HISTORY = 50_000
SHA = re.compile(r"[a-f0-9]{64}")


def digest(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def day(value):
    scope.require(isinstance(value, str))
    result = dt.date.fromisoformat(value)
    scope.require(result.isoformat() == value)
    return result


def pair_key(q, m):
    scope.require(contract.qid(q) and contract.mbid(m))
    return q + ":" + m


def empty():
    return {"schema": SCHEMA, "identityAuthenticated": False,
            "genreAuthenticated": False, "eventPublicationAllowed": False,
            "history": {}, "latest": None}


def private_flags(value):
    scope.require(all(value.get(k) is False for k in (
        "identityAuthenticated", "genreAuthenticated", "eventPublicationAllowed")))


def count(value, maximum):
    scope.require(type(value) is int and 0 <= value <= maximum)
    return value


def validate(state):
    scope.require(isinstance(state, dict) and set(state) == set(empty())
                  and state["schema"] == SCHEMA)
    private_flags(state)
    history, latest = state["history"], state["latest"]
    scope.require(isinstance(history, dict) and len(history) <= MAX_HISTORY)
    if latest is None:
        scope.require(not history)
        return
    scope.require(isinstance(latest, dict) and set(latest) == {
        "observedOn", "sourceSha256", "inputSha256", "matchedKeys",
        "candidatePairs", "mismatchedPairs", "unresolvedPairs", "rowsScanned"})
    observed = day(latest["observedOn"])
    scope.require(digest(latest["sourceSha256"]) and digest(latest["inputSha256"]))
    keys = latest["matchedKeys"]
    scope.require(isinstance(keys, list) and all(isinstance(k, str) for k in keys)
                  and keys == sorted(set(keys)) and set(keys) <= set(history))
    n = count(latest["candidatePairs"], dump.MAX_TARGETS)
    scope.require(n > 0 and len(keys) + count(latest["mismatchedPairs"], n)
                  + count(latest["unresolvedPairs"], n) == n
                  and count(latest["rowsScanned"], dump.MAX_ROWS) > 0)
    qs, ms = set(), set()
    for key, row in history.items():
        scope.require(isinstance(row, dict) and set(row) == {
            "wikidataId", "musicbrainzId", "firstObserved", "lastObserved"})
        q, m = row["wikidataId"], row["musicbrainzId"]
        scope.require(key == pair_key(q, m)
                      and day(row["firstObserved"]) <= day(row["lastObserved"]) <= observed)
        if key in keys:
            scope.require(day(row["lastObserved"]) == observed
                          and q not in qs and m not in ms)
            qs.add(q)
            ms.add(m)


def incorporate(prior, report, *, today, input_sha):
    """Replace the current snapshot; keep only historical matched pairs.

    An unscanned/failed report cannot alter the prior state. Absence from the
    newest scan is not a revocation: retain it in history, not in matchedKeys.
    The input hash links the report to the exact private checkpoint supplied
    by the caller; it is not an independent attestation of the checkpoint.
    """
    validate(prior)
    scope.require(type(today) is dt.date and digest(input_sha)
                  and isinstance(report, dict) and report.get("schema") == batch.SCHEMA)
    private_flags(report)
    scope.require(report.get("scanned") is True and digest(report.get("sourceSha256")))
    n = count(report.get("candidatePairs"), dump.MAX_TARGETS)
    rows = count(report.get("rowsScanned"), dump.MAX_ROWS)
    found = count(report.get("targetsFound"), n)
    conflicts = count(report.get("conflictingTargets"), found)
    mismatched = count(report.get("mismatchedPairs"), n)
    unresolved = count(report.get("unresolvedPairs"), n)
    matches = report.get("matchedPairs")
    scope.require(isinstance(matches, list) and 0 < n and rows > 0
                  and len(matches) + mismatched + unresolved == n
                  and len(matches) + mismatched <= found - conflicts
                  and found <= rows)
    last = prior["latest"]
    scope.require(last is None or day(last["observedOn"]) <= today)
    result = copy.deepcopy(prior)
    keys, qs, ms = set(), set(), set()
    for row in matches:
        scope.require(isinstance(row, dict) and set(row) == {
            "wikidataId", "musicbrainzId", "blockedDates"}
            and type(row["blockedDates"]) is int and row["blockedDates"] == 0)
        q, m = row["wikidataId"], row["musicbrainzId"]
        key = pair_key(q, m)
        scope.require(q not in qs and m not in ms)
        qs.add(q)
        ms.add(m)
        keys.add(key)
        old = result["history"].get(key)
        result["history"][key] = {
            "wikidataId": q, "musicbrainzId": m,
            "firstObserved": old["firstObserved"] if old else today.isoformat(),
            "lastObserved": today.isoformat()}
    result["latest"] = {"observedOn": today.isoformat(),
                        "sourceSha256": report["sourceSha256"], "inputSha256": input_sha,
                        "matchedKeys": sorted(keys), "candidatePairs": n,
                        "mismatchedPairs": mismatched, "unresolvedPairs": unresolved,
                        "rowsScanned": rows}
    if last and all(last[k] == result["latest"][k] for k in
                    ("observedOn", "sourceSha256", "inputSha256")):
        scope.require(last == result["latest"])
    validate(result)
    return result
