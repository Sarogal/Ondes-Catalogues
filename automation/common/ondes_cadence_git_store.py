"""Offline Git-backed per-origin cadence store pilot.

Uses an already provisioned, trusted remote and disposable private local Git
object database. Not a production backend: no shared clock or remote
configuration is provisioned. One store instance per runner, no concurrent
calls using the same local repository. No force push, no rebase, no automatic
initialization or deletion of refs. Git errors/ambiguity never grant a lease.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from time import monotonic_ns

from ondes_origin_cadence import validate

PREFIX = "refs/heads/state/ondes-cadence/"
SCHEMA = "ondes.origin-cadence.git-pilot.v1"
FILE = "cadence.json"
MAX_BYTES = 4096
MAX_ORIGINS = 16
SHA = re.compile(r"[0-9a-f]{40}\Z")


class GitStoreError(RuntimeError):
    pass


def ref_for(key):
    if not isinstance(key, str) or not 1 <= len(key) <= 1024:
        raise ValueError("Invalid origin key")
    return PREFIX + hashlib.sha256(key.encode("utf-8")).hexdigest()


def encode(key, state):
    validate(state)
    data = {"schema": SCHEMA, "originDigest": ref_for(key).rsplit("/", 1)[1],
            "state": state}
    raw = (json.dumps(data, sort_keys=True, separators=(",", ":"),
                      allow_nan=False) + "\n").encode("ascii")
    if len(raw) > MAX_BYTES:
        raise GitStoreError("Cadence state exceeds cap")
    return raw


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GitStoreError("Duplicate cadence field")
        result[key] = value
    return result


class GitOriginStore:
    """Reference CAS transport. A normal push can only advance the read ref.

    Use a trusted remote named origin, with deletion/force-push forbidden,
    restricted writers and pre-provisioned origin refs. A trusted clock is
    explicitly injected; local wall clocks are only suitable for tests.
    """
    def __init__(self, repo, *, keys, clock):
        self.repo = Path(repo).resolve()
        if (not isinstance(keys, (list, tuple, set, frozenset))
                or not 1 <= len(keys) <= MAX_ORIGINS or not callable(clock)):
            raise ValueError("Invalid bounded pilot configuration")
        self.refs = {key: ref_for(key) for key in keys}
        self.clock = clock
        self._metrics = {"localCommands": 0, "remoteCommands": 0,
                         "failedCommands": 0, "remoteElapsedNs": 0,
                         "localElapsedNs": 0}
        if self.git("rev-parse", "--show-object-format").strip() != b"sha1":
            raise GitStoreError("Unsupported Git object format")

    def metrics(self):
        """Aggregate process-local counts and time; no URLs, refs or tokens."""
        return dict(self._metrics)

    def git(self, *args, data=None):
        remote = args[0] in ("ls-remote", "fetch", "push")
        prefix = "remote" if remote else "local"
        started = monotonic_ns()
        self._metrics[prefix + "Commands"] += 1
        try:
            try:
                result = subprocess.run(
                    ["git", "-C", str(self.repo), *args], input=data,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    timeout=30, check=False)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise GitStoreError("Cadence Git operation unavailable") from exc
            if result.returncode:
                raise GitStoreError("Cadence Git operation not confirmed")
            return result.stdout
        except GitStoreError:
            self._metrics["failedCommands"] += 1
            raise
        finally:
            self._metrics[prefix + "ElapsedNs"] += max(0, monotonic_ns() - started)

    @staticmethod
    def sha(raw):
        value = raw.decode("ascii").strip()
        if not SHA.fullmatch(value):
            raise GitStoreError("Invalid cadence revision")
        return value

    def remote_head(self, ref):
        raw = self.git("ls-remote", "--exit-code", "--refs", "origin", ref)
        parts = raw.decode("ascii").split()
        if len(parts) != 2 or parts[1] != ref:
            raise GitStoreError("Missing or ambiguous cadence ref")
        return self.sha(parts[0].encode("ascii"))

    def read_at(self, key, revision):
        row = self.git("ls-tree", "-z", revision)
        if not row.endswith(b"\x00") or row.count(b"\x00") != 1:
            raise GitStoreError("Unexpected cadence tree")
        try:
            meta, name = row[:-1].split(b"\t", 1)
            mode, kind, oid = meta.decode("ascii").split()
        except ValueError as exc:
            raise GitStoreError("Invalid cadence tree") from exc
        if mode != "100644" or kind != "blob" or name != FILE.encode("ascii"):
            raise GitStoreError("Unexpected cadence path")
        oid = self.sha(oid.encode("ascii"))
        size = int(self.git("cat-file", "-s", oid))
        if not 0 < size <= MAX_BYTES:
            raise GitStoreError("Cadence state exceeds cap")
        raw = self.git("cat-file", "blob", oid)
        if len(raw) != size:
            raise GitStoreError("Incomplete cadence state")
        record = json.loads(raw.decode("ascii"), object_pairs_hook=unique_object)
        if (not isinstance(record, dict)
                or set(record) != {"schema", "originDigest", "state"}
                or record["schema"] != SCHEMA
                or record["originDigest"] != ref_for(key).rsplit("/", 1)[1]):
            raise GitStoreError("Unexpected cadence envelope")
        state = record["state"]
        validate(state)
        if state is None:
            # Empty state is only legal in the pre-provisioned genesis commit.
            if self.git("rev-list", "--parents", "-n", "1", revision).split() != [revision.encode("ascii")]:
                raise GitStoreError("Cadence state reset refused")
        return state

    def transact(self, key, transition):
        ref = self.refs.get(key)
        if ref is None:
            raise GitStoreError("Origin not provisioned for pilot")
        base = self.remote_head(ref)
        self.git("fetch", "--no-tags", "--no-recurse-submodules", "origin", ref)
        if self.sha(self.git("rev-parse", "FETCH_HEAD")) != base:
            raise GitStoreError("Cadence ref moved during read")
        state = self.read_at(key, base)
        updated, result = transition(state, self.clock())
        if updated is None:
            return result
        raw = encode(key, updated)
        blob = self.sha(self.git("hash-object", "-w", "--stdin", data=raw))
        tree = self.sha(self.git("mktree", data=(
            "100644 blob " + blob + "\t" + FILE + "\n").encode("ascii")))
        head = self.sha(self.git("commit-tree", tree, "-p", base,
                                 "-m", "data(ondes): cadence transition"))
        if self.remote_head(ref) != base:
            raise GitStoreError("Cadence ref changed before commit")
        # No force: two commits from the same parent cannot both fast-forward.
        self.git("push", "origin", head + ":" + ref)
        if self.remote_head(ref) != head or self.read_at(key, head) != updated:
            raise GitStoreError("Cadence write/readback not confirmed")
        return result
