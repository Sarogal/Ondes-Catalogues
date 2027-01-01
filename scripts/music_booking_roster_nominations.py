"""Fresh roster observations nominate unknown identities, not admissions.

Only the latest unambiguous observation is eligible. The authoritative name
index blocks existing references, known but unaccepted identities, revocations
and homonyms. No metadata or logo hint is passed as qualification evidence.
"""
from datetime import date
from collections import Counter

from scripts import concert_artist_scope_contract as scope
from scripts import music_booking_roster_memory as memory
from scripts import music_booking_roster_discovery as discovery
from scripts import music_wacken_lineup_preview as wacken_reader
from scripts import music_summer_breeze_preview as summer_reader
from scripts import music_festival_archive_nominations as archive_roster

MAX_AGE_DAYS = 30
MAX_PER_DIRECTORY = 2
MAX_COMBINED_ROWS = discovery.MAX_ROWS + wacken_reader.MAX_ROWS + summer_reader.MAX_ROWS + archive_roster.MAX_NAMES


def latest(state, *, today):
    memory.validate(state, today=today)
    rows = list(state["snapshots"].values())
    if not rows:
        return None
    day = max(row["observedOn"] for row in rows)
    if (today - date.fromisoformat(day)).days > MAX_AGE_DAYS:
        return None
    current = [row for row in rows if row["observedOn"] == day]
    # No time-of-day in this schema. Different same-day inventories cannot
    # be ordered reliably; don't guess or union an ambiguous observation.
    if any(row["profileHints"] != current[0]["profileHints"] for row in current):
        return None
    return current[0]


def names(state, *, today, name_index):
    snapshot = latest(state, today=today)
    if snapshot is None:
        return []
    plan = memory.current_plan(snapshot, today=today, name_index=name_index)
    selected = []
    for row in plan["candidates"]:
        if row["status"] != "qualification_candidate":
            continue
        # The discovery preview also proposes known-but-unaccepted names.
        # Exclude them here: an agency observation cannot revive a rejection.
        match = name_index.lookup(row["name"])
        if match["status"] == "unknown":
            selected.append(row["name"])
    return sorted(selected, key=scope.exact)


def committed_names(public, public_base, private, private_base, *, today, archive):
    """Parent-only, pinned authority; no remote music request or writes."""
    from scripts import music_wikidata_remote_lease as remote

    _, state = remote.booking_prior(private, private_base, today=today)
    if latest(state, today=today) is None:
        return []
    index = committed_index(public, public_base, private, private_base, today=today, archive=archive)
    return names(state, today=today, name_index=index)


def committed_index(public, public_base, private, private_base, *, today, archive):
    """One read-only authority shared by independent roster sources."""
    from scripts import music_publisher_registry_git as git_store
    from scripts import music_pilot_memory_bootstrap as memories
    from scripts import music_wikidata_lane_preflight as preflight
    from scripts import music_common_name_index as common
    from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre

    envelope = git_store.prepare(public, public_base, genre_attested=genre)
    oid = git_store.blob_at(public, public_base, git_store.CATALOGUE_PATH)
    scope.require(oid is not None)
    catalogue = git_store.read_blob(public, oid)
    single, _ = memories.single_load(private, private_base)
    international = preflight.publisher.load(public, public_base)["admissions"]
    return common.NameIndex(catalogue, envelope["registry"], single, international,
                            genre_attested=genre, today=today, reviewed_archive=archive)


def combined_labels(booking_names, wacken_names, summer_breeze_names=None, archive_names=None):
    """Deduplicate exact labels across sources; withhold folded collisions.

    Individual source collisions remain excluded. A combined roster does
    not increase the shared two-name review budget.
    """
    sources = []
    blocked = set()
    for labels, cap in ((booking_names, discovery.MAX_ROWS),
                        (wacken_names, wacken_reader.MAX_ROWS),
                        (summer_breeze_names, summer_reader.MAX_ROWS),
                        (archive_names, archive_roster.MAX_NAMES)):
        labels = [] if labels is None else labels
        scope.require(isinstance(labels, list) and len(labels) <= cap)
        tasks = directory_tasks(labels, {}, exact=scope.exact)
        blocked.update(k for k, count in Counter(scope.folded(n) for n in labels).items() if count > 1)
        sources.append({row[2] for row in tasks.values()})
    labels = sorted(set().union(*sources), key=lambda n: (scope.exact(n), n))
    return [row[2] for row in directory_tasks(labels, {}, exact=scope.exact).values()
            if scope.folded(row[2]) not in blocked]


def nomination_keys(labels):
    """Exact keys only, never merge visually similar roster spellings."""
    return set(directory_tasks([] if labels is None else labels, {}, exact=scope.exact))


def directory_due(labels, prior, *, today):
    """Match the directory's existing refresh cadence for fresh roster hints."""
    from scripts import music_targeted_review_attempts as attempts
    from unicodedata import normalize

    rows = directory_tasks([] if labels is None else labels, {},
                           exact=lambda n: normalize("NFKC", n).strip().casefold())
    if not rows:
        return False
    retry = attempts.read(prior, today=today)
    for key in rows:
        entry = prior["entries"].get(key, {})
        try:
            age = (today - date.fromisoformat(entry["checkedAt"])).days
        except (KeyError, TypeError, ValueError):
            age = 99999
        hypothesis = entry.get("status") == "hypothesis"
        attempt = retry.get(entry.get("qid"))
        if (age >= (30 if hypothesis else 7)
                or (hypothesis and 0 <= age < 99999 and "directoryReviewHints" not in entry)
                or (hypothesis and attempt is not None
                    and attempts.day(attempt["retryOn"]) <= today
                    and entry.get("checkedAt", "") <= attempt["attemptedOn"])):
            return True
    return False


def directory_tasks(labels, existing, *, exact):
    """Keep distinct booking-only names; existing higher-priority tasks win."""
    scope.require(isinstance(labels, list) and len(labels) <= MAX_COMBINED_ROWS
                  and all(scope.exact(n) and scope.folded(n) for n in labels)
                  and callable(exact) and isinstance(existing, dict))
    counts = Counter(scope.folded(n) for n in labels)
    blocked = {scope.folded(row[2]) for row in existing.values()}
    return {exact(n): (4, 0, n) for n in labels
            if counts[scope.folded(n)] == 1 and scope.folded(n) not in blocked}


def split_queue(ordered, tasks):
    return ([r for r in ordered if r[3] not in tasks],
            [r for r in ordered if r[3] in tasks])


def insert_queue(ordinary, booking, *, limit):
    """At most two names from the existing 24-name budget; no extra requests."""
    budget = min(MAX_PER_DIRECTORY, max(1, limit//12))
    if limit == 1 and ordinary:
        return ordinary
    return ordinary[:1] + booking[:budget] + ordinary[1:]
