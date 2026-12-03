"""Private committed storage for the common Wikidata operation gate.

No network, credential handling, commits, pushes or production activation.
An authorized orchestrator must serialize all lanes, authenticate both the
checkout and existing external holds, commit/push the lease before I/O and
read it back under the common lock. A locally prepared lease is NOT authority
to make a request. Only the originating job may finish its committed lease.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_shared_gate as gate

TARGET = "automation/concerts/intake/music-wikidata-shared-gate.json"
MAX_BYTES = 16_384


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
    for part in reversed(target.parents):
        if part == repo or repo not in part.parents:
            continue
        scope.require(part.is_dir() and not part.is_symlink())
    scope.require(not target.is_symlink())
    if raw is None:
        scope.require(not target.exists())
    else:
        scope.require(target.is_file() and target.stat().st_size == len(raw)
                      and target.read_bytes() == raw)
    return target


def load(repo, base, *, allow_bootstrap=False):
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    raw = committed(repo, base)
    target_at(repo, raw)
    if raw is None:
        scope.require(allow_bootstrap is True
                      and not git_store.git(repo, "log", "--first-parent", "--full-history",
                                            "--no-renames", "-1", "--format=%H", base,
                                            "--", TARGET).strip())
        state = gate.empty()
    else:
        state = git_store.decode(raw)
    gate.validate(state)
    return state, raw


def write(repo, base, raw, state):
    repo = Path(repo).resolve()
    gate.validate(state)
    payload = git_store.encode(state)
    scope.require(len(payload) <= MAX_BYTES)
    match.check_checkout(repo, base)
    scope.require(committed(repo, base) == raw)
    match.write_atomic(target_at(repo, raw), payload)


def bootstrap(repo, base):
    """Explicitly create an empty gate, never reset existing history."""
    state, raw = load(repo, base, allow_bootstrap=True)
    scope.require(raw is None)
    write(repo, base, raw, state)


def reserve(repo, base, lane, *, now, external_hold_until, preview=True):
    """Prepare a reservation locally; no implicit bootstrap and no I/O."""
    scope.require(type(preview) is bool)
    state, raw = load(repo, base)
    updated, ticket = gate.reserve(state, lane, now=now,
                                   external_hold_until=external_hold_until)
    if ticket is not None and not preview:
        write(repo, base, raw, updated)
    return ticket


def finish(repo, base, ticket, *, now, retry_after=0):
    """Prepare a completion for the exact committed lease, in the same job."""
    state, raw = load(repo, base)
    updated = gate.finish(state, ticket, now=now, retry_after=retry_after)
    write(repo, base, raw, updated)


def abandon(repo, base, *, now):
    """Recover an expired committed lease without allowing an immediate retry."""
    state, raw = load(repo, base)
    updated = gate.abandon(state, now=now)
    write(repo, base, raw, updated)
