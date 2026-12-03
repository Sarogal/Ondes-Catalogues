"""Private directory hints for later independent review of blocked concerts.

These are untrusted navigation/scheduling inputs, not an accepted artist,
not a verified identity and not genre or event publication authority.
"""
from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract

FIELDS = {"artistTypeHint","musicbrainzIdHints","genreQidHints",
          "identityAuthenticated","genreAuthenticated","eventPublicationAllowed"}


def project(entity, *, qid, name):
    """Reuse an already fetched raw entity; no I/O or follow-up request."""
    try:
        scope.require(isinstance(entity,dict) and contract.qid(qid)
                      and entity.get("id")==qid and entity.get("type")=="item"
                      and "missing" not in entity and scope.exact(name))
        labels=entity.get("labels")
        scope.require(isinstance(labels,dict) and any(
            scope.exact(row.get("value"))==scope.exact(name)
            for lang,row in labels.items() if lang in ("fr","en") and isinstance(row,dict)))
        kinds=contract.claim_values(entity,"P31","wikibase-item")
        scope.require(len(kinds)==1 and next(iter(kinds)) in contract.KIND)
        kind=contract.KIND[next(iter(kinds))]
        if kind=="Person":
            scope.require(bool(contract.claim_values(entity,"P106","wikibase-item")
                               & {"Q639669","Q177220"}))
        links=contract.claim_values(entity,"P434","external-id")
        scope.require(len(links)<=1)
        genres=contract.claim_values(entity,"P136","wikibase-item")
        result={"artistTypeHint":kind,"musicbrainzIdHints":sorted(links),
                "genreQidHints":sorted(genres),
                "identityAuthenticated":False,"genreAuthenticated":False,
                "eventPublicationAllowed":False}
        validate(result)
        return result
    except (ValueError,TypeError,KeyError,AttributeError):
        return None


def validate(value):
    scope.require(isinstance(value,dict) and set(value)==FIELDS
                  and value["artistTypeHint"] in ("Group","Person")
                  and all(value[k] is False for k in ("identityAuthenticated",
                      "genreAuthenticated","eventPublicationAllowed")))
    for key,valid,limit in (("musicbrainzIdHints",contract.mbid,1),
                            ("genreQidHints",contract.qid,100)):
        ids=value[key]
        scope.require(isinstance(ids,list) and len(ids)<=limit
                      and all(valid(i) for i in ids) and ids==sorted(set(ids)))
