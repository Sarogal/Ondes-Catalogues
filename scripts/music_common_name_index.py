"""Read-only common index of trusted musical admissions and known identities.

A lookup is a candidate identity hint, NOT independent event identification.
Never merges identities across registries by spelling. Historical admissions
are revalidated against current corrections before being indexed. No I/O.
"""
import datetime as dt
from collections import defaultdict

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_admission_registry as historical
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international


class NameIndex:
    def __init__(self, current, history, single_state, international_state, *, genre_attested,
                 today=None, reviewed_archive=None):
        archived, events, _, retired = historical.unpack(history)
        single.validate(single_state)
        _, revoked_q, revoked_m = international.validate(international_state)
        scope.require(callable(genre_attested)
                      and (today is None or type(today) is dt.date))

        def admitted_by(row):
            return today is None or dt.date.fromisoformat(row["admittedAt"]) <= today
        live = {k: historical.identity(v) for k, v in
                historical.indexed(current["artists"]).items()}
        retired |= historical.id_set(current.get("retiredArtistIds", []))
        self._exact = defaultdict(set)
        self._folded = defaultdict(set)
        self._accepted = set()
        self._records = {}

        def add(key, names, active_names, accepted):
            # Keep historical spellings as collision blockers, not as aliases
            # that can independently grant an identity candidate.
            self._records[key] = names[0]
            for label in names:
                if scope.folded(label):
                    self._folded[scope.folded(label)].add(key)
            for label in active_names:
                self._exact[scope.exact(label)].add(key)
            if accepted:
                self._accepted.add(key)

        admitted = set()
        for eid, row in events.items():
            aid = row["artistIds"][0]
            artist = archived[aid]
            try:
                historical.verify(history, current, artist_id=aid,
                    source_event_id=eid, proposed_event_id="name-index-not-an-event",
                    official_artist_names=[artist["name"]], genre_attested=genre_attested)
            except ValueError:
                continue
            admitted.add(aid)
        for aid in sorted(set(archived) | set(live)):
            old = archived.get(aid)
            row = live.get(aid, old)
            active = [row["name"], *row["aliases"]]
            names = list(dict.fromkeys(active + ([old["name"], *old["aliases"]] if old else [])))
            add("catalogue:"+aid, names, active, aid in admitted and aid not in retired)
        blocked = set(single_state["revoked"])
        for key, row in single_state["artists"].items():
            revoked = ((row["source"] == "wikidata" and row["sourceIdentifier"] in revoked_q)
                       or (row["source"] == "musicbrainz" and row["sourceIdentifier"] in revoked_m))
            add(key, [row["name"]], [row["name"]],
                not revoked and admitted_by(row) and genre_attested(row["genres"]))
        for q, row in international_state["artists"].items():
            revoked = ("wikidata:"+q in blocked or
                       "musicbrainz:"+row["musicbrainzId"] in blocked)
            add("reciprocal:"+q, [row["name"]], [row["name"]],
                not revoked and admitted_by(row) and genre_attested(row["genres"]))

        # Rebuild from the approved, content-pinned edition readers only.
        # Ordinary festival lineups and private candidate flags never qualify.
        self._festival_sources = {}
        self._manual_sources = {}
        if reviewed_archive is not None:
            from automation.concerts.music_editorial_profiles import membership
            scope.require(type(today) is dt.date and isinstance(reviewed_archive, dict))
            for fid, artist in membership(reviewed_archive, today).items():
                member = artist["membership"]
                names = [artist["name"]]
                if member["basis"] == "manual_editorial_decision":
                    key = "editorial:" + fid
                    self._manual_sources[key] = tuple(member["sources"])
                else:
                    key = "archive:" + fid
                    self._festival_sources[key] = tuple(member["festivals"])
                add(key, names, names, True)

    def lookup(self, name):
        exact, folded = scope.exact(name), scope.folded(name)
        candidates = self._exact.get(exact, set())
        collisions = self._folded.get(folded, set())
        key = None
        if not exact:
            status = "invalid"
        elif not folded:
            status = "needs_identity_review"
        elif len(collisions) > 1:
            status = "ambiguous"
        elif not candidates:
            status = "unknown" if not collisions else "needs_identity_review"
        elif len(candidates) != 1 or candidates != collisions:
            status = "ambiguous"
        else:
            candidate = next(iter(candidates))
            if candidate in self._accepted:
                status, key = "accepted_identity_candidate", candidate
            else:
                status = "known_not_accepted"
        result = {"status":status, "identityKey":key,
                "requiresIndependentEventIdentity":True,
                "eventPublicationAllowed":False}

        if status == "ambiguous" and any(k in self._festival_sources or k in self._manual_sources for k in candidates):
            # Never select an identity here. Permit a separate review of
            # exact admitted references, not folded-only similarities.
            result["ambiguousIdentityHints"] = sorted(candidates & self._accepted)
        if key in self._festival_sources:
            result["archiveFestivals"] = list(self._festival_sources[key])
        if key in self._manual_sources:
            result["editorialSources"] = list(self._manual_sources[key])
        return result

    def counts(self):
        return {"archiveAdmissionReferences":len(self._festival_sources),
                "manualAdmissionReferences":len(self._manual_sources),
                "knownIdentityRecords":len(self._records),
                "acceptedIdentityRecords":len(self._accepted),
                "ambiguousFoldedNames":sum(len(v)>1 for v in self._folded.values()),
                "eventPublicationAllowed":False}
