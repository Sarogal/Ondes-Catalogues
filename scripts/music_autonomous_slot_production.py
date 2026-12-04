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

def run_identity(metadata, *, run_id, attempt, event):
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
                trigger="schedule" if event == "schedule" else "manual")

def acquire(repo, base, *, metadata, run_id, attempt, event, clock):
    identity = run_identity(metadata, run_id=run_id, attempt=attempt, event=event)
    store = storage.Store(repo, base)
    allowed, reason = guard.acquire(store, clock=clock, **identity)
    return {"allowed": allowed, "reason": reason, "base": store.base}

def verify_current(repo, base, *, run_id, attempt, event, clock):
    """Refuse an expired receipt or a different checkout before starting I/O."""
    guard.integer(run_id, 1)
    if type(attempt) is not int or attempt != 1 or event not in ("schedule", "workflow_dispatch"):
        raise ValueError("Untrusted invocation")
    revision, state = storage.Store(repo, base).read()
    claim = state["lastClaim"]
    now = guard.integer(clock(), guard.OFFSET)
    if (revision != base or claim is None or claim["runId"] != run_id
            or claim["trigger"] != ("schedule" if event == "schedule" else "manual")
            or now < claim["claimedAt"] or guard.slot_at(now) != claim["slot"]):
        raise ValueError("Slot receipt no longer valid")
