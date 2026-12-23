"""Replay durable music scope from a freshly authenticated official bill.

This is a shadow policy, not event publication authority. A typed, named
first-party performer with an exact unique known name is a useful identity
match, not a proof against every possible unrecorded homonym. Explicit
directory identifiers must agree with the admission and known revocations.
Never copy historical event genre labels or restricted directory metadata.
"""
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_common_name_index as common
from scripts import music_publisher_admission_registry as historical
from scripts import music_publisher_directory_scope as directory
from scripts import music_international_admission_registry as reciprocal
from scripts import music_private_single_source_registry as single


def evaluate(raw, *, official_url, proposed_event_id, today, current, history,
             single_state, international_state, genre_attested, allow_generic_event=False,
             reviewed_archive=None):
    """Call only on an independently fetched first-party MusicEvent.

    Explicit shadow opt-in also supports an original generic Event whose
    caller has independently verified full event identity and typed bill.

    The caller still owes independent event date, address, source ownership,
    cancellation and duplicate checks. No proposed artist ID is an input.
    """
    scope.require(type(today) is dt.date and isinstance(raw, dict)
                  and type(allow_generic_event) is bool
                  and (raw.get("@type") in ("MusicEvent", ["MusicEvent"])
                       or (allow_generic_event and raw.get("@type") in ("Event", ["Event"])))
                  and isinstance(official_url, str) and official_url.startswith("https://")
                  and raw.get("url") == official_url
                  and isinstance(proposed_event_id, str) and 1 <= len(proposed_event_id) <= 160)
    people = raw.get("performer")
    people = people if isinstance(people, list) else [people]
    scope.require(1 <= len(people) <= 30
                  and all(isinstance(p, dict) and scope.exact(p.get("name"))
                          and scope.folded(p["name"]) for p in people)
                  and len({scope.folded(p["name"]) for p in people}) == len(people))
    # Do not let a favourable stored admission override any explicit genre
    # assertion. That assertion belongs to the ordinary event validator.
    scope.require(raw.get("genre") in (None, "", [])
                  and all(p.get("genre") in (None, "", []) for p in people))
    index = common.NameIndex(current, history, single_state, international_state,
                             genre_attested=genre_attested, today=today,
                             reviewed_archive=reviewed_archive)
    _, events, _, _ = historical.unpack(history)
    _, revoked_q, revoked_m = reciprocal.validate(international_state)
    single.validate(single_state)
    revoked = set(single_state["revoked"])
    proofs, archive_candidates, editorial_candidates = [], [], []
    for person in people:
        name = person["name"]
        result = index.lookup(name)
        proof = None
        try:
            ids = directory.identifiers(person)
            q, m = ids["wikidata"], ids["musicbrainz"]
            scope.require(q not in revoked_q and m not in revoked_m
                          and "wikidata:"+str(q) not in revoked
                          and "musicbrainz:"+str(m) not in revoked)
            scope.require(result["status"] == "accepted_identity_candidate")
            key = result["identityKey"]
            kind = "Group" if person["@type"] in ("MusicGroup", ["MusicGroup"]) else "Person"
            if key.startswith("archive:"):
                # The archive has already settled musical membership. A
                # unique official name is a useful identity lead, but not
                # independent proof that this is the same performer.
                # Keep these separate from durable performer coverage.
                scope.require(kind == "Group" and not person.get("sameAs"))
                archive_candidates.append({"identityKey": key,
                                           "archiveFestivals": result["archiveFestivals"],
                                           "requiresIndependentEventIdentity": True})
            elif key.startswith("editorial:"):
                # The human decision establishes scope, not the identity of
                # a performer in this fresh announcement. Keep both solo
                # artists and groups as research leads, not coverage.
                scope.require(not person.get("sameAs"))
                editorial_candidates.append({"identityKey": key,
                                             "requiresIndependentEventIdentity": True})
            elif key.startswith("catalogue:"):
                # The historical ledger has no authenticated directory-ID
                # binding. An asserted external identity must be resolved
                # separately, not silently equated with a local name.
                scope.require(q is None and m is None)
                aid = key.split(":",1)[1]
                for eid, row in sorted(events.items()):
                    if row["artistIds"] != [aid] or eid == proposed_event_id:
                        continue
                    try:
                        historical.verify(history, current, artist_id=aid,
                            source_event_id=eid, proposed_event_id=proposed_event_id,
                            official_artist_names=[name], genre_attested=genre_attested)
                    except ValueError:
                        continue
                    proof = {"identityKey":key,"source":"historical",
                             "identityBasis":"exact_official_name",
                             "sourceEventId":eid}
                    break
            else:
                if key.startswith("reciprocal:"):
                    row = international_state["artists"][key.split(":",1)[1]]
                    scope.require((q is None or q == row["wikidataId"])
                                  and (m is None or m == row["musicbrainzId"]))
                    source = "reciprocal"
                else:
                    row = single_state["artists"][key]
                    source = row["source"]
                    scope.require((q is None or (source == "wikidata" and
                                                 q == row["sourceIdentifier"]))
                                  and (m is None or (source == "musicbrainz" and
                                                     m == row["sourceIdentifier"])))
                scope.require(row["artistType"] == kind
                              and dt.date.fromisoformat(row["admittedAt"]) <= today)
                proof = {"identityKey":key,"source":source,
                         "identityBasis":("attributed_directory_id" if q or m
                                          else "exact_official_name")}
        except (ValueError, KeyError, TypeError):
            proof = None
        proofs.append(proof)
    return {"scope":"artist_music_only",
            "performerScopes":proofs,
            "archiveNameCandidates":archive_candidates,
            "editorialNameCandidates":editorial_candidates,
            "coveredPerformers":sum(p is not None for p in proofs),
            "allPerformersCovered":all(p is not None for p in proofs),
            "genreMetadataCopied":False,
            "eventPublicationAllowed":False}
