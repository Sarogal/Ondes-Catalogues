"""Shared encyclopedia logo metadata, not visual admission or image reuse.

Pure transitions on caller-authenticated private snapshots. A privileged
caller must independently fetch the raw entity at the fixed Wikidata API.
Only admitted identities with an existing QID binding are eligible.
P154 is a discovery hint, never a licence, trusted logo or event proof.
No fetching, image decoding, scheduler, file writes or mail dependency.
"""
import copy
import datetime as dt
import re
import unicodedata

from scripts import concert_artist_scope_contract as scope
from scripts import music_common_name_index as common
from scripts import music_international_admission_contract as contract

SCHEMA="grossesondes.music.visual-encyclopedia.v1"
MAX_IDENTITIES=50000
MAX_FILES=32
FLAGS={"imageDownloaded":False,"visualReferenceVerified":False,
       "analysisRightsVerified":False,"displayRightsVerified":False,
       "eventPublicationAllowed":False}


def require(ok):
    if not ok:
        raise ValueError("visual_encyclopedia_held")


def empty():
    return {"schema":SCHEMA,"artists":{},"eventPublicationAllowed":False}


def date(value):
    require(type(value) is str)
    parsed=dt.date.fromisoformat(value)
    require(parsed.isoformat()==value)
    return parsed


def filename(value):
    # Store only a Commons filename, not a URL, filesystem path or bytes.
    # SVG is metadata only; no rendering or XML parsing is allowed here.
    require(type(value) is str and 1<=len(value)<=240 and
            len(value.encode("utf-8"))<=240 and value==value.strip() and
            unicodedata.normalize("NFC",value)==value and
            not any(c in value for c in "/\\:%?#[]{}<>|") and
            not any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value) and
            not value.startswith(".") and
            re.search(r"\.(?:svg|png|jpe?g|webp)$",value,re.I))
    return value.replace("_"," ")


def validate(state):
    require(type(state) is dict and set(state)==set(empty()) and
            state["schema"]==SCHEMA and state["eventPublicationAllowed"] is False
            and type(state["artists"]) is dict and len(state["artists"])<=MAX_IDENTITIES)
    for key,row in state["artists"].items():
        require(type(row) is dict and set(row)=={"wikidataId","name","firstObserved",
                "lastObserved","files","withdrawnFiles","revision",*FLAGS})
        require(contract.qid(row["wikidataId"]) and
                key in {"wikidata:"+row["wikidataId"],"reciprocal:"+row["wikidataId"]}
                and scope.exact(row["name"]) and
                date(row["firstObserved"])<=date(row["lastObserved"]) and
                type(row["revision"]) is int and row["revision"]>0 and
                all(row[k] is False for k in FLAGS))
        for field in ("files","withdrawnFiles"):
            values=row[field]
            require(type(values) is list and len(values)<=MAX_FILES and
                    all(filename(v)==v for v in values) and values==sorted(set(values)))
        require(not set(row["files"])&set(row["withdrawnFiles"]) and
                len(row["files"])+len(row["withdrawnFiles"])<=MAX_FILES)


def files_from_entity(entity):
    claims=entity.get("claims")
    require(type(claims) is dict)
    rows=claims.get("P154",[])
    require(type(rows) is list and len(rows)<=100)
    files=set()
    for row in rows:
        require(type(row) is dict and row.get("rank") in {"normal","preferred","deprecated"})
        if row["rank"]=="deprecated":
            continue
        snak=row.get("mainsnak")
        require(type(snak) is dict and snak.get("property")=="P154" and
                snak.get("datatype")=="commonsMedia")
        if snak.get("snaktype")=="novalue":
            # Explicit absence is distinct from an unknown value.
            require(len(rows)==1)
            continue
        # An unknown value must not erase a previously observed logo.
        require(snak.get("snaktype")!="somevalue")
        require(snak.get("snaktype")=="value")
        data=snak.get("datavalue")
        require(type(data) is dict and data.get("type")=="string")
        files.add(filename(data.get("value")))
    require(len(files)<=MAX_FILES)
    return sorted(files)


def observe(state,entity,*,identity_key,current,history,single_state,
            international_state,genre_attested,today):
    """Update a metadata sidecar; no artist admission is changed."""
    validate(state)
    require(type(today) is dt.date and type(identity_key) is str and
            type(entity) is dict and entity.get("type")=="item" and
            "missing" not in entity and contract.qid(entity.get("id")))
    qid=entity["id"]
    if identity_key=="wikidata:"+qid:
        admission=single_state["artists"].get(identity_key)
        require(type(admission) is dict and admission["source"]=="wikidata" and
                admission["sourceIdentifier"]==qid and
                not contract.claim_values(entity,"P434","external-id"))
    elif identity_key=="reciprocal:"+qid:
        admission=international_state["artists"].get(qid)
        require(type(admission) is dict and admission["wikidataId"]==qid and
                contract.claim_values(entity,"P434","external-id")=={admission["musicbrainzId"]})
    else:
        raise ValueError("visual_encyclopedia_held")
    index=common.NameIndex(current,history,single_state,international_state,
                           genre_attested=genre_attested,today=today)
    name=admission["name"]
    hint=index.lookup(name)
    require(hint["status"]=="accepted_identity_candidate" and
            hint["identityKey"]==identity_key and hint["eventPublicationAllowed"] is False)
    labels=entity.get("labels")
    require(type(labels) is dict and any(type(labels.get(lang)) is dict and
                scope.exact(labels[lang].get("value"))==scope.exact(name)
                for lang in ("fr","en")))
    kind=contract.claim_values(entity,"P31","wikibase-item")
    require(len(kind)==1 and contract.KIND.get(next(iter(kind)))==admission["artistType"])
    revision=entity.get("lastrevid")
    require(type(revision) is int and revision>0)
    files=files_from_entity(entity)
    old=state["artists"].get(identity_key)
    if old:
        require(date(old["lastObserved"])<=today and old["revision"]<=revision and
                scope.exact(old["name"])==scope.exact(name))
        if old["revision"]==revision:
            require(old["files"]==files)
        withdrawn=sorted((set(old["withdrawnFiles"])|set(old["files"]))-set(files))
    else:
        withdrawn=[]
    result=copy.deepcopy(state)
    result["artists"][identity_key]={"wikidataId":qid,"name":name,
                "firstObserved":old["firstObserved"] if old else today.isoformat(),
                "lastObserved":today.isoformat(),"revision":revision,
                "files":files,"withdrawnFiles":withdrawn,**FLAGS}
    validate(result)
    return result


def counts(state):
    validate(state)
    rows=state["artists"].values()
    return {"identitiesObserved":len(rows),
            "identitiesWithLogoCandidates":sum(bool(r["files"]) for r in rows),
            "activeFileCandidates":sum(len(r["files"]) for r in rows),
            "withdrawnFileCandidates":sum(len(r["withdrawnFiles"]) for r in rows),
            "verifiedVisualReferences":0,"eventPublicationAllowed":False}
