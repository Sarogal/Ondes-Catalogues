"""Fresh fixed-edition programme observations nominate research only."""
from datetime import date
from collections import Counter

from scripts import concert_artist_scope_contract as scope
from scripts import music_summer_breeze_private_research as memory
from scripts import music_summer_breeze_research_storage as storage
from scripts import music_booking_roster_nominations as common


def latest(state, *, today):
    memory.validate(state, today=today)
    rows = list(state["snapshots"].values())
    if not rows:
        return None
    day = max(r["observedOn"] for r in rows)
    if (today - date.fromisoformat(day)).days > common.MAX_AGE_DAYS:
        return None
    current = [r for r in rows if r["observedOn"] == day]
    # No timestamp within a day: contradictory inventories cannot be ordered.
    def inventory(report):
        return sorted((r["profileUrl"],r["label"],r["announcedDay"]) for r in report["rows"])
    if any(inventory(r) != inventory(current[0]) for r in current):
        return None
    return current[0]


def names(state, *, today, name_index):
    snapshot = latest(state, today=today)
    if snapshot is None:
        return []
    # The validated programme may repeat an artist profile on multiple days.
    # This is one research nomination, not multiple identity admissions.
    profiles = {r["profileUrl"]:r["label"] for r in snapshot["rows"]}
    labels = list(profiles.values())
    counts = Counter(scope.folded(n) for n in labels)
    return sorted((n for n in labels if scope.exact(n) and scope.folded(n)
                   and counts[scope.folded(n)] == 1
                   and name_index.lookup(n)["status"] == "unknown"), key=scope.exact)


def committed_names(public, public_base, private, private_base, *, today, archive):
    _, state = storage.prior(private, private_base, today=today)
    if latest(state, today=today) is None:
        return []
    index = common.committed_index(public, public_base, private, private_base,
                                   today=today, archive=archive)
    return names(state, today=today, name_index=index)
