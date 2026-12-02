"""Read musical admission state exclusively from a pinned Publisher Git tree.

Trust is anchored in a fresh authenticated checkout of origin/main by the
privileged Publisher. Git object IDs provide integrity, not a second signature
or protection against a compromised main writer. No collector input, local
working-tree file, arbitrary path or proposal-supplied commit is authoritative.
This helper only prepares a state envelope; it does not commit or push.
"""
import json
import re
import subprocess

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_admission_registry as registry

STATE_PATH = "automation/music/publisher-admissions.json"
CATALOGUE_PATH = "docs/grossesondes/concerts.json"
SCHEMA = "grossesondes.music.publisher-admission-storage.v1"
MAX_BYTES = 64_000_000
SHA = re.compile(r"[0-9a-f]{40}")


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            check=False, timeout=30)
    scope.require(result.returncode == 0)
    return result.stdout


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        scope.require(key not in result)
        result[key] = value
    return result


def decode(data):
    scope.require(len(data) <= MAX_BYTES)
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)


def encode(value):
    payload = (json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    scope.require(len(payload) <= MAX_BYTES)
    return payload


def pinned_main(repo, expected):
    scope.require(isinstance(expected, str) and SHA.fullmatch(expected))
    # Call only after a trusted fresh fetch/checkout under publication lock.
    # Require both refs to agree; a local uncommitted file is never read.
    for ref in ("HEAD", "refs/remotes/origin/main"):
        scope.require(git(repo, "rev-parse", "--verify", ref).decode().strip() == expected)
    scope.require(git(repo, "rev-parse", "--is-shallow-repository").strip() == b"false")
    return expected


def blob_at(repo, commit, path):
    scope.require(SHA.fullmatch(commit) and path in (STATE_PATH, CATALOGUE_PATH))
    row = git(repo, "ls-tree", "-z", commit, "--", path)
    if not row:
        return None
    # Reject symlinks, submodules, directories and ambiguous tree records.
    scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    scope.require(mode == "100644" and kind == "blob" and name.decode() == path
                  and SHA.fullmatch(oid))
    return oid


def read_blob(repo, oid):
    scope.require(isinstance(oid, str) and SHA.fullmatch(oid))
    size = int(git(repo, "cat-file", "-s", oid))
    scope.require(0 < size <= MAX_BYTES)
    raw = git(repo, "cat-file", "blob", oid)
    scope.require(len(raw) == size)
    return decode(raw)


def prepare(repo, expected_main, *, genre_attested, allow_bootstrap=False):
    """Build deterministic state from committed public data, never proposals.

    A missing state requires explicit initial authorization. If a prior state
    was deleted on main, bootstrap is refused even with that authorization.
    The returned envelope is not yet a committed or authenticated state.
    """
    base = pinned_main(repo, expected_main)
    cat_oid = blob_at(repo, base, CATALOGUE_PATH)
    scope.require(cat_oid is not None)
    catalogue = read_blob(repo, cat_oid)
    state_oid = blob_at(repo, base, STATE_PATH)
    if state_oid is None:
        scope.require(allow_bootstrap is True)
        history = git(repo, "log", "--first-parent", "-1", "--format=%H",
                      base, "--", STATE_PATH)
        scope.require(not history.strip())
        prior = registry.empty()
    else:
        stored = read_blob(repo, state_oid)
        scope.require(isinstance(stored, dict) and stored.get("schema") == SCHEMA
                      and stored.get("eventPublicationAllowed") is False)
        observed = stored.get("sourceCommit")
        observed_blob = stored.get("sourceCatalogueBlob")
        scope.require(isinstance(observed, str) and SHA.fullmatch(observed)
                      and isinstance(observed_blob, str) and SHA.fullmatch(observed_blob))
        git(repo, "merge-base", "--is-ancestor", observed, base)
        scope.require(blob_at(repo, observed, CATALOGUE_PATH) == observed_blob)
        prior = stored.get("registry")
        registry.unpack(prior)
        # Bind to the previously observed committed catalogue; no private
        # report or worktree mutation may substitute an alleged source.
    updated = registry.advance(prior, catalogue, genre_attested=genre_attested)
    if state_oid is not None and observed_blob == cat_oid and updated == prior:
        return stored
    return {"schema": SCHEMA, "sourceCommit": base,
            "sourceCatalogueBlob": cat_oid, "registry": updated,
            "eventPublicationAllowed": False}
