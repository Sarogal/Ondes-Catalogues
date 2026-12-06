"""Same-job controller for the first manual private batch.

No CLI, schedule or production activation. A future trusted workflow MUST
hold both the existing Publisher and legacy private-intake concurrency
locks, and coordinate legacy network consumers with the shared hold before
calling this controller. Never restore a receipt or execute a persisted
ticket. The workflow supplies only the reviewed dated official download
and temporary keyring, not a caller-provided digest or arbitrary archive.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_batch_qualification import MAX_BATCH_IDS
from scripts import music_wikidata_common_preview as preview
from scripts import music_wikidata_protected_batch as batch


def download_readiness(public_repo, public_base, private_repo, private_base, *, now):
    """Read-only precheck; never authorizes a request or authenticates an archive.

    A memory-only plan cannot select a batch; the candidate count is
    hypothetical and the full signed-archive preflight must still run later.
    """
    report = preview.run(public_repo, public_base, private_repo, private_base,
                         now=now)
    scope.require(report["archiveAuthenticated"] is False
                  and report["reservationWritten"] is False
                  and report["networkQualificationAllowed"] is False
                  and report["eventPublicationAllowed"] is False
                  and report["status"] in ("held", "recovery_only", "would_select", "not_due")
                  and type(report["candidateCount"]) is int
                  and 0 <= report["candidateCount"] <= MAX_BATCH_IDS)
    ready = (report["status"] in ("would_select", "not_due")
             and not report["blockers"] and report["candidateCount"] > 0
             and now >= report["nextKnownAllowedAt"])
    return {"downloadReady": ready,
            "nextKnownAllowedAt": report["nextKnownAllowedAt"],
            "candidateCount": report["candidateCount"],
            "planningStatus": report["status"]}


def run(public_repo, public_base, private_repo, private_base, *,
        archive_dir, keyring, clock, observe_hold=None):
    """Authenticate, select, reserve remotely and complete in one process.

    Do not execute another lane or recover an old reservation on a failed
    preflight. A failure after reservation preserves the remote ticket.
    Only aggregate outcomes are returned. The eventual workflow must
    suppress exception details and never upload private output.
    """
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    folder = Path(archive_dir).resolve()
    sha = preview.verified_archive(folder, keyring, now=clock())
    report = preview.run(public, public_base, private, private_base,
                         now=clock(), archive_sha=sha)
    scope.require(report["archiveAuthenticated"] is True
                  and report["reservationWritten"] is False
                  and report["networkQualificationAllowed"] is False
                  and report["eventPublicationAllowed"] is False)
    if not (report["status"] == "would_select"
            and report["lane"] == "batch_qualification"
            and report["archiveMatchesScreening"] is True
            and not report["blockers"]):
        return {"status": "not_due", "candidateCount": 0,
                "qualifiedProofCount": 0, "reservationWritten": False,
                "eventPublicationAllowed": False}
    scope.require(type(report["candidateCount"]) is int
                  and 1 <= report["candidateCount"] <= MAX_BATCH_IDS)
    receipt = batch.acquire(public, public_base, private, private_base,
                            archive=folder/"artist.tar.xz",
                            archive_date=preview.ARCHIVE_DATE,
                            expected_sha=sha, clock=clock)
    if receipt is None:
        return {"status": "not_due", "candidateCount": 0,
                "qualifiedProofCount": 0, "reservationWritten": False,
                "eventPublicationAllowed": False}
    result = receipt.execute(clock=clock, observe_hold=observe_hold)
    scope.require(result["status"] in ("held", "completed")
                  and type(result["candidateCount"]) is int
                  and type(result["qualifiedProofCount"]) is int
                  and 0 <= result["qualifiedProofCount"] <= result["candidateCount"] <= MAX_BATCH_IDS
                  and result["candidateCount"] > 0
                  and (result["status"] != "held" or result["qualifiedProofCount"] == 0)
                  and result["eventPublicationAllowed"] is False)
    return {"status": result["status"], "candidateCount": result["candidateCount"],
            "qualifiedProofCount": result["qualifiedProofCount"],
            "reservationWritten": True, "eventPublicationAllowed": False}
