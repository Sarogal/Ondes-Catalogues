"""Bind private slot claims to the current authenticated GitHub Actions run.

Only called from the protected workflow after acquiring both existing locks.
The caller supplies current run metadata from the authenticated GitHub API.
No dispatch, no artist I/O, no event publication.
"""
import datetime as dt
from scripts import music_autonomous_slot_guard as guard
from scripts import music_autonomous_slot_storage as storage

REPO = "Sarogal/Ondes-Catalogues"
WORKFLOW = ".github/workflows/music-wikidata-autonomous-production-pilot.yml"

def trigger_identity(event, confirmation=None, recovery_slot=None):
    if event == "schedule" and confirmation in (None, "") and recovery_slot in (None, ""):
        return {"trigger": "schedule"}
    if event == "workflow_dispatch":
        if confirmation in (None, "execute-one-cycle") and recovery_slot in (None, ""):
            return {"trigger": "manual"}
        if confirmation == "execute-catchup-slot" and isinstance(recovery_slot, str):
            if not recovery_slot.isascii() or not recovery_slot.isdecimal() or len(recovery_slot) > 12:
                raise ValueError("Invalid recovery slot")
            requested = guard.integer(int(recovery_slot), guard.OFFSET)
            if str(requested) != recovery_slot or guard.slot_at(requested) != requested:
                raise ValueError("Invalid recovery slot")
            return {"trigger": "catchup", "requested_slot": requested}
    raise ValueError("Untrusted trigger or confirmation")


def run_identity(metadata, *, run_id, attempt, event, confirmation=None, recovery_slot=None):
    guard.integer(run_id, 1)
    guard.integer(attempt, 1)
    if event not in ("schedule", "workflow_dispatch"):
        raise ValueError("Untrusted event")
    if not isinstance(metadata, dict):
        raise ValueError("Untrusted run metadata")
    for field in ("repository", "head_repository"):
        repo = metadata.get(field)
        if not isinstance(repo, dict) or repo.get("full_name") != REPO:
            raise ValueError("Untrusted repository")
    if (type(metadata.get("id")) is not int or metadata["id"] != run_id
            or type(metadata.get("run_attempt")) is not int or metadata["run_attempt"] != attempt
            or metadata.get("event") != event or metadata.get("head_branch") != "main"
            or metadata.get("path") != WORKFLOW or metadata.get("status") != "in_progress"):
        raise ValueError("Untrusted run identity")
    raw = metadata.get("created_at")
    if not isinstance(raw, str):
        raise ValueError("Invalid run timestamp")
    parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.microsecond:
        raise ValueError("Invalid run timestamp")
    created = guard.integer(int(parsed.timestamp()), guard.OFFSET)
    return dict(created_at=created, run_id=run_id, attempt=attempt,
                **trigger_identity(event, confirmation, recovery_slot))

def acquire(repo, base, *, metadata, run_id, attempt, event, clock, confirmation=None, recovery_slot=None):
    identity = run_identity(metadata, run_id=run_id, attempt=attempt, event=event,
                            confirmation=confirmation, recovery_slot=recovery_slot)
    store = storage.Store(repo, base)
    allowed, reason = guard.acquire(store, clock=clock, **identity)
    return {"allowed": allowed, "reason": reason, "base": store.base}

def verify_current(repo, base, *, run_id, attempt, event, clock, confirmation=None, recovery_slot=None):
    """Refuse an expired receipt or a different checkout before starting I/O."""
    guard.integer(run_id, 1)
    if type(attempt) is not int or attempt != 1 or event not in ("schedule", "workflow_dispatch"):
        raise ValueError("Untrusted invocation")
    identity = trigger_identity(event, confirmation, recovery_slot)
    revision, state = storage.Store(repo, base).read()
    claim = state["lastClaim"]
    now = guard.integer(clock(), guard.OFFSET)
    if (revision != base or claim is None or claim["runId"] != run_id
            or claim["trigger"] != identity["trigger"]
            or (identity["trigger"] == "catchup" and claim["slot"] != identity["requested_slot"])
            or now < claim["claimedAt"] or guard.slot_at(now) != claim["slot"]):
        raise ValueError("Slot receipt no longer valid")
