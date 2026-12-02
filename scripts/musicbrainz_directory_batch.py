"""Offline batch cross-check of private directory hints against a verified dump.

This adapter neither authenticates an identity nor admits a genre or event.
The caller must obtain the expected digest from the independently verified
official signed manifest. No network, private names, or private IDs in output.
"""
from scripts import concert_artist_scope_contract as scope
from scripts import music_international_directory_intake as intake
from scripts import musicbrainz_artist_dump as dump

SCHEMA = "grossesondes.music.musicbrainz-directory-batch.v1"


def reconcile(index, *, today, archive, expected_sha):
    candidates = intake.hints(index, today=today)
    expected = {row["musicbrainzId"]: row["wikidataId"] for row in candidates}
    # Refuse oversize input rather than silently dropping a suffix or
    # repeatedly downloading the same archive for overlapping slices.
    scope.require(len(expected) == len(candidates) <= dump.MAX_TARGETS)
    result = {"schema": SCHEMA, "candidatePairs": len(expected),
              "scanned": False, "sourceSha256": None, "rowsScanned": 0,
              "targetsFound": 0, "conflictingTargets": 0, "matchedPairs": [],
              "mismatchedPairs": 0, "unresolvedPairs": len(expected),
              "identityAuthenticated": False, "genreAuthenticated": False,
              "eventPublicationAllowed": False}
    if not expected:
        return result
    report = dump.scan(archive, set(expected), expected_sha)
    matched = []
    mismatch = 0
    for row in report["identities"]:
        mid, qid = row["musicbrainzId"], row["wikidataId"]
        if expected[mid] == qid:
            matched.append({"musicbrainzId": mid, "wikidataId": qid,
                            "blockedDates": 0})
        else:
            mismatch += 1
    result.update(scanned=True, sourceSha256=report["sourceSha256"],
                  rowsScanned=report["rowsScanned"],
                  targetsFound=report["targetsFound"],
                  conflictingTargets=report["conflictingTargets"],
                  matchedPairs=sorted(matched, key=lambda row: (
                      row["wikidataId"], row["musicbrainzId"])),
                  mismatchedPairs=mismatch,
                  unresolvedPairs=len(expected) - len(matched) - mismatch)
    return result
