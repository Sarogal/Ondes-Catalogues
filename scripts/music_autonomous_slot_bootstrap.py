"""Explicit initialization of the private slot ledger.

Caller must hold both existing production locks and use a trusted fresh
private checkout. Preview is read-only. No artist requests or publication.
No initialization of deleted history, no force push, no retries.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_autonomous_slot_storage as storage
from scripts import music_autonomous_slot_guard as guard

git_store, match, remote = storage.git_store, storage.match, storage.remote
CONFIRMATION = "initialize-empty-slot-ledger"


def run(repo, base, *, mode="preview", confirmation=None):
    scope.require(mode in ("preview", "initialize"))
    scope.require((mode == "preview" and confirmation is None) or
                  (mode == "initialize" and confirmation == CONFIRMATION))
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    scope.require(remote.remote_head(repo) == base)
    target = repo / storage.TARGET
    report = {"mode": mode, "initialized": False, "alreadyInitialized": False,
              "missing": False, "eventPublicationAllowed": False,
              "networkQualificationAllowed": False}
    row = git_store.git(repo, "ls-tree", "-z", base, "--", storage.TARGET)
    if row:
        storage.Store(repo, base).read()
        return dict(report, alreadyInitialized=True)
    scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                    "--no-renames", "-1", "--format=%H", base,
                                    "--", storage.TARGET).strip())
    for parent in target.parents:
        if parent != repo and repo in parent.parents:
            scope.require(parent.is_dir() and not parent.is_symlink())
    scope.require(not target.exists() and not target.is_symlink())
    scope.require(remote.remote_head(repo) == base)
    if mode == "preview":
        return dict(report, missing=True)
    payload = git_store.encode(guard.empty())
    match.write_atomic(target, payload)
    scope.require(git_store.git(repo, "status", "--porcelain", "--untracked-files=all")
                  == ("?? " + storage.TARGET + "\n").encode())
    git_store.git(repo, "add", "--sparse", "--", storage.TARGET)
    diff = ("A\t" + storage.TARGET + "\n").encode()
    scope.require(git_store.git(repo, "diff", "--cached", "--name-status") == diff)
    git_store.git(repo, "commit", "-m", "data(music): initialiser le registre de créneaux")
    head = git_store.git(repo, "rev-parse", "HEAD").decode().strip()
    scope.require(git_store.SHA.fullmatch(head)
                  and git_store.git(repo, "rev-list", "--parents", "-n", "1", head)
                  .decode().split() == [head, base]
                  and git_store.git(repo, "diff", "--name-status", base, head) == diff
                  and remote.remote_head(repo) == base)
    git_store.git(repo, "push", "origin", head + ":refs/heads/main")
    git_store.git(repo, "fetch", "--no-tags", "origin",
                  "refs/heads/main:refs/remotes/origin/main")
    scope.require(remote.remote_head(repo) == head)
    revision, state = storage.Store(repo, head).read()
    scope.require(revision == head and state == guard.empty())
    return dict(report, initialized=True)
