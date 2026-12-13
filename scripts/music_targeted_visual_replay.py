"""Offline bridge from a protected targeted admission replay to visual inventory.

An authenticated caller owns the musical input snapshots and the bounded
raw transcript. Replay the existing request sequence and admission checks
first. Return the unchanged musical proposal and a separate, optional
visual proposal. No production caller, lease acquisition, extra request,
storage commit, image download or publication. A missing revision cannot
be replaced by a timestamp or a guessed version.
"""
import copy

from scripts import music_wikidata_protected_targeted as targeted
from scripts import music_visual_encyclopedia as visual
from scripts import music_visual_inventory as inventory

SCHEMA="grossesondes.music.targeted-visual-replay.preview.v1"


def preview(args,transcript,state,*,current,history,today,now,include_revision=False):
    # Derive the target using the same authenticated planning inputs,
    # never accept a separate user-supplied identity hint.
    plan=targeted.planner.plan(*args,today=today,limit=1,route="wikidata_only")
    visual.require(len(plan["candidates"])==1)
    target=plan["candidates"][0]
    musical,delay=targeted.replay(args,transcript,today=today,target=target,now=now,
                                    include_revision=include_revision)
    # A visual fault must not rewrite a successful musical proposal,
    # the retry delay or the original input state.
    report={"schema":SCHEMA,"status":"not_applicable",
            "musicalOutcome":musical["status"],"visualObserved":0,
            "additionalNetworkRequests":0,"registryWrites":0,
            "productionWrites":0,"imageDownloads":0,
            "publicationAllowed":False,"simulationOnly":True,
            "inventory":None}
    prior=copy.deepcopy(state)
    if musical["status"]!="admission_proposed":
        return musical,delay,prior,report
    try:
        visual.validate(state)
        qid=target["wikidataIdHint"]
        key="wikidata:"+qid
        # The protected replay has already checked exact request parameters,
        # ordering, full consumption and the one-artist transition.
        row=transcript["rows"][-1]
        params=row["params"]
        visual.require(params["action"]=="wbgetentities" and
                       "claims" in params["props"].split("|") and
                       qid in params["ids"].split("|"))
        raw=row["response"]["entities"][qid]
        visual.require(type(raw) is dict and raw.get("id")==qid)
        if type(raw.get("lastrevid")) is not int or raw["lastrevid"]<=0:
            return musical,delay,prior,{**report,"status":"revision_unavailable"}
        proposed,metrics=inventory.preview(state,{key:raw},current=current,
                 history=history,single_state=musical["registry"],
                 international_state=args[3],genre_attested=targeted.genre,today=today)
        return musical,delay,proposed,{**report,
                 "status":"simulated" if metrics["observed"]==1 else "visual_held",
                 "visualObserved":metrics["observed"],"inventory":metrics}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
        return musical,delay,prior,{**report,"status":"visual_held"}
