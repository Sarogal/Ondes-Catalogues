"""Publisher-owned, read-only snapshot of musical admission authority.

The privileged caller supplies two fresh authenticated checkouts under the
existing publication lock. No candidate can supply a path, ref, registry or
alternate source. No network directory request, approval or catalogue write.
"""
from pathlib import Path
import copy
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as storage
from scripts import music_publisher_admission_registry as historical
from scripts import music_publisher_directory_scope as directory
from scripts import music_common_name_index as common_index
from scripts import music_durable_editorial_scope as durable_scope
from scripts import music_wikidata_lane_preflight as preflight
from scripts import music_wikidata_remote_lease as remote
from scripts import music_pilot_memory_bootstrap as memories
from scripts import musicbrainz_match_storage as match
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre


class Snapshot:
    def __init__(self, public, public_base, private, private_base):
        self.public, self.private = Path(public).resolve(), Path(private).resolve()
        self.public_base, self.private_base = public_base, private_base
        self.check_heads()
        public_state = preflight.publisher.load(self.public, public_base)
        self._single, _ = memories.single_load(self.private, private_base)
        self._international = public_state["admissions"]
        current_oid = storage.blob_at(self.public, public_base, storage.CATALOGUE_PATH)
        scope.require(current_oid is not None)
        current = storage.read_blob(self.public, current_oid)
        self._catalogue = current
        envelope = storage.prepare(self.public, public_base,
                                   genre_attested=genre, allow_bootstrap=False)
        archived, _, _, revoked = historical.unpack(envelope["registry"])
        self._artists = {}
        # Preserve *both* historical and live aliases for collision checking.
        for artist in [*archived.values(), *current["artists"]]:
            identity = historical.identity(artist)
            aid = identity["id"]
            self._artists.setdefault(aid, set()).update(
                [identity["name"], *identity["aliases"]])
        self._retired = revoked | historical.id_set(current.get("retiredArtistIds", []))
        self._live = historical.indexed(current["artists"])
        self.check_heads()

    def name_index(self, *, today=None):
        """Read-only identity candidates from the same authenticated snapshots."""
        self.check_heads()
        envelope = storage.prepare(self.public, self.public_base,
                                   genre_attested=genre, allow_bootstrap=False)
        from scripts.music_targeted_admission_plan import committed_archive
        archive = committed_archive(self.public, self.public_base)
        if today is None:
            today = dt.datetime.now(dt.timezone.utc).date()
        index = common_index.NameIndex(self._catalogue, envelope["registry"],
                                       self._single, self._international,
                                       genre_attested=genre, today=today,
                                       reviewed_archive=archive)
        self.check_heads()
        return index

    def durable_scope_for_bill(self, raw, *, official_url, proposed_event_id, today,
                               allow_generic_event=False):
        """Shadow scope only, evaluated against pinned trusted registers."""
        self.check_heads()
        envelope = storage.prepare(self.public, self.public_base,
                                   genre_attested=genre, allow_bootstrap=False)
        from scripts.music_targeted_admission_plan import committed_archive
        archive = committed_archive(self.public, self.public_base)
        result = durable_scope.evaluate(raw, official_url=official_url,
            proposed_event_id=proposed_event_id, today=today,
            current=self._catalogue, history=envelope["registry"],
            single_state=self._single, international_state=self._international,
            genre_attested=genre, allow_generic_event=allow_generic_event,
            reviewed_archive=archive)
        self.check_heads()
        return result

    def check_heads(self):
        scope.require(self.public != self.private
                      and storage.git(self.public, "remote", "get-url", "origin")
                        .decode().strip() in preflight.PUBLIC_ORIGINS)
        storage.pinned_main(self.public, self.public_base)
        scope.require(not storage.git(self.public, "status", "--porcelain",
                                      "--untracked-files=all").strip())
        match.check_checkout(self.private, self.private_base)
        # A concurrent main update is not a musical rejection. Keep the
        # exact revision guard, but preserve a distinct private diagnostic.
        if remote.remote_head(self.public) != self.public_base:
            raise ValueError("Authenticated music snapshot stale: public main changed")
        if remote.remote_head(self.private) != self.private_base:
            raise ValueError("Authenticated music snapshot stale: private main changed")

    def verify_bill(self, raw, *, official_url, independently_resolved_ids):
        """Read only independently fetched official MusicEvent performer data.

        A local ID is a separate trusted identity decision by the caller.
        An unknown performer uses None, never a slug guessed from its name.
        Reject incomplete or duplicate bills rather than using a subset.
        Return only editorial scope; date, venue, source ownership and
        publication approval must be checked by the real event validator.
        """
        self.check_heads()
        scope.require(isinstance(raw, dict) and raw.get("@type") in ("MusicEvent", ["MusicEvent"])
                      and isinstance(official_url, str) and official_url.startswith("https://")
                      and raw.get("url") == official_url)
        people = raw.get("performer")
        people = people if isinstance(people, list) else [people]
        scope.require(1 <= len(people) <= 30
                      and isinstance(independently_resolved_ids, list)
                      and len(people) == len(independently_resolved_ids)
                      and all(isinstance(p, dict) and scope.folded(p.get("name")) for p in people)
                      and len({scope.folded(p["name"]) for p in people}) == len(people))
        resolved = [a for a in independently_resolved_ids if a is not None]
        scope.require(all(isinstance(a, str) and a in self._live for a in resolved)
                      and len(resolved) == len(set(resolved)))
        proofs = []
        for person, aid in zip(people, independently_resolved_ids):
            if aid is not None:
                scope.require(aid not in self._retired
                              and scope.exact(person["name"]) == scope.exact(self._live[aid]["name"]))
            others = [name for key, names in self._artists.items() if key != aid
                      for name in sorted(names)]
            try:
                proof = directory.performer_scope(
                    person, self._single, self._international,
                    other_known_names=others, genre_attested=genre)
            except ValueError:
                proofs.append(None)
            else:
                proofs.append(proof)
        self.check_heads()
        return {"performerScopes": copy.deepcopy(proofs),
                "coveredPerformers": sum(p is not None for p in proofs),
                "allPerformersCovered": all(p is not None for p in proofs),
                "eventPublicationAllowed": False}


    def cc0_genres_for_bill(self, raw, *, official_url):
        """First publication pilot: only new, collision-free Wikidata artists.

        The taxonomy labels are local normalized labels supported by CC0
        claims. No MusicBrainz or official-site metadata is republished.
        Existing local IDs need a separate independent identity binding;
        never exclude their historical names based on a proposal's slug.
        """
        people = raw.get("performer")
        people = people if isinstance(people, list) else [people]
        result = self.verify_bill(raw, official_url=official_url,
                                  independently_resolved_ids=[None]*len(people))
        labels = set()
        for person, proof in zip(people, result["performerScopes"]):
            if proof is None or proof["source"] != "wikidata":
                continue
            qid = directory.identifiers(person)["wikidata"]
            row = self._single["artists"]["wikidata:"+qid]
            scope.require(row["genreEvidenceLicense"] == "CC0-1.0")
            labels.update(g for g in row["genres"] if genre([g]))
        self.check_heads()
        return sorted(labels)[:10]


    def archive_artist_for_bill(self, raw, *, official_url, today):
        return self._reviewed_artist_for_bill(raw, official_url=official_url, today=today,
                                             membership_basis="validated_festival_archives")

    def editorial_artist_for_bill(self, raw, *, official_url, today):
        return self._reviewed_artist_for_bill(raw, official_url=official_url, today=today,
                                             membership_basis="manual_editorial_decision")

    def _reviewed_artist_for_bill(self, raw, *, official_url, today, membership_basis):
        from scripts import music_archive_performer_scope as archive
        self.check_heads()
        profiles = archive.current_profiles(self.public, self.public_base, today,
                                            membership_basis=membership_basis)
        # A known competing identity or retirement needs a separate binding.
        blocked = {scope.folded(n) for names in self._artists.values() for n in names}
        for state in (self._single, self._international):
            blocked.update(scope.folded(row["name"]) for row in state["artists"].values())
        # A reviewed archive profile cannot resurrect a revoked directory
        # identity or bypass a competing registry reference under another name.
        blocked_keys = set(self._single["artists"]) | set(self._single["revoked"])
        blocked_keys.update("wikidata:" + q for q in self._international["artists"])
        blocked_keys.update("musicbrainz:" + row["musicbrainzId"]
                            for row in self._international["artists"].values())
        blocked_keys.update("wikidata:" + q for q in self._international["revokedWikidataIds"])
        blocked_keys.update("musicbrainz:" + m for m in self._international["revokedMusicBrainzIds"])
        result = archive.matched(raw, official_url, profiles, blocked, blocked_keys=blocked_keys)
        self.check_heads()
        return result

    def read_approvals(self):
        """Read only the fixed approved ledger at the same private revision."""
        self.check_heads()
        path = "automation/concerts/approved.json"
        row = storage.git(self.private, "ls-tree", "-z", self.private_base, "--", path)
        scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
        meta, name = row[:-1].split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        scope.require(mode == "100644" and kind == "blob" and name.decode() == path
                      and storage.SHA.fullmatch(oid))
        size = int(storage.git(self.private, "cat-file", "-s", oid))
        scope.require(0 < size <= 20_000_000)
        raw = storage.git(self.private, "cat-file", "blob", oid)
        scope.require(len(raw) == size)
        value = storage.decode(raw)
        scope.require(isinstance(value, dict)
                      and value.get("schema") == "grossesondes.concert.approvals.v1"
                      and isinstance(value.get("approvals"), list))
        self.check_heads()
        return value

    def assert_inputs(self, current, approvals):
        scope.require(current == self._catalogue and approvals == self.read_approvals())
