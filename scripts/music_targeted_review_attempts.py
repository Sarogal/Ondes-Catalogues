"""Private targeted-review retry memory, not musical or event evidence.

Only completed, unconfirmed independent reviews may create a row. Directory
discovery must preserve this memory verbatim; service failures belong to the
shared gate rather than to an artist. No I/O or publication authority.
"""
import copy
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract

FIELD = "targetedReviewAttempts"
MAX_ATTEMPTS = 50000
RETRY_DAYS = 7
OUTCOMES = frozenset(("identity_unconfirmed", "evidence_unconfirmed",
                      "reciprocal_required"))


def day(value):
    scope.require(isinstance(value, str))
    result = dt.date.fromisoformat(value)
    scope.require(result.isoformat() == value)
    return result


def read(memory, *, today=None):
    scope.require(isinstance(memory, dict)
                  and (today is None or type(today) is dt.date))
    rows = memory.get(FIELD, {})
    scope.require(isinstance(rows, dict) and len(rows) <= MAX_ATTEMPTS)
    for qid, row in rows.items():
        scope.require(contract.qid(qid) and isinstance(row, dict)
                      and set(row) == {"attemptedOn", "retryOn", "outcome"}
                      and isinstance(row["outcome"], str)
                      and row["outcome"] in OUTCOMES)
        attempted, retry = day(row["attemptedOn"]), day(row["retryOn"])
        scope.require((retry-attempted).days == RETRY_DAYS
                      and (today is None or attempted <= today))
    return rows


def held(rows, qid, *, today):
    return qid in rows and today < day(rows[qid]["retryOn"])


def record(memory, *, qid, outcome, today):
    scope.require(type(today) is dt.date and contract.qid(qid)
                  and isinstance(outcome, str) and outcome in OUTCOMES
                  and memory.get("publicationAllowed") is False
                  and memory.get("approvalsProposed") == 0
                  and isinstance(memory.get("entries"), dict))
    rows = read(memory, today=today)
    scope.require(not held(rows, qid, today=today))
    matches = [row for row in memory["entries"].values()
               if isinstance(row, dict) and row.get("qid") == qid
               and row.get("status") == "hypothesis"]
    scope.require(len(matches) == 1
                  and matches[0].get("identityVerified") is False
                  and matches[0].get("publicationAllowed") is False)
    result = copy.deepcopy(memory)
    result.setdefault(FIELD, {})[qid] = {
        "attemptedOn": today.isoformat(),
        "retryOn": (today+dt.timedelta(days=RETRY_DAYS)).isoformat(),
        "outcome": outcome}
    read(result, today=today)
    return result


def validate_transition(previous, updated, *, qid, outcome, today):
    """The protected writer must supply the independently attempted target."""
    scope.require(updated == record(previous, qid=qid, outcome=outcome, today=today))
    return updated
