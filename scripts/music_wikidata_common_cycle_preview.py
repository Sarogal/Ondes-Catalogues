"""Read-only rehearsal joining recovery, renewable archives and common planning.

No workflow, artist request, lease acquisition or state write. The caller
must use authenticated committed checkouts, isolated temporary directories
and a pinned-key keyring. Archive preparation is optional and never grants
authority. If a memory refresh is needed, stop the cycle; a future writer
must commit it and start a fresh preflight on the new private head.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_private_recovery as recovery
from scripts import music_wikidata_common_preview as preview
from scripts import musicbrainz_dated_bundle as bundle
from scripts import musicbrainz_coherent_refresh as refresh


def run(public_repo, public_base, private_repo, private_base, *, clock,
        archive_dir=None, keyring=None):
    scope.require(callable(clock) and (archive_dir is None) == (keyring is None))
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    now = recovery.gate.clock.timestamp(clock())
    result = {"status": "not_due", "lane": None, "recovery": None,
              "archiveAuthenticated": False, "archiveFetched": False,
              "refreshRequired": False, "changedMemoryFiles": 0,
              "candidateCount": 0, "nextKnownAllowedAt": 0,
              "reservationWritten": False, "historyWritten": False,
              "networkQualificationAllowed": False, "eventPublicationAllowed": False}

    def unchanged():
        preview.match.check_checkout(private, private_base)
        scope.require(recovery.remote.remote_head(public) == public_base
                      and recovery.remote.remote_head(private) == private_base)

    def finish(status, **fields):
        unchanged()
        return dict(result, status=status, **fields)

    held = recovery.run(public, public_base, private, private_base, now=now, preview=True)
    scope.require(held["reservationCleared"] is False
                  and held["networkQualificationAllowed"] is False
                  and held["eventPublicationAllowed"] is False)
    result["nextKnownAllowedAt"] = held["nextKnownAllowedAt"]
    if held["status"] in ("held", "would_recover", "requires_separate_recovery"):
        return finish(held["status"], recovery=held["recovery"])
    scope.require(held["status"] == "not_due")

    plan = preview.run(public, public_base, private, private_base, now=now)
    scope.require(plan["archiveAuthenticated"] is False
                  and plan["reservationWritten"] is False
                  and plan["networkQualificationAllowed"] is False
                  and plan["eventPublicationAllowed"] is False)
    result["nextKnownAllowedAt"] = max(result["nextKnownAllowedAt"], plan["nextKnownAllowedAt"])
    if plan["status"] in ("held", "recovery_only") or plan["blockers"]:
        return finish("held")
    scope.require(plan["status"] in ("would_select", "not_due"))
    if archive_dir is None:
        return finish(plan["status"], lane=plan["lane"], candidateCount=plan["candidateCount"])

    folder, keys = Path(archive_dir).resolve(), Path(keyring).resolve()
    # Do not let archive or GPG side effects touch either checkout.
    for path in (folder, keys):
        scope.require(all(path != repo and repo not in path.parents
                          and path not in repo.parents for repo in (public, private)))
    scope.require(folder != keys and folder not in keys.parents and keys not in folder.parents)
    day = preview.store.pilot.scheduler.day_for(now)
    raw = preview.match.committed_bytes(private, private_base, preview.match.SOURCE)
    scope.require(raw is not None)
    if not preview.match.research.hints(preview.git_store.decode(raw), today=day):
        return finish("no_refresh_candidates")
    unchanged()
    metadata = bundle.fetch(folder, keys, clock=clock)
    scope.require(metadata["archiveAuthenticated"] is True
                  and metadata["eventPublicationAllowed"] is False)
    result.update(archiveAuthenticated=True, archiveFetched=True)
    current = recovery.gate.clock.timestamp(clock())
    scope.require(current >= now)
    day = preview.store.pilot.scheduler.day_for(current)
    date = bundle.fresh_date(metadata["snapshot"], day)
    scope.require(date.isoformat() == metadata["archiveDate"])
    unchanged()
    scanned = refresh.run(private, private_base, folder/"artist.tar.xz",
                          metadata["sourceSha256"], today=day, mode="preview")
    scope.require(scanned["mode"] == "preview" and scanned["historyWritten"] is False
                  and scanned["eventPublicationAllowed"] is False
                  and type(scanned["changedFiles"]) is int and 0 <= scanned["changedFiles"] <= 2)
    final = recovery.gate.clock.timestamp(clock())
    scope.require(final >= current and preview.store.pilot.scheduler.day_for(final) == day)
    bundle.fresh_date(metadata["snapshot"], day)
    if scanned["changedFiles"]:
        return finish("refresh_required", refreshRequired=True,
                      changedMemoryFiles=scanned["changedFiles"])
    unchanged()
    plan = preview.run(public, public_base, private, private_base, now=final,
                       archive_sha=metadata["sourceSha256"])
    scope.require(plan["archiveAuthenticated"] is True and plan["archiveMatchesScreening"] is True
                  and plan["reservationWritten"] is False
                  and plan["networkQualificationAllowed"] is False
                  and plan["eventPublicationAllowed"] is False)
    result["nextKnownAllowedAt"] = max(result["nextKnownAllowedAt"], plan["nextKnownAllowedAt"])
    return finish(plan["status"], lane=plan["lane"], candidateCount=plan["candidateCount"],
                  recovery=plan["recovery"])
