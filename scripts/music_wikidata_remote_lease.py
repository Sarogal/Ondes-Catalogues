"""Remote commit/readback for a dedicated private Wikidata lease checkout.

All callers must participate before activation. Only use an authenticated,
disposable checkout of private main with Git credentials and bot identity
already configured by the trusted workflow. No force, rebase or retry on
conflict. A refusal after a push may leave a committed lease: recover by
expiry, never replay. This module is not wired to live consumers yet.
"""
from datetime import datetime, timezone
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match
from scripts import music_wikidata_shared_gate_storage as storage
from scripts import music_wikidata_shared_gate as gate
from scripts import music_pilot_memory_bootstrap as memories
from scripts import music_booking_roster_memory as booking
from scripts import music_wacken_research_storage as wacken
from scripts import music_summer_breeze_research_storage as summer_breeze


def remote_head(repo):
    raw = git_store.git(repo, "ls-remote", "--exit-code", "origin", "refs/heads/main")
    parts = raw.decode("ascii").split()
    scope.require(len(parts) == 2 and git_store.SHA.fullmatch(parts[0])
                  and parts[1] == "refs/heads/main")
    return parts[0]


def validate_single_addition(previous, payload):
    """Only append one Wikidata admission; never edit or revoke prior facts."""
    old, new = git_store.decode(previous), git_store.decode(payload)
    memories.single.validate(old)
    memories.single.validate(new)
    added = set(new["artists"]) - set(old["artists"])
    scope.require(all(new[k] == old[k] for k in old if k != "artists")
                  and set(old["artists"]) <= set(new["artists"])
                  and all(new["artists"][k] == v for k, v in old["artists"].items())
                  and len(added) <= 1
                  and all(new["artists"][k]["source"] == "wikidata" for k in added))
    return new


def booking_prior(repo, base, *, today):
    """Refuse a deleted or malformed committed roster; never silently reset it."""
    path = match.BOOKING_ROSTER_TARGET
    raw = match.committed_bytes(repo, base, path)
    if raw is None:
        scope.require(not git_store.git(repo, "log", "--first-parent", "--full-history",
                                        "--no-renames", "-1", "--format=%H", base,
                                        "--", path).strip())
        return raw, booking.empty()
    scope.require(len(raw) <= 16_000_000)
    prior = git_store.decode(raw)
    booking.validate(prior, today=today)
    scope.require(bool(prior["snapshots"]))
    return raw, prior


def validate_booking_addition(repo, base, payload, *, today):
    raw, old = booking_prior(repo, base, today=today)
    scope.require(type(payload) is bytes and 0 < len(payload) <= 16_000_000)
    new = git_store.decode(payload)
    booking.validate(new, today=today)
    before, after = old["snapshots"], new["snapshots"]
    added = set(after) - set(before)
    scope.require(len(added) == 1
                  and all(after.get(k) == v for k, v in before.items())
                  and all(after[k]["observedOn"] == today.isoformat() for k in added))
    return raw


def commit_transition(repo, base, *, discovery_payload=None, name_payload=None,
                      single_payload=None, booking_payload=None, wacken_payload=None, summer_breeze_payload=None):
    """Commit gate, optionally its fixed discovery checkpoint, atomically."""
    scope.require(remote_head(repo) == base)
    scope.require(git_store.git(repo, "rev-parse", "HEAD").decode().strip() == base)
    paths = [storage.TARGET]
    candidates = (discovery_payload, name_payload, single_payload, booking_payload, wacken_payload, summer_breeze_payload)
    scope.require(sum(p is not None for p in candidates) <= 1)
    payload = next((p for p in candidates if p is not None), None)
    checkpoint_path = (summer_breeze.TARGET if summer_breeze_payload is not None else
                       wacken.TARGET if wacken_payload is not None else
                       match.BOOKING_ROSTER_TARGET if booking_payload is not None else
                       memories.SINGLE_TARGET if single_payload is not None else
                       match.SOURCE if discovery_payload is not None else match.NAME_RESEARCH)
    lane = "discovery" if discovery_payload is not None else "name_research"
    if single_payload is not None:
        memories.single.validate(git_store.decode(single_payload))
    if payload is not None:
        paths.append(checkpoint_path)
        prior = storage.committed(repo, base)
        old_gate = git_store.decode(prior)
        gate.validate(old_gate)
        scope.require(old_gate["reservation"] is not None
                      and old_gate["reservation"]["lane"] == lane)
    created = None
    if booking_payload is not None:
        today = datetime.fromtimestamp(old_gate["reservation"]["reservedAt"], timezone.utc).date()
        if validate_booking_addition(repo, base, booking_payload, today=today) is None:
            created = checkpoint_path
    if wacken_payload is not None:
        today = datetime.fromtimestamp(old_gate["reservation"]["reservedAt"], timezone.utc).date()
        if wacken.validate_addition(repo, base, wacken_payload, today=today) is None:
            created = checkpoint_path
    if summer_breeze_payload is not None:
        today = datetime.fromtimestamp(old_gate["reservation"]["reservedAt"], timezone.utc).date()
        if summer_breeze.validate_addition(repo, base, summer_breeze_payload, today=today) is None:
            created = checkpoint_path
    paths.sort()
    # Porcelain lists tracked paths first, then untracked paths.
    expected_status = ("".join(" M " + p + "\n" for p in paths if p != created)
                       + ("?? " + created + "\n" if created else "")).encode()
    expected_diff = "".join(("A\t" if p == created else "M\t") + p + "\n"
                            for p in paths).encode()
    scope.require(git_store.git(repo, "status", "--porcelain", "--untracked-files=all")
                  == expected_status)
    target = repo / storage.TARGET
    scope.require(target.is_file() and not target.is_symlink())
    state = git_store.decode(target.read_bytes())
    gate.validate(state)
    if payload is not None:
        scope.require(state["reservation"] is None
                      and (repo / checkpoint_path).read_bytes() == payload
                      and not (repo / checkpoint_path).is_symlink())
    git_store.git(repo, "add", "--sparse", "--", *paths)
    scope.require(git_store.git(repo, "diff", "--cached", "--name-status")
                  == expected_diff)
    git_store.git(repo, "commit", "-m", "data(music): transition du verrou Wikidata privé")
    head = git_store.git(repo, "rev-parse", "HEAD").decode().strip()
    scope.require(git_store.SHA.fullmatch(head)
                  and git_store.git(repo, "rev-list", "--parents", "-n", "1", head)
                  .decode().split() == [head, base])
    scope.require(git_store.git(repo, "diff", "--name-status", base, head)
                  == expected_diff)
    scope.require(remote_head(repo) == base)
    # Normal fast-forward push is the compare-and-swap against competing
    # writers on main. Never rebase a lease or retry a rejected push.
    git_store.git(repo, "push", "origin", head + ":refs/heads/main")
    git_store.git(repo, "fetch", "--no-tags", "origin",
                  "refs/heads/main:refs/remotes/origin/main")
    scope.require(remote_head(repo) == head)
    committed, _ = storage.load(repo, head)
    scope.require(committed == state)
    if payload is not None:
        committed_payload = (memories.single_load(repo, head)[1] if single_payload is not None
                             else wacken.committed(repo, head) if wacken_payload is not None
                             else summer_breeze.committed(repo, head) if summer_breeze_payload is not None
                             else match.committed_bytes(repo, head, checkpoint_path))
        scope.require(committed_payload == payload)
    return head


class Lease:
    """Process-local one-use receipt. No API for restoring an old receipt."""
    def __init__(self, repo, base, ticket):
        self._repo, self._base, self._ticket = repo, base, ticket
        self._used = False

    def execute(self, operation, *, clock, discovery_checkpoint=None, name_checkpoint=None,
                single_checkpoint=None, targeted_checkpoint=None, booking_report=False,
                wacken_capture=False, summer_breeze_capture=False):
        """One callback in the acquiring process; failures leave lease held.

        The trusted caller supplies a bounded operation and its retry delay
        (seconds). All network I/O must occur inside this callback. No callback
        may run past the lease deadline. The caller must enforce hard timeouts.
        """
        scope.require(not self._used and callable(operation) and callable(clock)
                      and (discovery_checkpoint is None or
                           self._ticket["lane"] == "discovery" and callable(discovery_checkpoint))
                      and (name_checkpoint is None or
                           self._ticket["lane"] == "name_research" and callable(name_checkpoint))
                      and (single_checkpoint is None or
                           self._ticket["lane"] == "name_research" and callable(single_checkpoint))
                      and (targeted_checkpoint is None or
                           self._ticket["lane"] == "name_research" and callable(targeted_checkpoint))
                      and type(booking_report) is bool
                      and (not booking_report or self._ticket["lane"] == "name_research")
                      and type(wacken_capture) is bool
                      and (not wacken_capture or self._ticket["lane"] == "name_research")
                      and type(summer_breeze_capture) is bool
                      and (not summer_breeze_capture or self._ticket["lane"] == "name_research")
                      and sum(x is not None for x in (discovery_checkpoint, name_checkpoint,
                                                      single_checkpoint, targeted_checkpoint))
                          + int(booking_report) + int(wacken_capture) + int(summer_breeze_capture) <= 1)
        self._used = True
        now = clock()
        scope.require(self._ticket["reservedAt"] <= now < self._ticket["reservedAt"] + gate.TTL)
        scope.require(remote_head(self._repo) == self._base)
        state, _ = storage.load(self._repo, self._base)
        scope.require(state["reservation"] == self._ticket)
        booking_payload = None
        if booking_report:
            today = datetime.fromtimestamp(self._ticket["reservedAt"], timezone.utc).date()
            previous_booking, prior_booking = booking_prior(self._repo, self._base, today=today)
            scope.require(len(prior_booking["snapshots"]) < booking.MAX_SNAPSHOTS)
            booking_target = match.check_target(self._repo, previous_booking, match.BOOKING_ROSTER_TARGET)
        wacken_payload = None
        if wacken_capture:
            today = datetime.fromtimestamp(self._ticket["reservedAt"], timezone.utc).date()
            previous_wacken, prior_wacken = wacken.prior(self._repo, self._base, today=today)
            scope.require(len(prior_wacken["snapshots"]) < wacken.memory.MAX_SNAPSHOTS)
            wacken_target = wacken.target_at(self._repo, previous_wacken)
        summer_breeze_payload = None
        if summer_breeze_capture:
            today = datetime.fromtimestamp(self._ticket["reservedAt"], timezone.utc).date()
            previous_summer, prior_summer = summer_breeze.prior(self._repo, self._base, today=today)
            scope.require(len(prior_summer["snapshots"]) < summer_breeze.memory.MAX_SNAPSHOTS)
            summer_target = summer_breeze.target_at(self._repo, previous_summer)
        # Recheck after remote I/O, not only before it.
        now = clock()
        scope.require(self._ticket["reservedAt"] <= now < self._ticket["reservedAt"] + gate.TTL)
        result, retry_after = operation()
        if booking_report:
            scope.require((result is None and type(retry_after) is int and retry_after > 0)
                          or (result is not None and type(retry_after) is int and retry_after == 0))
            if result is not None:
                _, snapshot = booking.observation(result, today=today)
                scope.require(snapshot["observedOn"] == today.isoformat())
                updated = booking.observe(prior_booking, result, today=today)
                if updated != prior_booking:
                    booking_payload = git_store.encode(updated)
                    scope.require(0 < len(booking_payload) <= 16_000_000)
            match.check_target(self._repo, previous_booking, match.BOOKING_ROSTER_TARGET)
        if wacken_capture:
            scope.require((result is None and type(retry_after) is int and retry_after > 0)
                          or (isinstance(result, dict) and (set(result) == {"edition", "document"}
                              or (set(result) == {"edition", "document", "source"}
                                  and result["source"] == wacken.memory.ticket.SOURCE))
                              and type(retry_after) is int and retry_after == 0))
            if result is not None:
                # Parse the bounded bytes in the trusted parent; no worker-supplied
                # observations, date, hash, admission or source authority are accepted.
                updated = wacken.memory.observe(prior_wacken,
                    source=result.get("source", wacken.memory.reader.SOURCE),
                    edition=result["edition"], observed_on=today, today=today,
                    document=result["document"])
                if updated != prior_wacken:
                    wacken_payload = git_store.encode(updated)
                    scope.require(0 < len(wacken_payload) <= wacken.MAX_BYTES)
            wacken.target_at(self._repo, previous_wacken)
        if summer_breeze_capture:
            scope.require((result is None and type(retry_after) is int and retry_after > 0)
                          or (isinstance(result, dict) and set(result) == {"edition", "document", "source"}
                              and result["source"] == summer_breeze.memory.reader.SOURCE
                              and type(retry_after) is int and retry_after == 0))
            if result is not None:
                updated = summer_breeze.memory.observe(prior_summer,
                    source=result["source"], edition=result["edition"],
                    observed_on=today, today=today, document=result["document"])
                if updated != prior_summer:
                    summer_breeze_payload = git_store.encode(updated)
                    scope.require(0 < len(summer_breeze_payload) <= summer_breeze.MAX_BYTES)
            summer_breeze.target_at(self._repo, previous_summer)
        if targeted_checkpoint is not None:
            kind, callback = targeted_checkpoint(result)
            scope.require(kind in (None, "name", "single")
                          and (callback is None if kind is None else callable(callback)))
            if kind == "name":
                name_checkpoint = callback
            elif kind == "single":
                single_checkpoint = callback
        payload = None
        callback = next((cb for cb in (discovery_checkpoint, name_checkpoint, single_checkpoint)
                         if cb is not None), None)
        checkpoint_path = (memories.SINGLE_TARGET if single_checkpoint is not None else
                           match.SOURCE if discovery_checkpoint is not None else match.NAME_RESEARCH)
        if callback is not None:
            previous = (memories.single_load(self._repo, self._base)[1] if single_checkpoint is not None
                        else match.committed_bytes(self._repo, self._base, checkpoint_path))
            scope.require(previous is not None)
            payload = callback(previous, result)
            scope.require(type(payload) is bytes and 0 < len(payload) <= match.MAX_BYTES)
            if single_checkpoint is not None:
                validate_single_addition(previous, payload)
            target = self._repo / checkpoint_path
            for part in reversed(target.parents):
                if part != self._repo and self._repo in part.parents:
                    scope.require(part.is_dir() and not part.is_symlink())
            scope.require(target.is_file() and not target.is_symlink()
                          and target.read_bytes() == previous)
            if payload == previous:
                payload = None
        storage.finish(self._repo, self._base, self._ticket,
                       now=clock(), retry_after=retry_after)
        if payload is not None:
            match.write_atomic(target, payload)
        if booking_payload is not None:
            match.write_atomic(booking_target, booking_payload)
        if wacken_payload is not None:
            match.write_atomic(wacken_target, wacken_payload)
        if summer_breeze_payload is not None:
            match.write_atomic(summer_target, summer_breeze_payload)
        commit_transition(self._repo, self._base,
                          discovery_payload=payload if discovery_checkpoint is not None else None,
                          name_payload=payload if name_checkpoint is not None else None,
                          single_payload=payload if single_checkpoint is not None else None,
                          **({"booking_payload": booking_payload} if booking_payload is not None else {}),
                          **({"wacken_payload": wacken_payload} if wacken_payload is not None else {}),
                          **({"summer_breeze_payload": summer_breeze_payload} if summer_breeze_payload is not None else {}))
        return result


def acquire(repo, base, lane, *, now, external_hold_until):
    """Prepare and persist a lease before returning a one-use receipt."""
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    scope.require(remote_head(repo) == base)
    ticket = storage.reserve(repo, base, lane, now=now,
                             external_hold_until=external_hold_until, preview=False)
    if ticket is None:
        return None
    head = commit_transition(repo, base)
    return Lease(repo, head, ticket)


def recover(repo, base, *, now):
    """Persist expiry recovery only; never execute the interrupted operation."""
    repo = Path(repo).resolve()
    match.check_checkout(repo, base)
    scope.require(remote_head(repo) == base)
    storage.abandon(repo, base, now=now)
    return commit_transition(repo, base)

