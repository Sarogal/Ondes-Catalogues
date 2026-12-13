"""Bounded offline visual inventory using already available Wikidata entities.

Only full current entity responses supplied by an independently trusted
caller. No query, scheduler reservation, file write or artwork download.
Counts are record-level, not a census of distinct real-world artists.
A stale or held observation is never evidence of missing artwork.
"""
import copy
import datetime as dt

from scripts import music_visual_encyclopedia as visual
from scripts import music_common_name_index as common
from scripts import concert_artist_scope_contract as scope

SCHEMA="grossesondes.music.visual-inventory.preview.v1"
MAX_BATCH=10
FRESH_DAYS=30


def context(*,current,history,single_state,international_state,genre_attested,today):
    visual.require(type(today) is dt.date)
    index=common.NameIndex(current,history,single_state,international_state,
                           genre_attested=genre_attested,today=today)
    candidates={k:r["name"] for k,r in single_state["artists"].items()
                if r["source"]=="wikidata"}
    candidates.update({"reciprocal:"+q:r["name"]
                       for q,r in international_state["artists"].items()})
    eligible={}
    for key,name in candidates.items():
        hint=index.lookup(name)
        if hint["status"]=="accepted_identity_candidate" and hint["identityKey"]==key:
            eligible[key]=name
    return index,candidates,eligible


def coverage(state,index,candidates,eligible,today):
    visual.validate(state)
    report={"knownMusicalRecords":index.counts()["knownIdentityRecords"],
            "acceptedMusicalRecords":index.counts()["acceptedIdentityRecords"],
            "qidBoundAdmissionRecords":len(candidates),
            "eligibleQidRecords":len(eligible),
            "qidRecordsHeld":len(candidates)-len(eligible),
            "unobserved":0,"stale":0,"freshWithCandidates":0,
            "freshWithoutDeclaredLogo":0,"activeCandidateAssociations":0,
            "distinctCandidateFiles":0,"sharedCandidateFiles":0,
            "withdrawnCandidateAssociations":0,"inactiveObservedRecords":0,
            "verifiedVisualReferences":0}
    files={}
    for key,name in eligible.items():
        row=state["artists"].get(key)
        if row is None:
            report["unobserved"]+=1
            continue
        day=visual.date(row["lastObserved"])
        visual.require(day<=today)
        if (today-day).days>=FRESH_DAYS or scope.exact(name)!=scope.exact(row["name"]):
            report["stale"]+=1
            continue
        report["freshWithCandidates" if row["files"] else "freshWithoutDeclaredLogo"]+=1
        report["activeCandidateAssociations"]+=len(row["files"])
        report["withdrawnCandidateAssociations"]+=len(row["withdrawnFiles"])
        for filename in row["files"]:
            files.setdefault(filename,set()).add(key)
    report["distinctCandidateFiles"]=len(files)
    report["sharedCandidateFiles"]=sum(len(keys)>1 for keys in files.values())
    report["inactiveObservedRecords"]=len(set(state["artists"])-set(eligible))
    visual.require(sum(report[k] for k in ("unobserved","stale","freshWithCandidates",
                   "freshWithoutDeclaredLogo"))==report["eligibleQidRecords"])
    return report


def preview(state,entities,*,current,history,single_state,international_state,
            genre_attested,today):
    """Return a proposed sidecar and aggregate report; no durable commit."""
    visual.validate(state)
    visual.require(type(entities) is dict and len(entities)<=MAX_BATCH and
                   all(type(k) is str and 0<len(k)<=64 for k in entities))
    args=dict(current=current,history=history,single_state=single_state,
              international_state=international_state,genre_attested=genre_attested,
              today=today)
    index,candidates,eligible=context(**args)
    before=coverage(state,index,candidates,eligible,today)
    result=copy.deepcopy(state)
    report={"schema":SCHEMA,"status":"simulated","provided":len(entities),
            "observed":0,"unchanged":0,"heldIdentity":0,"heldEntity":0,
            "newLogoAssociations":0,"withdrawnLogoAssociations":0,
            "coverageBefore":before,"coverageAfter":None,
            "networkRequests":0,"imageDownloads":0,"registryWrites":0,
            "productionWrites":0,"publicationAllowed":False,
            "eventPublicationAllowed":False,"simulationOnly":True}
    for key in sorted(entities):
        if key not in eligible:
            report["heldIdentity"]+=1
            continue
        try:
            # A full independently obtained claims response is the caller
            # contract; missing or partial entities cannot be substituted.
            raw=entities[key]
            visual.require(type(raw) is dict and raw.get("id")==key.split(":",1)[1]
                           and type(raw.get("claims")) is dict)
            next_state=visual.observe(result,raw,identity_key=key,**args)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            report["heldEntity"]+=1
            continue
        prior=result["artists"].get(key,{"files":[]})
        row=next_state["artists"][key]
        report["observed"]+=1
        report["unchanged"]+=int(next_state==result)
        report["newLogoAssociations"]+=len(set(row["files"])-set(prior["files"]))
        report["withdrawnLogoAssociations"]+=len(set(prior["files"])-set(row["files"]))
        result=next_state
    report["coverageAfter"]=coverage(result,index,candidates,eligible,today)
    visual.require(report["observed"]+report["heldIdentity"]+report["heldEntity"]
                   ==report["provided"])
    return result,report
