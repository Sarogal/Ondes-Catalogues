"""Durable bulk admissions from the raw evidence of the SAME reserved lot.

No promotion of historical private proof summaries. The isolated worker
revalidates fresh Wikidata entities and reciprocal MusicBrainz archive
identities after a complete authenticated scan. Only CC0-backed genre proofs
are admitted here. The parent compares the exact append-only delta with the
new qualification report before committing the public music registry.
"""
import copy

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_international_admission_registry as registry
from scripts import music_international_admission_contract as contract
from scripts import music_private_single_source_registry as single

CC0_SOURCE = {"wikidata:P136": "CC0-1.0"}


def _eligible(state, private, ticket, q, m):
    key = scheduler.pair_key(q,m)
    scope.require(key in ticket["keys"])
    owners, rq, rm = registry.validate(state["admissions"])
    blocked = set(private["artists"]) | set(private["revoked"])
    return (q not in state["admissions"]["artists"] and m not in owners
            and q not in rq and m not in rm
            and "wikidata:"+q not in blocked and "musicbrainz:"+m not in blocked)


class BulkAdmission:
    """One-use worker-side raw evidence accumulator, no I/O or persistence."""
    def __init__(self, state, private, ticket, *, now, genre_attested):
        scheduler.validate(state)
        single.validate(private)
        scope.require(state["reservation"] is None
                      and now >= state["nextAllowedAt"]
                      and ticket["reservedAt"] <= now
                      and scheduler.day_for(now) == scheduler.day_for(ticket["reservedAt"])
                      and (state["day"] is None or state["day"] <= scheduler.day_for(now).isoformat())
                      and callable(genre_attested))
        self.state = copy.deepcopy(state)
        self.private = copy.deepcopy(private)
        self.ticket = copy.deepcopy(ticket)
        self.today = scheduler.day_for(now)
        self.genre_attested = genre_attested

    def observe(self, wikidata, musicbrainz):
        q, m = wikidata["id"], musicbrainz["id"]
        proof = contract.verify(wikidata,musicbrainz,expected_qid=q,expected_mbid=m,
                                genre_attested=self.genre_attested)
        if proof["genreEvidenceLicenses"] != CC0_SOURCE:
            return
        if not _eligible(self.state,self.private,self.ticket,q,m):
            return
        self.state["admissions"] = registry.admit(self.state["admissions"],
                wikidata,musicbrainz,expected_qid=q,expected_mbid=m,
                today=self.today,genre_attested=self.genre_attested)

    def result(self):
        scheduler.validate(self.state)
        return copy.deepcopy(self.state)


def validate_transition(before, after, private, ticket, report, *, today):
    """Parent-side authorization of exact fresh worker delta, not admission.

    Inputs include the report from THIS bounded worker, never an old stored
    proof, and the same authenticated private/public revisions. A service
    hold must return an unchanged public ledger. Preserve all reservations,
    counters, old admissions, attempts and sticky revocations.
    """
    scheduler.validate(before)
    scheduler.validate(after)
    single.validate(private)
    scope.require(before["reservation"] is None and after["reservation"] is None
                  and all(after[k] == v for k,v in before.items() if k != "admissions")
                  and set(after) == set(before))
    old, new = before["admissions"], after["admissions"]
    scope.require(set(old) == set(new)
                  and all(new[k] == v for k,v in old.items() if k != "artists")
                  and all(new["artists"].get(k) == v for k,v in old["artists"].items()))
    expected = {}
    if report is not None:
        scope.require(report["observedOn"] == today.isoformat()
                      and report["sourceSha256"] == ticket["sourceSha256"]
                      and report["candidatePairs"] == len(ticket["keys"]))
        for proof in report["privateProofs"]:
            q,m = proof["wikidataId"],proof["musicbrainzId"]
            scope.require(scheduler.pair_key(q,m) in ticket["keys"])
            if proof["genreEvidenceLicenses"] != CC0_SOURCE:
                continue
            if not _eligible(before,private,ticket,q,m):
                continue
            row = {k:v for k,v in proof.items() if k != "requiresEditorialAdmission"}
            row.update(status="accepted",admittedAt=today.isoformat())
            scope.require(q not in expected)
            expected[q] = row
    actual = {q:v for q,v in new["artists"].items() if q not in old["artists"]}
    scope.require(actual == expected)
    return len(actual)
