"""Read-only aggregate coverage probe for selected MusicBrainz dump artists.

Genres and tags are deliberately measured separately. No tag is promoted to
a genre, no label or artist record is exported, no evidence or admission is
created. Only final unambiguous reciprocal ID matches contribute to coverage.
"""
from collections import Counter

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_genre_taxonomy as taxonomy
from scripts import musicbrainz_artist_dump as dump


def classify(row, field):
    if field not in row:
        return "absent", frozenset()
    values = row[field]
    if not isinstance(values, list) or len(values) > 1000:
        return "invalid", frozenset()
    if not values:
        return "empty", frozenset()
    labels = set()
    for value in values:
        if (not isinstance(value, dict) or not isinstance(value.get("name"), str)
                or not 1 <= len(value["name"]) <= 200
                or type(value.get("count")) is not int):
            return "invalid", frozenset()
        if value["count"] > 0:
            label = taxonomy.label_key(value["name"])
            if label:
                labels.add(label)
    if not labels:
        return "noPositive", frozenset()
    # Reviewed exact taxonomy only. This is coverage, not genre evidence.
    recognized = frozenset(q for q, label in taxonomy.GENRES.items()
                           if taxonomy.matches(label, labels))
    return "positive", recognized


def probe(candidates, *, archive, expected_sha):
    scope.require(isinstance(candidates, list) and 1 <= len(candidates) <= dump.MAX_TARGETS)
    expected, qids = {}, set()
    for item in candidates:
        scope.require(isinstance(item, dict))
        q, m = item.get("wikidataId"), item.get("musicbrainzId")
        scope.require(contract.qid(q) and contract.mbid(m)
                      and m not in expected and q not in qids)
        expected[m] = q
        qids.add(q)
    observations = {}
    def observe(row):
        observations[row["id"]] = {field: classify(row, field)
                                    for field in ("genres", "tags")}
    result = dump.scan(archive, set(expected), expected_sha, observe=observe)
    counters = {field: Counter() for field in ("genres", "tags")}
    matching = 0
    for identity in result["identities"]:
        mid = identity["musicbrainzId"]
        if expected[mid] != identity["wikidataId"]:
            continue
        matching += 1
        for field in counters:
            status, recognized = observations[mid][field]
            counters[field][status] += 1
            if recognized:
                counters[field]["reviewedTaxonomyOverlap"] += 1
    fields = ("absent", "invalid", "empty", "noPositive", "positive",
              "reviewedTaxonomyOverlap")
    return {"schema": "grossesondes.music.dump-genre-coverage.v1",
            "sourceSha256": result["sourceSha256"],
            "rowsScanned": result["rowsScanned"],
            "candidatePairs": len(expected), "matchedPairsCount": matching,
            "coverage": {field: {key: counts[key] for key in fields}
                         for field, counts in counters.items()},
            "genreEvidenceLicense": "CC-BY-NC-SA-3.0",
            "genreEvidenceSource": "MusicBrainz (MetaBrainz Foundation and contributors)",
            "commercialReuseCleared": False,
            "identityAuthenticated": False, "genreAuthenticated": False,
            "eventPublicationAllowed": False}
