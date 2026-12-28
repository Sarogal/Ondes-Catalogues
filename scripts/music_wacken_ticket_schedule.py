"""One existing regular slot per week for the fixed 2027 ticket source."""
from datetime import date, datetime, timezone

from scripts import music_autonomous_slot_guard as slots
from scripts import music_wacken_research_storage as storage
from scripts import music_wacken_private_research as memory
from scripts import music_wacken_ticket_preview as reader

INTERVAL_DAYS = 7
LAST_DAY = date(2027, 7, 31)


def priority_slot(now):
    # Tuesday 14:49 UTC: regular-preferred parity, separate from Monday
    # NecroFury and the protected 10:49 logo / directory priority windows.
    nominal = datetime.fromtimestamp(slots.slot_at(now), timezone.utc)
    return nominal.weekday() == 1 and nominal.hour == 14 and nominal.date() <= LAST_DAY


def due(repo, base, *, now, last_transition=None):
    if not priority_slot(now) or (last_transition is not None
                                  and last_transition >= slots.slot_at(now)):
        return False
    today = datetime.fromtimestamp(now, timezone.utc).date()
    _, state = storage.prior(repo, base, today=today)
    snapshots = state["snapshots"]
    if len(snapshots) >= memory.MAX_SNAPSHOTS:
        return False
    # Rolling rendered rosters cannot suppress the edition-specific source.
    current = [date.fromisoformat(x["observedOn"]) for x in snapshots.values()
               if x["source"] == reader.SOURCE and x["declaredEdition"] == reader.EDITION]
    return not current or (today - max(current)).days >= INTERVAL_DAYS
