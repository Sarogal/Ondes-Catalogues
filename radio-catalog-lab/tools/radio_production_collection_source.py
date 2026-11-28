"""Select the latest successful reviewed rehearsal archive, never a partial run.

Read-only selection. No GitHub writes, scheduling, signing or publication.
"""
import re

WORKFLOW_ID=434104958
PATH=".github/workflows/radio-production-live-collection-rehearsal.yml"
BRANCH="feature/radio-production-preparation-20261128"
REPO_ID=1438875064
BOOTSTRAP_RUN=46196243935
BOOTSTRAP_SHA="65613db21e7d4a61142343606f9972a67a8034f7"
BOOTSTRAP_ARTIFACT=15283444271
BOOTSTRAP_DIGEST="sha256:f9b46c4cb043af7ab6d33f1c7defc311589b19539836f1ac25fe5af77c69b331"
BOOTSTRAP_MANIFEST="7e55cc9300f7b318b6646d3b373ea4082214c12f7abc154887a8ad9287a7de85"
NAME="radio-production-resumed-collection-state"


def select_run(runs,*,current_run,current_sha,reviewed_shas=()):
    if type(current_run) is not int or current_run<=BOOTSTRAP_RUN:
        raise ValueError("invalid current rehearsal run")
    allowed={current_sha,BOOTSTRAP_SHA,*reviewed_shas}
    if not all(isinstance(x,str) and re.fullmatch(r"[a-f0-9]{40}",x) for x in allowed):
        raise ValueError("invalid reviewed code anchor")
    if not isinstance(runs,list):
        raise ValueError("invalid workflow inventory")
    candidates=[]
    for row in runs:
        if not isinstance(row,dict) or row.get("id")==current_run:
            continue
        if (row.get("workflow_id")!=WORKFLOW_ID or row.get("path")!=PATH
                or row.get("head_branch")!=BRANCH or row.get("head_repository",{}).get("id")!=REPO_ID
                or row.get("status")!="completed" or row.get("conclusion")!="success"):
            continue
        rid=row.get("id")
        if type(rid) is int and BOOTSTRAP_RUN<=rid<current_run:
            candidates.append(row)
    if not candidates:
        raise ValueError("no successful prior collection; refuse cold start")
    latest=max(candidates,key=lambda x:x["id"])
    if latest.get("head_sha") not in allowed:
        raise ValueError("latest successful collection uses unreviewed code; refuse older fallback")
    return latest


def select_artifact(run,artifacts):
    matches=[a for a in artifacts if a.get("name")==NAME]
    if len(matches)!=1:
        raise ValueError("expected one exact collection archive")
    a=matches[0]
    if (a.get("expired") is not False or a.get("workflow_run",{}).get("id")!=run["id"]
            or type(a.get("id")) is not int or a["id"]<=0
            or not isinstance(a.get("digest"),str) or not re.fullmatch(r"sha256:[a-f0-9]{64}",a["digest"])
            or type(a.get("size_in_bytes")) is not int or not 0<a["size_in_bytes"]<=32*1024*1024):
        raise ValueError("invalid or expired collection archive")
    if run["id"]==BOOTSTRAP_RUN and (a["id"]!=BOOTSTRAP_ARTIFACT or a["digest"]!=BOOTSTRAP_DIGEST):
        raise ValueError("bootstrap collection archive changed")
    return a
