"""Offline contract for a single music-cycle claim per UTC slot.

No network, no production activation. A future trusted workflow must use an
authenticated durable compare-and-swap store under BOTH existing job locks,
before ANY archive or artist network operation. Never reset a claimed slot,
even if the job crashes. This is separate from the existing network leases.
"""
import datetime as dt

SCHEMA = "grossesondes.music.autonomous-slot-guard.v1"
PERIOD = 7200
OFFSET = 49 * 60
GRACE = 45 * 60
MIN_GAP = 3600
TRIGGERS = frozenset({"schedule", "catchup", "manual"})


def integer(value, minimum=0):
    if type(value) is not int or not minimum <= value <= 253402300799:
        raise ValueError("Invalid integer")
    return value


def slot_at(now):
    now = integer(now, OFFSET)
    return ((now - OFFSET) // PERIOD) * PERIOD + OFFSET


def empty():
    return {"schema": SCHEMA, "lastClaim": None}


def validate(state):
    if not isinstance(state, dict) or set(state) != {"schema", "lastClaim"} or state["schema"] != SCHEMA:
        raise ValueError("Invalid slot ledger")
    claim = state["lastClaim"]
    if claim is None:
        return
    if not isinstance(claim, dict) or set(claim) != {"slot", "claimedAt", "createdAt", "runId", "trigger"}:
        raise ValueError("Invalid slot claim")
    slot = integer(claim["slot"], OFFSET)
    created = integer(claim["createdAt"], OFFSET)
    claimed = integer(claim["claimedAt"], OFFSET)
    integer(claim["runId"], 1)
    if (claim["trigger"] not in TRIGGERS or slot_at(slot) != slot
            or slot_at(created) != slot or slot_at(claimed) != slot
            or created > claimed):
        raise ValueError("Inconsistent slot claim")
    if claim["trigger"] == "catchup" and created < slot + GRACE:
        raise ValueError("Premature recovery")


def propose(state, *, created_at, now, run_id, attempt, trigger, requested_slot=None):
    """Return (new state or None, reason). Never change caller-owned state.

    Slot means actual creation window, not a purported cron intended timestamp
    (GitHub does not expose a reliable intended fire time). A late job that
    crosses into a newer slot cannot act. All triggers share the same ledger.
    """
    validate(state)
    created = integer(created_at, OFFSET)
    now = integer(now, OFFSET)
    integer(run_id, 1)
    integer(attempt, 1)
    if trigger not in TRIGGERS:
        raise ValueError("Unknown trigger")
    if created > now:
        return None, "clock_skew"
    slot = slot_at(created)
    if slot_at(now) != slot:
        return None, "stale_slot"
    if attempt != 1:
        return None, "rerun_refused"
    if trigger == "catchup":
        if integer(requested_slot, OFFSET) != slot or created < slot + GRACE:
            return None, "wrong_or_early_recovery_slot"
    elif requested_slot is not None:
        raise ValueError("Unexpected requested slot")
    last = state["lastClaim"]
    if last:
        if now < last["claimedAt"]:
            return None, "clock_skew"
        if slot <= last["slot"]:
            return None, "slot_consumed"
        if now - last["claimedAt"] < MIN_GAP:
            return None, "claim_cooldown"
    updated = {"schema": SCHEMA, "lastClaim": {
        "slot": slot, "createdAt": created, "claimedAt": now,
        "runId": run_id, "trigger": trigger}}
    validate(updated)
    return updated, "claim_prepared"


def acquire(store, *, clock, created_at, run_id, attempt, trigger, requested_slot=None):
    """One attempt against a durable store; no retry or receipt restoration.

    Store contract: read() returns (opaque revision, authenticated state).
    compare_and_swap(revision, state) atomically persists iff revision still
    current and returns the new revision. Store MUST raise on any ambiguity.
    A fresh readback is mandatory; a failed readback consumes the slot if
    committed. The result is only valid for the acquiring process/job.
    """
    revision, old = store.read()
    if revision is None:
        raise ValueError("Uninitialized store")
    now = clock()
    updated, reason = propose(old, created_at=created_at, now=now, run_id=run_id,
                               attempt=attempt, trigger=trigger, requested_slot=requested_slot)
    if updated is None:
        return False, reason
    committed = store.compare_and_swap(revision, updated)
    if committed is None or committed == revision:
        raise ValueError("Claim not confirmed")
    observed_revision, observed = store.read()
    validate(observed)
    if observed_revision != committed or observed != updated:
        raise ValueError("Claim readback mismatch")
    after = integer(clock(), OFFSET)
    if after < now or slot_at(after) != updated["lastClaim"]["slot"]:
        return False, "claim_expired_after_commit"
    return True, "claim_confirmed"
