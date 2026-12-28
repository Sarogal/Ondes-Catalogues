"""Prepare Summer Breeze discovery memory on an authenticated private Git checkout.

Caller must hold the existing production locks and supply a fresh full private
main checkout. No network, commit, push, source authentication or admission.
A preview never writes. Only explicit bootstrap can create the first state.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_summer_breeze_private_research as memory

TARGET = "automation/concerts/intake/music-summer-breeze-private-research.json"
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


def prior(repo, base, *, today):
    """Read an existing committed history, refusing deleted or empty memory."""
    raw = committed(repo, base)
    if raw is None:
        scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                        "--no-renames", "-1", "--format=%H", base,
                                        "--", TARGET).strip())
        state = memory.empty()
    else:
        state = git_store.decode(raw)
        memory.validate(state, today=today)
        scope.require(bool(state["snapshots"]))
    return raw, state


def validate_addition(repo, base, payload, *, today):
    """Only one same-day observation may be added per committed checkpoint."""
    raw, old = prior(repo, base, today=today)
    scope.require(type(payload) is bytes and 0 < len(payload) <= MAX_BYTES)
    new = git_store.decode(payload)
    memory.validate(new, today=today)
    before, after = old["snapshots"], new["snapshots"]
    added = set(after) - set(before)
    scope.require(len(added) == 1 and all(after.get(k) == v for k, v in before.items())
                  and all(after[k]["observedOn"] == today.isoformat() for k in added))
    return raw


def run(repo, base, *, source, edition, observed_on, today, document, mode="preview"):
    """Read pinned private state, prepare exact observations, optionally write locally."""
    scope.require(mode in ("preview", "bootstrap", "refresh"))
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    raw, previous = prior(repo, base, today=today)
    target_at(repo, raw)
    scope.require((raw is None or mode != "bootstrap") and (raw is not None or mode != "refresh"))
    updated = memory.observe(previous, source=source, edition=edition,
                             observed_on=observed_on, today=today, document=document)
    payload = git_store.encode(updated)
    scope.require(0 < len(payload) <= MAX_BYTES)
    changed = updated != previous
    # Recheck the pinned, clean worktree immediately before a possible write.
    match.check_checkout(repo, base)
    scope.require(committed(repo, base) == raw)
    target = target_at(repo, raw)
    written = mode != "preview" and changed
    if written:
        match.write_atomic(target, payload)
        scope.require(target.read_bytes() == payload)
    return {"mode": mode, "snapshotsBefore": len(previous["snapshots"]),
            "snapshotsAfter": len(updated["snapshots"]), "memoryChanged": changed,
            "localWritePerformed": written, "committed": False,
            "sourceAuthenticated": False, "admissionsAdded": 0,
            "publicationAllowed": False, "eventPublicationAllowed": False}
