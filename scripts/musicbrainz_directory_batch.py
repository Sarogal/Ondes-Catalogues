"""Offline batch cross-check of private directory hints against a verified dump.

This adapter neither authenticates an identity nor admits a genre or event.
The caller must obtain the expected digest from the independently verified
official signed manifest. No network, private names, or private IDs in output.
"""
from scripts import concert_artist_scope_contract as scope
from scripts import music_international_directory_intake as intake
from scripts import musicbrainz_artist_dump as dump
from scripts import music_international_admission_contract as contract

SCHEMA = "grossesondes.music.musicbrainz-directory-batch.v1"


def reconcile(index, *, today, archive, expected_sha):
    return reconcile_pairs(intake.hints(index, today=today), archive=archive,
                           expected_sha=expected_sha)


def reconcile_pairs(candidates, *, archive, expected_sha):
    """Cross-check bounded, one-to-one public ID hints; never admit artists."""
    scope.require(isinstance(candidates, list) and len(candidates) <= dump.MAX_TARGETS)
    expected = {}
    qids = set()
    for row in candidates:
        scope.require(isinstance(row, dict))
        mid, qid = row.get("musicbrainzId"), row.get("wikidataId")
        scope.require(contract.mbid(mid) and contract.qid(qid)
                      and mid not in expected and qid not in qids)
        expected[mid] = qid
        qids.add(qid)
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
