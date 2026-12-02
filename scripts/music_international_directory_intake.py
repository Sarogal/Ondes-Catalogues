"""Adapt private directory observations into untrusted scheduler hints.

Never write the private index to public Git. Exact agreement of public IDs
and normalized labels is a routing hint only; the independent client remains
the only source of admission evidence. No private artist IDs or labels are
returned. Malformed or ambiguous buckets cannot supply candidate pairs.
"""
import datetime as dt
from collections import defaultdict

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_admission_scheduler as scheduler

SCHEMA = "grossesondes.music.existing-directory-index.v1"


def hints(index, *, today):
    scope.require(type(today) is dt.date and isinstance(index, dict)
                  and index.get("schema") == SCHEMA
                  and index.get("publicationAllowed") is False
                  and type(index.get("approvalsProposed")) is int
                  and index["approvalsProposed"] == 0
                  and isinstance(index.get("nameBuckets"), dict)
                  and len(index["nameBuckets"]) <= scheduler.MAX_HINTS)
    as_of = dt.date.fromisoformat(index["asOf"])
    scope.require(as_of <= today)
    pairs = set()
    owners = defaultdict(set)
    valid = []
    for key, bucket in index["nameBuckets"].items():
        scope.require(isinstance(key, str) and bool(key) and len(key) <= 160
                      and isinstance(bucket, dict)
                      and isinstance(bucket.get("observations"), list)
                      and len(bucket["observations"]) <= 100
                      and bucket.get("identityAuthenticated") is False
                      and bucket.get("genreAuthenticated") is False
                      and bucket.get("publicationAllowed") is False
                      and bucket.get("concertVerified") is False)
        ids = defaultdict(set)
        for row in bucket["observations"]:
            scope.require(isinstance(row, dict)
                          and row.get("normalizedName") == key
                          and row.get("identityAuthenticated") is False
                          and row.get("genreAuthenticated") is False
                          and row.get("publicationAllowed") is False)
            source, ident = row.get("source"), row.get("externalId")
            scope.require((source == "wikidata" and contract.qid(ident))
                          or (source == "musicbrainz" and contract.mbid(ident)))
            scope.require(dt.date.fromisoformat(row["observedAt"]) <= as_of)
            ids[source].add(ident)
            owners[(source, ident)].add(key)
        if (bucket.get("directoryNameOverlap") is not True
                or bucket.get("identifierConflictOrAlias") is not False
                or set(ids) != {"wikidata", "musicbrainz"}
                or any(len(values) != 1 for values in ids.values())):
            continue
        q, m = next(iter(ids["wikidata"])), next(iter(ids["musicbrainz"]))
        valid.append((key, q, m))
    for key, q, m in valid:
        if owners["wikidata", q] == {key} and owners["musicbrainz", m] == {key}:
            pairs.add((q, m))
    return [{"wikidataId": q, "musicbrainzId": m, "blockedDates": 0}
            for q, m in sorted(pairs)]
