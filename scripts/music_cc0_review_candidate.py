"""CC0-only independent-review candidate projection, not an admission.

Caller must obtain the raw Wikidata entity independently of discovery and
the identity projection from the verified signed MusicBrainz archive.
No supplementary MusicBrainz fields are accepted or used. Wikidata genre
claims are leads only; separate independently sourced musical evidence
and editorial authorization are still required.
"""
from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_genre_taxonomy as taxonomy


def candidate(wikidata, identity, *, expected_qid, expected_mbid):
    scope.require(contract.qid(expected_qid) and contract.mbid(expected_mbid)
                  and isinstance(wikidata, dict) and isinstance(identity, dict))
    scope.require(set(identity) == {"musicbrainzId", "wikidataId", "name", "artistType"}
                  and identity["wikidataId"] == expected_qid
                  and identity["musicbrainzId"] == expected_mbid)
    scope.require(wikidata.get("id") == expected_qid and wikidata.get("type") == "item")
    scope.require(contract.claim_values(wikidata, "P434", "external-id") == {expected_mbid})
    kinds = contract.claim_values(wikidata, "P31", "wikibase-item")
    scope.require(len(kinds) == 1
                  and contract.KIND.get(next(iter(kinds))) == identity["artistType"]
                  and identity["artistType"] in ("Person", "Group"))
    labels = wikidata.get("labels")
    name = scope.exact(identity["name"])
    scope.require(bool(name) and isinstance(labels, dict)
                  and name in {scope.exact(row.get("value"))
                               for lang, row in labels.items()
                               if lang in ("fr", "en") and isinstance(row, dict)})
    genres = contract.claim_values(wikidata, "P136", "wikibase-item")
    supported = sorted(genres.intersection(taxonomy.GENRES))
    scope.require(bool(supported))
    # Preserve the source and exact claim IDs. Never treat these directory
    # claims as independent confirmation of the artist's musical scope.
    return {"schema": "grossesondes.music.cc0-review-candidate.v1",
            "wikidataId": expected_qid, "musicbrainzId": expected_mbid,
            "name": identity["name"], "artistType": identity["artistType"],
            "genreQidHints": supported, "genreSource": "wikidata:P136",
            "identitySources": ["wikidata:P434", "musicbrainz:core"],
            "sourceLicense": "CC0-1.0",
            "identityAuthenticated": False, "genreAuthenticated": False,
            "requiresIndependentMusicalEvidence": True,
            "requiresEditorialAdmission": True, "eventPublicationAllowed": False}
