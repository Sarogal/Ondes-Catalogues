"""Read committed lane inputs before any shared lease is acquired.

This check is not authorization. The future trusted runner must use dedicated
clean authenticated checkouts, acquire a remote lease and enforce the lane's
hard timeout. All participating lanes must switch together before production
activation. Refuse stale snapshots, uninitialized or missing memories.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import musicbrainz_batch_pilot_storage as batch
from scripts import music_wikidata_shared_gate_storage as shared
from scripts import music_pilot_memory_bootstrap as memories
from scripts import music_international_publisher_pilot as publisher
from scripts import music_wikidata_hold_audit as audit
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_shared_gate as gate

PUBLIC_ORIGINS = {"https://github.com/Sarogal/Ondes-Catalogues",
                  "https://github.com/Sarogal/Ondes-Catalogues.git"}


def committed_report(public_repo, public_base, private_repo, private_base, *, now):
    public_repo, private_repo = Path(public_repo).resolve(), Path(private_repo).resolve()
    scope.require(public_repo != private_repo)
    scope.require(git_store.git(public_repo, "remote", "get-url", "origin")
                  .decode().strip() in PUBLIC_ORIGINS)
    match.check_checkout(private_repo, private_base)
    scope.require(remote.remote_head(public_repo) == public_base
                  and remote.remote_head(private_repo) == private_base)
    reciprocal = publisher.load(public_repo, public_base)
    raw = match.committed_bytes(private_repo, private_base, match.SOURCE)
    names = match.committed_bytes(private_repo, private_base, match.NAME_RESEARCH)
    scope.require(raw is not None and names is not None)
    discovery = git_store.decode(raw)
    names = git_store.decode(names)
    batch_state, _ = batch.load(private_repo, private_base)
    shared_state, _ = shared.load(private_repo, private_base)
    memories.single_load(private_repo, private_base)
    report = audit.assess(discovery, names, reciprocal, batch_state["pilot"],
                          shared_state, now=now)
    # Detect movement during the preflight; the future lease CAS protects
    # the private head again, but is not a cross-repository transaction.
    scope.require(remote.remote_head(public_repo) == public_base
                  and remote.remote_head(private_repo) == private_base)
    return report


def decision(report, lane, *, now):
    """Report a hypothetical lane choice, never confer network authority."""
    scope.require(lane in gate.LANES and report["networkQualificationAllowed"] is False
                  and report["eventPublicationAllowed"] is False
                  and report["schema"] == "grossesondes.music.wikidata-hold-audit.v1")
    blockers = report["blockers"]
    scope.require(isinstance(blockers, list)
                  and all(isinstance(b, str) for b in blockers))
    until = gate.clock.timestamp(report["nextKnownAllowedAt"])
    now = gate.clock.timestamp(now)
    ready = not blockers and now >= until
    return {"lane": lane, "status": "would_acquire" if ready else "held",
            "fallback": ("offline_seed_refresh" if lane == "discovery"
                         else "preserve_private_memory"),
            "nextKnownAllowedAt": until,
            "networkQualificationAllowed": False, "eventPublicationAllowed": False}
