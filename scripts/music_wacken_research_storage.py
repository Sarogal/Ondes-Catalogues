"""Prepare Wacken discovery memory on an authenticated private Git checkout.

Caller must hold the existing production locks and supply a fresh full private
main checkout. No network, commit, push, source authentication or admission.
A preview never writes. Only explicit bootstrap can create the first state.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_wacken_private_research as memory

TARGET = "automation/concerts/intake/music-wacken-private-research.json"
MAX_BYTES = 32_000_000


def committed(repo, base):
    row = git_store.git(repo, "ls-tree", "-z", base, "--", TARGET)
    if not row:
        return None
    scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    scope.require(mode == "100644" and kind == "blob" and name.decode() == TARGET
                  and git_store.SHA.fullmatch(oid))
    size = int(git_store.git(repo, "cat-file", "-s", oid))
    scope.require(0 < size <= MAX_BYTES)
    raw = git_store.git(repo, "cat-file", "blob", oid)
    scope.require(len(raw) == size)
    return raw


def target_at(repo, raw):
    target = repo / TARGET
    for part in target.parents:
        if part != repo and repo in part.parents:
            scope.require(part.is_dir() and not part.is_symlink())
    scope.require(not target.is_symlink())
    if raw is None:
        scope.require(not target.exists())
    else:
        scope.require(target.is_file() and target.stat().st_size == len(raw)
                      and target.read_bytes() == raw)
    return target


def run(repo, base, *, source, edition, observed_on, today, document, mode="preview"):
    """Read pinned private state, prepare exact observations, optionally write locally."""
    scope.require(mode in ("preview", "bootstrap", "refresh"))
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    raw = committed(repo, base)
    target_at(repo, raw)
    if raw is None:
        scope.require(mode != "refresh")
        scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                        "--no-renames", "-1", "--format=%H", base,
                                        "--", TARGET).strip())
        prior = memory.empty()
    else:
        scope.require(mode != "bootstrap")
        prior = git_store.decode(raw)
        memory.validate(prior, today=today)
        # This store never writes an empty snapshot registry.
        scope.require(bool(prior["snapshots"]))
    updated = memory.observe(prior, source=source, edition=edition,
                             observed_on=observed_on, today=today, document=document)
    payload = git_store.encode(updated)
    scope.require(0 < len(payload) <= MAX_BYTES)
    changed = updated != prior
    # Recheck the pinned, clean worktree immediately before a possible write.
    match.check_checkout(repo, base)
    scope.require(committed(repo, base) == raw)
    target = target_at(repo, raw)
    written = mode != "preview" and changed
    if written:
        match.write_atomic(target, payload)
        scope.require(target.read_bytes() == payload)
    return {"mode": mode, "snapshotsBefore": len(prior["snapshots"]),
            "snapshotsAfter": len(updated["snapshots"]), "memoryChanged": changed,
            "localWritePerformed": written, "committed": False,
            "sourceAuthenticated": False, "admissionsAdded": 0,
            "publicationAllowed": False, "eventPublicationAllowed": False}
