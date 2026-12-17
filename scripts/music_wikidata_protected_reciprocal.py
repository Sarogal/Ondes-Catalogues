"""Protected adapter for the existing reciprocal Publisher pilot.

The trusted orchestrator must hold ondes-cloud-publication and acquire a
private shared lease before invoking this adapter. No workflow invokes it
yet. Public reservation and result remain in the existing Publisher state.
Commit the public result BEFORE releasing the private lease. A crash or
conflict retains the private lease, and may retain the public reservation:
recovery is explicit, never a new attempt from a persisted ticket.
"""
import os
from pathlib import Path
import sys
import tempfile

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import music_international_publisher_pilot as publisher
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_bounded_process as bounded
from scripts import music_wikidata_shared_gate as gate
from scripts import music_wikidata_qualified_handoff as handoff


def commit_public(repo, base, expected):
    """Push only the known Publisher state, without force or rebase."""
    scheduler.validate(expected)
    scope.require(remote.remote_head(repo) == base)
    git_store.pinned_main(repo, base)
    target = repo / publisher.STATE_PATH
    path = publisher.STATE_PATH
    for part in reversed(target.parents):
        if part != repo and repo in part.parents:
            scope.require(part.is_dir() and not part.is_symlink())
    scope.require(target.is_file() and not target.is_symlink()
                  and target.stat().st_size <= git_store.MAX_BYTES
                  and git_store.decode(target.read_bytes()) == expected)
    old = git_store.git(repo, "ls-tree", "-z", base, "--", path)
    marker = "M" if old else "A"
    expected_status = (" M " if old else "?? ") + path + "\n"
    scope.require(git_store.git(repo, "status", "--porcelain", "--untracked-files=all")
                  == expected_status.encode())
    git_store.git(repo, "add", "--", path)
    diff = (marker+"\t"+path+"\n").encode()
    scope.require(git_store.git(repo, "diff", "--cached", "--name-status") == diff)
    git_store.git(repo, "commit", "-m", "data(music): transition internationale protégée")
    head = git_store.git(repo, "rev-parse", "HEAD").decode().strip()
    scope.require(git_store.SHA.fullmatch(head)
                  and git_store.git(repo, "rev-list", "--parents", "-n", "1", head)
                  .decode().split() == [head, base]
                  and git_store.git(repo, "diff", "--name-status", base, head) == diff)
    scope.require(remote.remote_head(repo) == base)
    git_store.git(repo, "push", "origin", head+":refs/heads/main")
    git_store.git(repo, "fetch", "--no-tags", "origin",
                  "refs/heads/main:refs/remotes/origin/main")
    scope.require(remote.remote_head(repo) == head and publisher.load(repo, head) == expected)
    return head


def validate_result(reserved, updated, ticket):
    scheduler.validate(reserved)
    scheduler.validate(updated)
    key = ticket["key"]
    scope.require(reserved["reservation"] == ticket
                  and updated["reservation"] is None
                  and updated["day"] == reserved["day"]
                  and updated["dailyAttempts"] == reserved["dailyAttempts"]
                  and updated["nextAllowedAt"] >= reserved["nextAllowedAt"]
                  and set(updated["attempts"]) == set(reserved["attempts"])
                  and all(updated["attempts"][k] == v for k,v in reserved["attempts"].items()
                          if k != key))
    status = updated["attempts"][key]["status"]
    scope.require(status in ("accepted", "unconfirmed", "held"))
    old, new = reserved["admissions"], updated["admissions"]
    if status != "accepted":
        scope.require(old == new)
    else:
        q, m = scheduler.split_key(key)
        scope.require(set(new["artists"]) == set(old["artists"]) | {q}
                      and q not in old["artists"]
                      and all(new["artists"][k] == v for k,v in old["artists"].items())
                      and all(new[k] == old[k] for k in old if k != "artists")
                      and new["artists"][q]["musicbrainzId"] == m)
    return status


def execute(receipt, public_repo, public_base, hints, *, clock, scheduled=False):
    """Hints must come from the existing trusted manual/directory selection.

    The orchestration must not pass a pre-existing public reservation.
    Scheduled qualification retains the existing pilot qualification guard.
    """
    scope.require(receipt._ticket["lane"] == "reciprocal_admission"
                  and type(scheduled) is bool)
    repo = Path(public_repo).resolve()
    scope.require(repo != receipt._repo
                  and git_store.git(repo, "remote", "get-url", "origin")
                  .decode().strip() in preflight.PUBLIC_ORIGINS)
    # No secrets supplied to the subprocess. The trusted workflow must use
    # persist-credentials:false and configure scoped parent-only Git auth.
    def operation():
        scope.require(remote.remote_head(repo) == public_base)
        old = publisher.load(repo, public_base)
        scope.require(old["reservation"] is None)
        now = clock()
        selected = hints
        if scheduled:
            scope.require(remote.remote_head(receipt._repo) == receipt._base)
            selected, qualified = handoff.committed(receipt._repo,receipt._base,old,now=now,
                                                     public=repo,public_base=public_base)
            if not old["admissions"]["artists"] and not qualified:
                return {"status": "pilot_not_qualified", "eventPublicationAllowed": False}, 0
            # No substitution of another pair if the plan changed.
            if selected != hints:
                return {"status": "not_due_or_already_known", "eventPublicationAllowed": False}, 0
        reserved, ticket = scheduler.reserve(old, selected, now=now)
        if ticket is None:
            return {"status": "not_due_or_already_known", "eventPublicationAllowed": False}, 0
        publisher.write(repo, public_base, reserved)
        head = commit_public(repo, public_base, reserved)
        scope.require(remote.remote_head(receipt._repo) == receipt._base
                      and remote.remote_head(repo) == head)
        q, m = scheduler.split_key(ticket["key"])
        argv = [sys.executable, str(repo / "scripts/music_international_publisher_pilot.py"),
                "--repo", str(repo), "--main-sha", head, "--phase", "complete",
                "--qid", q, "--mbid", m, "--reserved-at", str(ticket["reservedAt"])]
        with tempfile.TemporaryDirectory(prefix="music-reciprocal-") as folder:
            env = {"PATH": os.defpath, "HOME": folder, "LC_ALL": "C.UTF-8",
                   "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1"}
            with tempfile.TemporaryFile(dir=folder) as output:
                seconds = bounded.budget("reciprocal_admission", remaining=
                    receipt._ticket["reservedAt"]+gate.TTL-clock())
                bounded.run(argv, cwd=repo, output=output, timeout=seconds, env=env)
        scope.require(clock() < receipt._ticket["reservedAt"] + gate.TTL)
        target = repo / publisher.STATE_PATH
        scope.require(target.is_file() and not target.is_symlink()
                      and 0 < target.stat().st_size <= git_store.MAX_BYTES)
        updated = git_store.decode(target.read_bytes())
        status = validate_result(reserved, updated, ticket)
        # Existing scheduler measures hold from request start. Conservatively
        # retain its entire delay again from completion for the shared gate.
        retry = max(0, updated["nextAllowedAt"]-ticket["reservedAt"])
        commit_public(repo, head, updated)
        return {"status": status, "admittedArtists": len(updated["admissions"]["artists"]),
                "eventPublicationAllowed": False}, retry
    return receipt.execute(operation, clock=clock)


def recover(public_repo, public_base, private_repo, private_base, *, now):
    """Recover expired reciprocal reservations without any directory request.

    Caller holds the Publisher lock. Recover public first, then private.
    A failure between commits leaves only the shared lease; the generic
    shared-only recovery can subsequently release it. Never clear a lease
    belonging to another lane or recover a mismatched pair.
    """
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    scope.require(public != private
                  and git_store.git(public, "remote", "get-url", "origin")
                  .decode().strip() in preflight.PUBLIC_ORIGINS)
    now = scheduler.timestamp(now)
    scope.require(remote.remote_head(public) == public_base
                  and remote.remote_head(private) == private_base)
    state = publisher.load(public, public_base)
    shared, _ = remote.storage.load(private, private_base)
    batch, _ = preflight.batch.load(private, private_base)
    scope.require(batch["pilot"]["reservation"] is None)
    ticket, lease = state["reservation"], shared["reservation"]
    scope.require(ticket is not None
                  and now >= state["attempts"][ticket["key"]]["retryAt"])
    if lease is not None:
        scope.require(lease["lane"] == "reciprocal_admission"
                      and lease["reservedAt"] <= ticket["reservedAt"] < lease["reservedAt"]+gate.TTL
                      and now >= lease["reservedAt"]+gate.TTL)
    updated = scheduler.abandon(state, now=now)
    # Validate both expiry transitions before touching either repository.
    if lease is not None:
        gate.abandon(shared, now=now)
    scope.require(remote.remote_head(private) == private_base)
    publisher.write(public, public_base, updated)
    head = commit_public(public, public_base, updated)
    if lease is not None:
        scope.require(remote.remote_head(public) == head)
        remote.recover(private, private_base, now=now)
    return {"status": "recovered", "networkQualificationAllowed": False,
            "eventPublicationAllowed": False}
