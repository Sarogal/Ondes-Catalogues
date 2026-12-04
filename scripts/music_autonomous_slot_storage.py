"""Durable private Git storage of a music slot claim, not yet wired to workflows.

Only a trusted caller holding BOTH production locks may supply the authenticated
full private checkout. No credentials, force push, rebase or retry here. An
absent ledger is refused; initialization requires a separate authorized step.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_remote_lease as remote
from scripts import music_autonomous_slot_guard as guard

TARGET = "automation/concerts/intake/music-autonomous-slot-guard.json"
MAX_BYTES = 4096


class Store:
    def __init__(self, repo, base):
        self.repo = Path(repo).resolve()
        scope.require(isinstance(base, str) and git_store.SHA.fullmatch(base))
        self.base = base

    def _read(self):
        repo, base = self.repo, self.base
        match.check_checkout(repo, base)
        scope.require(remote.remote_head(repo) == base)
        row = git_store.git(repo, "ls-tree", "-z", base, "--", TARGET)
        scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
        meta, name = row[:-1].split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        scope.require(mode == "100644" and kind == "blob" and name.decode() == TARGET
                      and git_store.SHA.fullmatch(oid))
        size = int(git_store.git(repo, "cat-file", "-s", oid))
        scope.require(0 < size <= MAX_BYTES)
        raw = git_store.git(repo, "cat-file", "blob", oid)
        scope.require(len(raw) == size)
        target = repo / TARGET
        for parent in target.parents:
            if parent != repo and repo in parent.parents:
                scope.require(parent.is_dir() and not parent.is_symlink())
        scope.require(target.is_file() and not target.is_symlink()
                      and target.stat().st_size == size and target.read_bytes() == raw)
        state = git_store.decode(raw)
        guard.validate(state)
        # An empty ledger is legal only as the first introduction, never a reset.
        if state["lastClaim"] is None:
            changes = git_store.git(repo, "log", "--first-parent", "--full-history",
                                    "--no-renames", "--format=%H", base, "--", TARGET)
            scope.require(len(changes.splitlines()) == 1)
        scope.require(remote.remote_head(repo) == base)
        return state, target

    def read(self):
        state, _ = self._read()
        return self.base, state

    def compare_and_swap(self, revision, state):
        scope.require(revision == self.base)
        guard.validate(state)
        old, target = self._read()
        claim = state["lastClaim"]
        scope.require(claim is not None)
        proposed, _ = guard.propose(old, created_at=claim["createdAt"],
                                    now=claim["claimedAt"], run_id=claim["runId"],
                                    attempt=1, trigger=claim["trigger"],
                                    requested_slot=claim["slot"] if claim["trigger"] == "catchup" else None)
        scope.require(proposed is not None and proposed == state)
        payload = git_store.encode(state)
        scope.require(0 < len(payload) <= MAX_BYTES)
        match.write_atomic(target, payload)
        expected = ("M\t" + TARGET + "\n").encode()
        scope.require(git_store.git(self.repo, "status", "--porcelain",
                                    "--untracked-files=all") == (" M " + TARGET + "\n").encode())
        git_store.git(self.repo, "add", "--sparse", "--", TARGET)
        scope.require(git_store.git(self.repo, "diff", "--cached", "--name-status") == expected)
        git_store.git(self.repo, "commit", "-m", "data(music): réserver un créneau autonome")
        head = git_store.git(self.repo, "rev-parse", "HEAD").decode().strip()
        scope.require(git_store.SHA.fullmatch(head)
                      and git_store.git(self.repo, "rev-list", "--parents", "-n", "1", head)
                      .decode().split() == [head, revision])
        scope.require(git_store.git(self.repo, "diff", "--name-status", revision, head) == expected)
        scope.require(remote.remote_head(self.repo) == revision)
        # Normal push refuses a competing non-fast-forward change.
        git_store.git(self.repo, "push", "origin", head + ":refs/heads/main")
        git_store.git(self.repo, "fetch", "--no-tags", "origin",
                      "refs/heads/main:refs/remotes/origin/main")
        scope.require(remote.remote_head(self.repo) == head)
        self.base = head
        observed, _ = self._read()
        scope.require(observed == state)
        return head
