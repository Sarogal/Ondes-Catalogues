"""Adapt paginated private Wikidata research to a signed MusicBrainz scan.

No network, persistence, approval, or event authority. All ID hints are
untrusted until separately verified. Private labels and associations are
never returned by this adapter.
"""
from collections import defaultdict
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import musicbrainz_directory_batch as batch

CYCLE_SCHEMA = "grossesondes.music.wikidata-cycle.v1"
RESEARCH_SCHEMA = "grossesondes.music.festival-wikidata-research.v1"
MAX_CANDIDATES = 25_000
MAX_IDS_PER_CANDIDATE = 100


def private_envelope(value, schema):
    scope.require(isinstance(value, dict) and value.get("schema") == schema
                  and value.get("publicationAllowed") is False
                  and type(value.get("approvalsProposed")) is int
                  and value["approvalsProposed"] == 0)


def hints(state, *, today):
    scope.require(type(today) is dt.date)
    private_envelope(state, CYCLE_SCHEMA)
    research = state.get("research")
    private_envelope(research, RESEARCH_SCHEMA)
    as_of = dt.date.fromisoformat(research["asOf"])
    scope.require(as_of <= today)
    candidates = research.get("wikidataCandidates")
    scope.require(isinstance(candidates, dict) and len(candidates) <= MAX_CANDIDATES)
    owners = defaultdict(set)
    eligible = []
    for qid, row in candidates.items():
        scope.require(contract.qid(qid) and isinstance(row, dict)
                      and row.get("qid") == qid)
        for flag in ("identityAuthenticated", "genreAuthenticated",
                     "officialWebsiteAuthenticated", "concertVerified",
                     "publicationAllowed"):
            scope.require(row.get(flag) is False)
        ids = row.get("musicbrainzIdHints")
        scope.require(isinstance(ids, list) and len(ids) <= MAX_IDS_PER_CANDIDATE
                      and all(contract.mbid(mid) for mid in ids)
                      and len(ids) == len(set(ids)))
        first = dt.date.fromisoformat(row["firstObserved"])
        last = dt.date.fromisoformat(row["lastObserved"])
        scope.require(first <= last <= as_of)
        flags = ("identifierConflict", "externalNameAmbiguous",
                 "localNameAmbiguous", "identityReviewRequired")
        scope.require(all(type(row.get(flag)) is bool for flag in flags))
        for mid in ids:
            owners[mid].add(qid)
        if len(ids) == 1 and not any(row[flag] for flag in flags):
            eligible.append((qid, ids[0]))
    return [{"wikidataId": qid, "musicbrainzId": mid, "blockedDates": 0}
            for qid, mid in sorted(eligible) if owners[mid] == {qid}]


def reconcile(state, *, today, archive, expected_sha):
    candidates = hints(state, today=today)
    # The shared scan refuses an oversized lot instead of silently truncating.
    return batch.reconcile_pairs(candidates, archive=archive,
                                 expected_sha=expected_sha)
