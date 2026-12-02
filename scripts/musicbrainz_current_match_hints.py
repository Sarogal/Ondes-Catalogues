"""Use current private MusicBrainz matches only as independent-review hints.

A match never grants identity, genre, or event authority. Recheck candidate
eligibility against the current research checkpoint, not a historical name.
The caller must read both documents from a trusted private source. The
existing admission scheduler retains all budgets, holds and revocations.
"""
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_match_history as history
from scripts import musicbrainz_wikidata_research_batch as research

MAX_OBSERVATION_AGE = dt.timedelta(days=7)


def hints(memory, checkpoint, *, today):
    scope.require(type(today) is dt.date)
    history.validate(memory)
    current = research.hints(checkpoint, today=today)
    latest = memory["latest"]
    if latest is None:
        return []
    observed = history.day(latest["observedOn"])
    as_of = history.day(checkpoint["research"]["asOf"])
    scope.require(observed <= today and as_of <= today)
    # This is freshness of observations, not the age of the source archive.
    # A new scan of old data cannot authenticate the present-day identity.
    if today - observed > MAX_OBSERVATION_AGE or today - as_of > MAX_OBSERVATION_AGE:
        return []
    keys = set(latest["matchedKeys"])
    # Do not recover historical-only pairs or trust the previous checkpoint
    # after current ambiguity, conflicts, or removal have appeared.
    return [row for row in current
            if history.pair_key(row["wikidataId"], row["musicbrainzId"]) in keys]
