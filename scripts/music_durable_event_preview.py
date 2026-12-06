"""Read-only event rehearsal. No approval or catalogue row can be exported."""
import datetime as dt

from pathlib import Path
import sys

# Concert adapters also support standalone execution and import sibling modules
# by their bare names. Install the same trusted path as the existing Publisher
# before importing any adapter, including in a fresh audit CLI process.
SOURCE_DIR = Path(__file__).resolve().parents[1] / "automation/concerts"
if str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))

from automation.concerts import dynamic_osm_official_proposals as proposals
from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_authenticated_snapshot as storage

OA = proposals.openagenda
verified = proposals.verified


CHECK_STAGES = ("candidate_identity", "openagenda_ids", "openagenda_fetch", "openagenda_event", "openagenda_genre_or_names", "openagenda_bill", "source_ownership", "official_fetch", "structured_event", "ordinary_replay", "named_bill", "event_identity", "durable_scope", "local_identity", "existing_event", "snapshot_heads")


def check(row, snapshot, today, *, fetch=verified.safe_fetch,
          observe_stage=lambda _: None):
    """Recheck a selected row using fresh official evidence and pinned state.

    Structured official venue pages can establish durable scope in shadow.
    OpenAgenda exports without typed performers provide identity hints only.
    All current Publisher checks remain mandatory for actual publication.
    """
    observe_stage("snapshot_heads")
    scope.require(isinstance(snapshot, storage.Snapshot) and type(today) is dt.date)
    snapshot.check_heads()
    catalogue = snapshot._catalogue
    url, date, vid, candidate = row
    observe_stage("candidate_identity")
    venue = proposals._site(catalogue, candidate)
    scope.require(vid == venue["id"] and proposals._detail(candidate) == url
                  and dt.date.fromisoformat(date) >= today
                  and candidate.get("date") == date
                  and candidate.get("reviewBucket") in proposals.REVIEW_BUCKETS
                  and candidate.get("publicationAllowed") is False
                  and candidate.get("reviewRequired") is True
                  and candidate.get("possibleExistingConcert") is False
                  and candidate.get("cancellationNotice") is not True)
    cache = {}
    if OA.is_openagenda_event_url(url):
        observe_stage("openagenda_ids")
        ids = (candidate.get("openAgendaUid"), candidate.get("openAgendaEventUid"))
        scope.require(all(ids))
        observe_stage("openagenda_fetch")
        raw = fetch(OA.official_export_url(*ids), cache)
        observe_stage("openagenda_event")
        url = OA.original_event_url_from_export(raw, url, agenda_uid=ids[0], event_uid=ids[1])
        observe_stage("openagenda_genre_or_names")
        try:
            names, _ = OA.verified_export(raw, url, date, venue,
                                         agenda_uid=ids[0], event_uid=ids[1])
            status = "ordinary_genre"
        except OA.MissingGenreEvidence:
            names = OA.verified_export_names(raw, url, date, venue,
                                            agenda_uid=ids[0], event_uid=ids[1])
            index = snapshot.name_index(today=today)
            scope.require(any(index.lookup(n)["status"] == "accepted_identity_candidate"
                              for n in names))
            # The export does not establish a typed performer or contradicting
            # genres' absence. Never manufacture a MusicGroup or grant scope.
            status = "openagenda_name_match_only"
        observe_stage("openagenda_bill")
        scope.require(OA.observed_export_bill_matches(candidate.get("leadArtist"),
                                                     names, raw, city=venue.get("city")))
    else:
        observe_stage("source_ownership")
        scope.require(proposals.official_source.official_origin(venue, url) is not None)
        observe_stage("official_fetch")
        html = fetch(url, cache)
        observe_stage("structured_event")
        nodes = verified.individual_event_nodes(html, accept_generic=False)
        if len(nodes) != 1:
            # Reuse the complete ordinary proposal + independent Publisher
            # replay, with no encyclopedia authority and no persistence.
            # Generic, microdata or visible HTML must supply their OWN genre.
            observe_stage("ordinary_replay")
            proposals.propose(row, catalogue, today, fetch=fetch)
            observe_stage("snapshot_heads")
            snapshot.check_heads()
            return "ordinary_genre"
        node = nodes[0]
        observe_stage("named_bill")
        bill = proposals.bridge.official_named_bill(node.get("performer"))
        scope.require(bill is not None and not bill[1])
        names = bill[0]
        scope.require(scope.exact(candidate.get("leadArtist","").split(" + ")[0])
                      in {scope.exact(n) for n in names})
        observe_stage("event_identity")
        aids, new = proposals.pairs._artists(names, catalogue)
        artists = {a["id"]:a for a in catalogue["artists"]}
        artists.update({a["id"]:a for a in new})
        eid = ("go-c-" + date.replace("-","") + "-" +
               proposals.intake.normalized(venue["city"]).replace(" ","-")[:72] + "-" +
               proposals.intake.normalized(names[0]).replace(" ","-")[:72])
        event = {"id":eid,"officialUrl":url,"date":date,"title":" + ".join(names),
                 "artistIds":aids,"venueId":vid}
        verified._event_identity(node, event, venue, artists)
        observe_stage("durable_scope")
        report = snapshot.durable_scope_for_bill(node, official_url=url,
                                                 proposed_event_id=eid, today=today)
        covered = report["performerScopes"]
        scope.require(report["coveredPerformers"] > 0)
        # Reusing a local name may not silently mint a different local ID.
        observe_stage("local_identity")
        scope.require(all(p is None or not p["identityKey"].startswith("catalogue:")
                          or p["identityKey"] == "catalogue:"+aid
                          for p,aid in zip(covered,aids)))
        status = ("durable_directory_identity" if any(p and
                  p["identityBasis"] == "attributed_directory_id" for p in covered)
                  else "durable_exact_name")
    observe_stage("existing_event")
    artist_ids, _ = proposals.pairs._artists(names, catalogue)
    scope.require(not any(e.get("officialUrl") == url or
                    (e.get("date") == date and e.get("venueId") == vid and
                     set(e.get("artistIds",[])).intersection(artist_ids))
                    for e in catalogue["events"]))
    observe_stage("snapshot_heads")
    snapshot.check_heads()
    return status
