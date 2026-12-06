"""Plan a bounded private qualification batch from a current screen.

This is a read-only selection, NOT a reservation or permission to call APIs.
Trusted private state and current research must be authenticated by the
caller. The future batch runner must reserve/persist its own budget and
coordinate the existing directory scheduler and service holds.
"""
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_genre_screen_snapshot as snapshot
from scripts import musicbrainz_match_history as history
from scripts import musicbrainz_wikidata_research_batch as research
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_private_single_source_registry as single
from scripts import musicbrainz_batch_qualification as batch
from scripts import music_blocker_priorities as priority

# Prefer CC0-only genre leads for the first pilot; all are still eligible.
PRIORITY = {"wikidata_only": 0, "shared_genre": 1,
            "compatible_genres": 2, "musicbrainz_only": 3}


def select(memory, checkpoint, reciprocal_state, single_state, *,
           now, expected_sha, limit=batch.MAX_BATCH_IDS, intake=None, excluded_keys=()):
    """Select due candidates only; never supply genre hints as evidence.

    Prior single-source bindings are left to explicit reconciliation. No
    name-only merge, no retry of an existing hold, no stale archive reuse.
    """
    day = scheduler.day_for(now)
    scope.require(type(limit) is int and 1 <= limit <= batch.MAX_QUALIFY
                  and history.digest(expected_sha))
    snapshot.validate(memory)
    owners, revoked_q, revoked_m = scheduler.validate(reciprocal_state)
    single.validate(single_state)
    current = research.hints(checkpoint, today=day)
    report = memory["report"]
    observed = history.day(report["observedOn"])
    old_research = history.day(report["researchAsOf"])
    as_of = history.day(checkpoint["research"]["asOf"])
    scope.require(observed <= day and old_research <= as_of <= day)
    if reciprocal_state["day"] is not None:
        scope.require(history.day(reciprocal_state["day"]) <= day)
    if (day-observed > dt.timedelta(days=7) or day-as_of > dt.timedelta(days=7)
            or report["sourceSha256"] != expected_sha
            or reciprocal_state["reservation"] is not None
            or now < reciprocal_state["nextAllowedAt"]):
        return []
    eligible = {history.pair_key(row["wikidataId"], row["musicbrainzId"]) for row in current}
    bindings = set(single_state["artists"]) | set(single_state["revoked"])
    excluded = set(excluded_keys)
    scope.require(all(isinstance(k,str) for k in excluded))
    priorities = priority.by_qid(checkpoint,intake,today=day)
    candidates = []
    for row in report["privateCandidates"]:
        q, m = row["wikidataId"], row["musicbrainzId"]
        key = history.pair_key(q, m)
        if (key not in eligible or key in excluded or q in reciprocal_state["admissions"]["artists"]
                or m in owners or q in revoked_q or m in revoked_m
                or single.identity("wikidata", q) in bindings
                or single.identity("musicbrainz", m) in bindings):
            continue
        attempt = reciprocal_state["attempts"].get(key)
        if attempt and (attempt["status"] in ("reserved", "accepted") or now < attempt["retryAt"]):
            continue
        count, earliest = priorities.get(q,(0,0))
        candidates.append((-count, earliest, PRIORITY[row["genreConfidence"]], q, m))
    return [{"wikidataId": q, "musicbrainzId": m}
            for _, _, _, q, m in sorted(candidates)[:limit]]
