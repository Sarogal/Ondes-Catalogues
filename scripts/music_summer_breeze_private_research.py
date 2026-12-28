"""Append-only bounded Summer Breeze programme observations; no admission."""
import copy
from datetime import date
import re

from scripts import music_summer_breeze_preview as reader

SCHEMA = "grossesondes.music.summer-breeze-private-research.v1"
MAX_SNAPSHOTS = 64
HASH = re.compile(r"[0-9a-f]{64}")
FIELDS = {"schema","source","slug","declaredEdition","editionVerified","observedOn",
          "documentSha256","labelsVerifiedAgainstDocument","sourceAuthenticated",
          "coverage","performanceVerified","publicationAllowed","approvalsProposed","rows"}


def empty():
    return {"schema":SCHEMA,"snapshots":{},"publicationAllowed":False}


def validate(state, *, today):
    reader.require(type(today) is date and isinstance(state,dict) and set(state)==set(empty())
                   and state["schema"]==SCHEMA and state["publicationAllowed"] is False
                   and isinstance(state["snapshots"],dict) and len(state["snapshots"])<=MAX_SNAPSHOTS)
    for key,report in state["snapshots"].items():
        reader.require(isinstance(report,dict) and set(report)==FIELDS
                       and report["schema"]==reader.SCHEMA and report["source"]==reader.SOURCE
                       and report["slug"]=="summer-breeze"
                       and type(report["declaredEdition"]) is int and report["declaredEdition"]==reader.EDITION
                       and 1990<=reader.EDITION<=today.year+2
                       and isinstance(report["observedOn"],str)
                       and isinstance(report["documentSha256"],str) and HASH.fullmatch(report["documentSha256"])
                       and report["labelsVerifiedAgainstDocument"] is True
                       and report["coverage"]=="unknown"
                       and type(report["approvalsProposed"]) is int and report["approvalsProposed"]==0
                       and all(report[k] is False for k in ("editionVerified","sourceAuthenticated",
                                     "performanceVerified","publicationAllowed")))
        day = date.fromisoformat(report["observedOn"])
        reader.require(day.isoformat()==report["observedOn"] and day<=today
                       and key==report["observedOn"]+":"+report["documentSha256"])
        reader.validate_rows(report["rows"])


def observe(prior, *, source, edition, observed_on, today, document):
    validate(prior,today=today)
    report = reader.preview(source,edition,observed_on,today,document)
    key = report["observedOn"]+":"+report["documentSha256"]
    result = copy.deepcopy(prior)
    if key in prior["snapshots"]:
        reader.require(prior["snapshots"][key]==report)
    else:
        reader.require(len(prior["snapshots"])<MAX_SNAPSHOTS)
        result["snapshots"][key]=report
    validate(result,today=today)
    return result
