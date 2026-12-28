"""One existing regular slot per week for the Summer Breeze 2027 daily programme."""
from datetime import date, datetime, timezone

from scripts import music_autonomous_slot_guard as slots
from scripts import music_summer_breeze_research_storage as storage
from scripts import music_summer_breeze_private_research as memory
from scripts import music_summer_breeze_preview as reader

INTERVAL_DAYS = 7
LAST_DAY = date(2027, 8, 21)


def priority_slot(now):
    # Wednesday 14:49 UTC: regular-preferred parity, distinct from
    # Monday NecroFury, Tuesday Wacken and logo / directory windows.
    nominal = datetime.fromtimestamp(slots.slot_at(now), timezone.utc)
    return nominal.weekday() == 2 and nominal.hour == 14 and nominal.date() <= LAST_DAY


def due(repo, base, *, now, last_transition=None):
    if not priority_slot(now) or (last_transition is not None
                                  and last_transition >= slots.slot_at(now)):
        return False
    today = datetime.fromtimestamp(now, timezone.utc).date()
    _, state = storage.prior(repo, base, today=today)
    snapshots = state["snapshots"]
    if len(snapshots) >= memory.MAX_SNAPSHOTS:
        return False
    current = [date.fromisoformat(x["observedOn"]) for x in snapshots.values()
               if x["source"] == reader.SOURCE and x["declaredEdition"] == reader.EDITION]
    return not current or (today - max(current)).days >= INTERVAL_DAYS
