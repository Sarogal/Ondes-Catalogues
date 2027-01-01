"""Private archive observations enter the existing bounded identity pipeline.

This field is attached only to a research input, never to the committed
editorial archive or an admission registry. It carries no membership,
genre, performance, external identifier or publication authority.
"""
from collections import defaultdict
import datetime as dt
import re
import warnings

from scripts import concert_artist_scope_contract as scope
from scripts import music_festival_archive_engine as engine

FIELD = "privateFestivalArchiveResearchNames"
MAX_NAMES = 1000
PLACEHOLDERS = {"tba", "tbc", "special guest", "very special guest", "surprise",
                "support act", "opening act", "to be announced", "a venir",
                "artistes a venir", "premiere partie", "a confirmer"}
AMBIGUOUS = re.compile(r"\(|\)|\s/\s|\bfeat\.|\bspoken\b|\bkaraoke\b|\bcomedy\b|\bDJ\b", re.I)


def labels(archive):
    if archive is None:
        return []
    scope.require(isinstance(archive, dict))
    names = archive.get(FIELD, [])
    scope.require(isinstance(names, list) and len(names) <= MAX_NAMES
                  and all(scope.exact(n) and scope.folded(n) for n in names)
                  and names == sorted(set(names), key=lambda n: (scope.exact(n), n)))
    return names


def eligible(state, config, history, *, today, name_index):
    """Use latest unambiguous snapshots; no global identity from spelling."""
    rows = engine.registry(config, history)
    engine.validate(state, rows, today)
    names = set()
    for url, page in state["pages"].items():
        if not page["snapshots"] or page["status"] != "collected":
            continue
        newest = max(row["observedOn"] for row in page["snapshots"])
        observations = [row for row in page["snapshots"] if row["observedOn"] == newest]
        if len(observations) != 1:
            continue
        adapter = rows[page["slug"]]["adapter"]
        for year, labels in engine.snapshot_editions(adapter, url, observations[0]):
            # A current-year archive may still include a not-yet-played edition.
            if year is not None and year < today.year:
                names.update(labels)
    spellings = defaultdict(set)
    for name in names:
        key = scope.folded(name)
        if key and scope.exact(name):
            spellings[key].add(name)
    selected = sorted((name for key, variants in spellings.items()
                       if len(variants) == 1 and key not in PLACEHOLDERS
                       for name in variants if not AMBIGUOUS.search(name)
                       and name_index.lookup(name)["status"] == "unknown"),
                      key=lambda n: (scope.exact(n), n))
    # Deterministic broad rotation; the downstream combined roster still
    # consumes at most two of the existing directory review slots.
    if len(selected) > MAX_NAMES:
        start = (today.toordinal() * MAX_NAMES) % len(selected)
        selected = sorted((selected + selected)[start:start + MAX_NAMES],
                          key=lambda n: (scope.exact(n), n))
    return selected


def attach(public, public_base, private, private_base, archive, *, today):
    """Read the exact private commit under the existing lane's preflight.

    A missing or malformed optional source must not stop unrelated music
    lanes. Keep the existing archive unchanged and hold just this source.
    """
    if archive is None:
        return archive
    scope.require(isinstance(archive, dict) and FIELD not in archive
                  and type(today) is dt.date)
    from scripts import music_booking_roster_nominations as roster
    from scripts import music_festival_archive_production as production
    from scripts import music_publisher_registry_git as store
    from scripts import musicbrainz_match_storage as match
    try:
        # The existing lane checks both remote heads, and uses an authenticated
        # full Git object history even if this file is omitted by sparse checkout.
        match.check_checkout(private, private_base)
        raw = production.read_raw(private, private_base)
        if raw is None:
            return archive
        config = production.config_for_production(store.decode(store.git(
            public, "show", public_base + ":" + engine.REGISTRY)))
        history = store.decode(store.git(public, "show", public_base + ":" + engine.HISTORY))
        state = store.decode(raw)
        engine.validate(state, engine.registry(config, history), today)
        if not any(row["snapshots"] for row in state["pages"].values()):
            return archive
        index = roster.committed_index(public, public_base, private, private_base,
                                        today=today, archive=archive)
        names = eligible(state, config, history, today=today, name_index=index)
        return dict(archive, **{FIELD: names}) if names else archive
    except (ValueError, KeyError, TypeError, OSError):
        warnings.warn("Optional festival archive nominations held", RuntimeWarning)
        return archive
