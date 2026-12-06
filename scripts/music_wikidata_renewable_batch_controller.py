"""Private Wikidata batch using an independently authenticated dated archive.

Inactive until a trusted orchestrator holds both existing locks, drains
legacy writers and supplies isolated temporary storage and pinned GPG keys.
Optional protected same-lot admissions, no event publication, fallback or replay.
A changed discovery checkpoint requires coherent private memory refresh.
"""
import hashlib
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_batch_qualification import MAX_BATCH_IDS
from scripts import music_wikidata_first_batch_controller as first
from scripts import musicbrainz_dated_bundle as bundle
from scripts import musicbrainz_match_history as history

preview, batch = first.preview, first.batch


def coherent(repo, base, *, sha, day):
    """Match both committed memories to the exact current discovery input."""
    blobs = [preview.match.committed_bytes(repo, base, p) for p in
             (preview.match.SOURCE, preview.match.TARGET, preview.match.GENRE_TARGET)]
    scope.require(all(raw is not None for raw in blobs))
    source, raw_history, raw_screen = blobs
    h, g = map(preview.git_store.decode, (raw_history, raw_screen))
    history.validate(h)
    preview.snapshot.validate(g)
    latest, report = h["latest"], g["report"]
    if latest is None:
        return False
    observed = history.day(latest["observedOn"])
    scope.require(observed <= day)
    return (0 <= (day-observed).days <= 7
            and latest["observedOn"] == report["observedOn"]
            and latest["sourceSha256"] == report["sourceSha256"] == sha
            and latest["inputSha256"] == g["inputSha256"] == hashlib.sha256(source).hexdigest()
            and latest["candidatePairs"] == report["candidatePairs"]
            and latest["rowsScanned"] == report["rowsScanned"]
            and len(latest["matchedKeys"]) == report["matchedPairsCount"]
            and all(history.pair_key(row["wikidataId"], row["musicbrainzId"]) in
                    set(latest["matchedKeys"]) for row in report["privateCandidates"]))


def run(public_repo, public_base, private_repo, private_base, *,
        archive_dir, keyring, snapshot, clock, mode="preview", observe_hold=None, bulk_admissions=False):
    """Reauthenticate archive, preflight committed memories, optionally execute once."""
    scope.require(mode in ("preview", "qualify") and callable(clock)
                  and type(bulk_admissions) is bool and (not bulk_admissions or mode=="qualify"))
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    folder, keys = Path(archive_dir).resolve(), Path(keyring).resolve()
    for path in (folder, keys):
        scope.require(all(path != repo and repo not in path.parents
                          and path not in repo.parents for repo in (public, private)))
    scope.require(folder != keys and folder not in keys.parents and keys not in folder.parents)
    now = batch.gate.clock.timestamp(clock())
    result = {"status":"not_due", "candidateCount":0, "qualifiedProofCount":0,
              "archiveAuthenticated":False, "reservationWritten":False,
              "eventPublicationAllowed":False}
    ready = first.download_readiness(public, public_base, private, private_base, now=now)
    if not ready["downloadReady"]:
        return dict(result, status="held" if ready["planningStatus"] in
                    ("held", "recovery_only") else "not_due")
    day = batch.scheduler.day_for(now)
    date = bundle.fresh_date(snapshot, day)
    sha = bundle.signed_digest(folder, keys, snapshot=snapshot, now=now)
    archive = folder/"artist.tar.xz"
    scope.require(archive.is_file() and not archive.is_symlink()
                  and 0 < archive.stat().st_size <= bundle.dump.MAX_COMPRESSED
                  and bundle.dump.digest(archive) == sha)
    result["archiveAuthenticated"] = True
    at = batch.gate.clock.timestamp(clock())
    scope.require(at >= now and batch.scheduler.day_for(at) == day)
    if not coherent(private, private_base, sha=sha, day=day):
        return dict(result, status="refresh_required")
    report = preview.run(public, public_base, private, private_base, now=at, archive_sha=sha)
    scope.require(report["archiveAuthenticated"] is True
                  and report["reservationWritten"] is False
                  and report["networkQualificationAllowed"] is False
                  and report["eventPublicationAllowed"] is False)
    if not (report["status"] == "would_select" and report["lane"] == "batch_qualification"
            and report["archiveMatchesScreening"] is True and not report["blockers"]):
        return result
    scope.require(type(report["candidateCount"]) is int and 1 <= report["candidateCount"] <= MAX_BATCH_IDS)
    if mode == "preview":
        return dict(result,status="would_qualify",candidateCount=report["candidateCount"])

    def same_day_clock():
        current = batch.gate.clock.timestamp(clock())
        scope.require(current >= at and batch.scheduler.day_for(current) == day)
        return current

    receipt = batch.acquire(public, public_base, private, private_base,
                            archive=archive, archive_date=date, expected_sha=sha,
                            clock=same_day_clock)
    if receipt is None:
        return result
    completed = receipt.execute(clock=same_day_clock, observe_hold=observe_hold,
                                **({"bulk_admissions":True} if bulk_admissions else {}))
    scope.require(completed["status"] in ("held","completed")
                  and type(completed["candidateCount"]) is int
                  and type(completed["qualifiedProofCount"]) is int
                  and 0 <= completed["qualifiedProofCount"] <= completed["candidateCount"] <= MAX_BATCH_IDS
                  and completed["candidateCount"] > 0
                  and (completed["status"] != "held" or completed["qualifiedProofCount"] == 0)
                  and completed["eventPublicationAllowed"] is False)
    metrics = {}
    if bulk_admissions:
        count = completed.get("durableAdmissionsAdded")
        scope.require(type(count) is int and 0 <= count <= completed["qualifiedProofCount"])
        metrics["durableAdmissionsAdded"] = count
    return dict(result,status=completed["status"],candidateCount=completed["candidateCount"],
                qualifiedProofCount=completed["qualifiedProofCount"],reservationWritten=True, **metrics)
