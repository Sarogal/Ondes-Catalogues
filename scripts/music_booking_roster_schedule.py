"""One weekly opportunity inside the existing common two-hour music rotation."""
from datetime import datetime, timezone

from scripts import music_autonomous_slot_guard as slots
from scripts import music_wikidata_remote_lease as remote
from scripts import music_booking_roster_memory as memory

INTERVAL_DAYS = 7


def priority_slot(now):
    # Monday 14:49 UTC, an odd (regular-preferred) nominal slot, distinct
    # from the existing 10:49 logo and 00:49/12:49 directory priorities.
    nominal = datetime.fromtimestamp(slots.slot_at(now), timezone.utc)
    return nominal.weekday() == 0 and nominal.hour == 14


def due(repo, base, *, now, last_transition=None):
    # Preview supplies the durable shared-gate transition. Even if a legacy
    # workflow lacks the slot ledger, don't select twice within this slot.
    if not priority_slot(now) or (last_transition is not None
                                  and last_transition >= slots.slot_at(now)):
        return False
    today = datetime.fromtimestamp(now, timezone.utc).date()
    _, state = remote.booking_prior(repo, base, today=today)
    snapshots = state["snapshots"]
    if len(snapshots) >= memory.MAX_SNAPSHOTS:
        return False
    if not snapshots:
        return True
    latest = max(datetime.fromisoformat(x["observedOn"]).date()
                 for x in snapshots.values())
    return (today-latest).days >= INTERVAL_DAYS
