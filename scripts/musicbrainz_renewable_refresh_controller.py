"""Trusted private archive refresh controller; no artist API or public writes.

The future caller must own both existing intake and Publisher concurrency
locks, drain legacy writers, and supply isolated temporary directories and
a pinned-key keyring. Never activate this module directly from untrusted
workflow input. The default mode is read-only for both Git repositories.
Any subsequent qualification requires a new committed preflight. The
opt-in bulk orchestrator may perform it within the same locked job. Cross-repository checks do not replace serialization.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_lane_preflight as preflight
from scripts import musicbrainz_dated_bundle as bundle
from scripts import musicbrainz_coherent_refresh as refresh


def run(public_repo, public_base, private_repo, private_base, *,
        archive_dir, keyring, clock, mode="preview", prepared_snapshot=None):
    scope.require(mode in ("preview", "refresh") and callable(clock))
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    folder, keys = Path(archive_dir).resolve(), Path(keyring).resolve()
    for path in (folder, keys):
        scope.require(all(path != repo and repo not in path.parents
                          and path not in repo.parents for repo in (public, private)))
    scope.require(folder != keys and folder not in keys.parents and keys not in folder.parents)
    now = preflight.gate.clock.timestamp(clock())
    audit = preflight.committed_report(public, public_base, private, private_base, now=now)
    result = {"status": "held", "archiveAuthenticated": False,
              "historyWritten": False, "changedFiles": 0,
              "nextKnownAllowedAt": audit["nextKnownAllowedAt"],
              "reservationWritten": False, "networkQualificationAllowed": False,
              "eventPublicationAllowed": False, "restartPreflightRequired": False}

    def check_heads(base):
        preflight.match.check_checkout(private, base)
        scope.require(preflight.remote.remote_head(public) == public_base
                      and preflight.remote.remote_head(private) == base)

    def check_audit(at):
        current = preflight.committed_report(public, public_base, private, private_base, now=at)
        scope.require(not current["blockers"] and at >= current["nextKnownAllowedAt"]
                      and current["networkQualificationAllowed"] is False
                      and current["eventPublicationAllowed"] is False)

    if audit["blockers"] or now < audit["nextKnownAllowedAt"]:
        check_heads(private_base)
        return result
    raw = preflight.match.committed_bytes(private, private_base, preflight.match.SOURCE)
    scope.require(raw is not None)
    if not preflight.match.research.hints(preflight.git_store.decode(raw),
                                        today=preflight.gate.clock.day_for(now)):
        check_heads(private_base)
        return dict(result, status="no_refresh_candidates")
    check_heads(private_base)
    if prepared_snapshot is None:
        metadata = bundle.fetch(folder, keys, clock=clock)
    else:
        # A same-cycle caller may reuse downloaded bytes, but not its assertion
        # of authenticity: independently verify the signed manifest and hash.
        at = preflight.gate.clock.timestamp(clock())
        date = bundle.fresh_date(prepared_snapshot,preflight.gate.clock.day_for(at))
        sha = bundle.signed_digest(folder,keys,snapshot=prepared_snapshot,now=at)
        archive = folder/"artist.tar.xz"
        scope.require(archive.is_file() and not archive.is_symlink()
                      and 0 < archive.stat().st_size <= bundle.dump.MAX_COMPRESSED
                      and bundle.dump.digest(archive) == sha)
        metadata = {"snapshot":prepared_snapshot,"archiveDate":date.isoformat(),
                    "sourceSha256":sha,"archiveAuthenticated":True,
                    "eventPublicationAllowed":False}
    scope.require(metadata["archiveAuthenticated"] is True
                  and metadata["eventPublicationAllowed"] is False)
    start = preflight.gate.clock.timestamp(clock())
    scope.require(start >= now)
    day = preflight.gate.clock.day_for(start)

    def fresh_guard():
        at = preflight.gate.clock.timestamp(clock())
        scope.require(at >= start and preflight.gate.clock.day_for(at) == day
                      and bundle.fresh_date(metadata["snapshot"], day).isoformat()
                      == metadata["archiveDate"])
        check_audit(at)

    fresh_guard()
    report = refresh.run(private, private_base, folder/"artist.tar.xz",
                         metadata["sourceSha256"], today=day, mode=mode,
                         before_commit=fresh_guard if mode == "refresh" else None)
    scope.require(report["mode"] == mode and report["eventPublicationAllowed"] is False
                  and type(report["changedFiles"]) is int and 0 <= report["changedFiles"] <= 2
                  and report["historyWritten"] is (mode == "refresh" and report["changedFiles"] > 0))
    head = preflight.remote.remote_head(private)
    if report["historyWritten"]:
        scope.require(head != private_base)
        # The coherent writer already checked the exact diff, parent and
        # committed readback. Do not retry even if this postcheck refuses.
    else:
        scope.require(head == private_base)
        fresh_guard()
    check_heads(head)
    return dict(result, status=("refreshed" if report["historyWritten"]
                else "refresh_required" if report["changedFiles"] else "unchanged"),
                archiveAuthenticated=True, historyWritten=report["historyWritten"],
                changedFiles=report["changedFiles"],
                restartPreflightRequired=report["historyWritten"])
