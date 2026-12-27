"""Local staging on a clean, pinned private checkout. No commit/push or network.

The caller must hold the production locks. A report remains candidate data,
including when obtained with the bounded HTTPS client.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_booking_roster_memory as memory

TARGET = match.BOOKING_ROSTER_TARGET
MAX_BYTES = 16_000_000


def run(repo, base, *, report, today, mode="preview"):
    scope.require(mode in ("preview", "bootstrap", "refresh"))
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    raw = match.committed_bytes(repo, base, TARGET)
    match.check_target(repo, raw, TARGET)
    if raw is None:
        scope.require(mode != "refresh")
        scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                        "--no-renames", "-1", "--format=%H", base,
                                        "--", TARGET).strip())
        prior = memory.empty()
    else:
        scope.require(mode != "bootstrap" and len(raw) <= MAX_BYTES)
        prior = git_store.decode(raw)
        memory.validate(prior, today=today)
        scope.require(bool(prior["snapshots"]))
    updated = memory.observe(prior, report, today=today)
    payload = git_store.encode(updated)
    scope.require(0 < len(payload) <= MAX_BYTES)
    changed = updated != prior
    match.check_checkout(repo, base)
    scope.require(match.committed_bytes(repo, base, TARGET) == raw)
    target = match.check_target(repo, raw, TARGET)
    written = mode != "preview" and changed
    if written:
        match.write_atomic(target, payload)
        scope.require(target.read_bytes() == payload)
    return {"mode": mode, "snapshotsBefore": len(prior["snapshots"]),
            "snapshotsAfter": len(updated["snapshots"]), "memoryChanged": changed,
            "localWritePerformed": written, "committed": False,
            "sourceAuthenticated": False, "admissionsAdded": 0,
            "publicationAllowed": False, "eventPublicationAllowed": False}
