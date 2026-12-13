"""Independent targeted Wikidata review, not a production writer.

The protected caller must supply authenticated committed state and a fresh,
bounded directory request function under the shared service lease. This
module never constructs a network client, acquires a lease or persists
anything. The returned state is a proposal for that caller to validate
and commit; it is not permission to publish any concert.
"""
import copy
from pathlib import Path
import sys

from scripts import concert_artist_scope_contract as scope
from scripts import music_private_single_source_registry as single
from scripts import music_targeted_admission_plan as planner
from scripts import music_targeted_review_attempts as attempts

CONCERTS = str(Path(__file__).resolve().parents[1] / "automation/concerts")
if CONCERTS not in sys.path:
    sys.path.insert(0, CONCERTS)
import open_world_wikidata as directory


def review(intake, memory, single_state, international_state, *, today,
           request, genre_attested, include_revision=False):
    """Review at most one first-ranked target, with fresh name resolution.

    A nominal hint only selects a review. Re-search in both languages and
    retrieve current raw entities using the existing conservative homonym
    resolver. Changed identity, new cross-link or absent genre is withheld.
    Service errors propagate to the protected caller; never retry here.
    """
    scope.require(callable(request) and callable(genre_attested)
                  and type(include_revision) is bool)
    plan = planner.plan(intake, memory, single_state, international_state,
                        today=today, limit=1, route="wikidata_only")

    def result(status, state=None, *, failed_qid=None):
        proposed_memory = (copy.deepcopy(memory) if failed_qid is None else
                           attempts.record(memory, qid=failed_qid, outcome=status, today=today))
        return {"status": status, "registry": copy.deepcopy(single_state if state is None else state),
                "nameMemory": proposed_memory, "eventPublicationAllowed": False,
                "persistencePerformed": False}

    if not plan["candidates"]:
        linked = planner.plan(intake, memory, single_state, international_state,
                              today=today, limit=1, route="reciprocal")
        return result("reciprocal_required" if linked["candidates"] else "not_due")
    target = plan["candidates"][0]
    name, qid = target["artistNameHint"], target["wikidataIdHint"]
    responses = []
    raw = None

    def fresh(params):
        nonlocal raw
        action = params.get("action")
        expected = ("wbsearchentities", "wbsearchentities", "wbgetentities")
        scope.require(len(responses) < len(expected) and action == expected[len(responses)])
        responses.append(action)
        if action == "wbgetentities" and include_revision:
            scope.require(params.get("props") == "labels|aliases|claims")
            params = {**params,"props":"labels|aliases|claims|info"}
        value = request(params)
        if action == "wbgetentities":
            raw = copy.deepcopy(value)
        return value

    observed = directory.research(name, fresh)
    if observed.get("status") != "hypothesis" or observed.get("qid") != qid:
        return result("identity_unconfirmed", failed_qid=qid)
    projection = observed.get("directoryReviewHints")
    if projection is None:
        return result("evidence_unconfirmed", failed_qid=qid)
    if projection["musicbrainzIdHints"]:
        return result("reciprocal_required", failed_qid=qid)
    scope.require(len(responses) == 3 and isinstance(raw, dict)
                  and isinstance(raw.get("entities"), dict) and qid in raw["entities"])
    try:
        updated = single.admit_wikidata(single_state, raw["entities"][qid],
                     expected_qid=qid, expected_name=name, today=today,
                     genre_attested=genre_attested)
    except ValueError:
        return result("evidence_unconfirmed", failed_qid=qid)
    key = single.identity("wikidata", qid)
    scope.require(set(updated["artists"]) == set(single_state["artists"]) | {key}
                  and key not in single_state["artists"]
                  and all(updated["artists"][k] == v for k, v in single_state["artists"].items())
                  and updated["revoked"] == single_state["revoked"])
    return result("admission_proposed", updated)
