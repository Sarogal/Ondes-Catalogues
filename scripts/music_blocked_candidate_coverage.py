"""Read-only coverage and review queue for musical blockers.

The common index provides identity candidates, not event authority. The queue
is private and must not be logged or published. No source fetching or changes
to the existing Publisher, quotas, event or artist approval state.
"""
import datetime as dt
from collections import defaultdict

from automation.concerts import open_world_frontier as frontier
from scripts import concert_artist_scope_contract as scope
from scripts import music_common_name_index as common
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as match

BUCKETS = {"genre_unknown", "genre_tag_review"}
GENERIC = {"concert", "concert du dimanche", "concert tot", "open mic",
           "scene ouverte", "jeudi chanson", "premiere partie", "1re partie",
           "1ere partie", "support act", "opening act", "special guest",
           "guests", "surprise", "tba", "a confirmer", "artiste inconnu"}
STATUSES = ("accepted_identity_candidate", "known_not_accepted", "ambiguous",
            "needs_identity_review", "unknown", "no_named_artist")


def _names(candidate, index):
    explicit = candidate.get("officialArtistNames")
    if "officialArtistNames" in candidate:
        if (not isinstance(explicit, list) or not explicit
                or not all(scope.exact(n) for n in explicit)):
            return []
        names = explicit
    else:
        names = frontier.observed_artists(candidate)
    out = {}
    for name in names:
        key = scope.exact(name)
        if not key:
            continue
        result = index.lookup(name)
        # A real, recognized artist may have an unusual name. Generic
        # unrecognized event titles must not fill the artist research queue.
        if (scope.folded(name) in GENERIC
                and result["status"] in ("unknown", "needs_identity_review", "invalid")):
            continue
        out[key] = (name, result)
    return list(out.values())


def _public_matches(catalogue):
    """Index existing published dates; never trust a candidate's public flag."""
    by_day_artist = defaultdict(list)
    if catalogue is None:
        return by_day_artist
    scope.require(isinstance(catalogue, dict)
                  and catalogue.get("schemaVersion") == 1
                  and isinstance(catalogue.get("events"), list)
                  and isinstance(catalogue.get("venues"), list))
    venues = {v["id"]: v for v in catalogue["venues"]}
    for event in catalogue["events"]:
        if event.get("status") != "confirmed":
            continue
        venue = venues.get(event.get("venueId"), {})
        for aid in event.get("artistIds", []):
            by_day_artist[(event["date"], "catalogue:"+aid)].append(
                (event, venue))
    return by_day_artist


def _same_place(candidate, event, venue):
    # Source URL alone may be an agenda containing many events. The caller
    # already matched a named local artist and the exact date.
    url = candidate.get("sourceUrl")
    if isinstance(url, str) and url and url == event.get("officialUrl"):
        return True
    vid = candidate.get("venueIdIfKnown")
    if isinstance(vid, str) and vid and vid == event.get("venueId"):
        return True
    city, site = scope.folded(candidate.get("city")), scope.folded(candidate.get("venue"))
    return bool(city and site and city == scope.folded(venue.get("city"))
                and site == scope.folded(venue.get("name")))


def _group(queue, locations):
    """Bundle compatible observations for review, not event dedup authority."""
    groups = []
    for row in queue:
        place = locations[row["candidateKey"]]
        ids = set(row["acceptedIdentityHints"])
        target = next((g for g in groups
                       if place[1] and place[2] and g["_place"] == place
                       and ids.intersection(g["acceptedIdentityHints"])), None)
        if target is None:
            groups.append({**row, "candidateKeys":[row["candidateKey"]], "_place":place})
        else:
            target["candidateKeys"].append(row["candidateKey"])
            target["acceptedIdentityHints"] = sorted(ids | set(target["acceptedIdentityHints"]))
    for group in groups:
        del group["_place"]
    return groups


def analyze(registry, index, *, today, catalogue=None):
    scope.require(type(today) is dt.date and isinstance(index, common.NameIndex)
                  and isinstance(registry, dict)
                  and registry.get("schema") == "grossesondes.concert.intake.v1"
                  and isinstance(registry.get("items"), dict))
    published = _public_matches(catalogue)
    likely_published = 0
    ambiguity_reviews = 0
    locations = {}
    counts = dict.fromkeys(STATUSES, 0)
    queue = []
    research = defaultdict(set)
    future = 0
    for key, row in registry["items"].items():
        if not isinstance(row, dict) or row.get("status") != "pending_review":
            continue
        c = row.get("candidate")
        if not isinstance(c, dict):
            continue
        try:
            day = dt.date.fromisoformat(c["date"])
            if day.isoformat() != c["date"] or day < today:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        future += 1
        if (c.get("reviewBucket") not in BUCKETS or c.get("publicationAllowed") is not False
                or c.get("reviewRequired") is not True or c.get("cancellationNotice") is True):
            continue
        names = _names(c, index)
        found = {result["status"] for _, result in names}
        # One accepted performer is enough to prioritize event verification,
        # not enough to prove the complete lineup or actual identity.
        status = next((s for s in STATUSES[:-1] if s in found),
                      "no_named_artist")
        counts[status] += 1
        for name, result in names:
            if result["status"] in ("known_not_accepted", "unknown"):
                research[scope.exact(name)].add(day)
        ambiguous = sorted({hint for _, result in names
                            for hint in result.get("ambiguousIdentityHints", [])})
        if status == "accepted_identity_candidate" or ambiguous:
            accepted = sorted({result["identityKey"] for _, result in names
                               if result["status"] == "accepted_identity_candidate"})
            scope.require(isinstance(key, str) and bool(key))
            matches = [pair for aid in (accepted or ambiguous)
                       for pair in published.get((day.isoformat(), aid), ())]
            if any(_same_place(c, event, venue) for event, venue in matches):
                # This is a review-queue hold only. The original observation
                # is preserved, and no new event or ledger status is changed.
                likely_published += 1
                continue
            locations[key] = (day.isoformat(), scope.folded(c.get("city")),
                              scope.folded(c.get("venue")))
            # Unresolved names never supply a grouping key or accepted ID.
            # Keep their source records independent for identity verification.
            if not accepted:
                ambiguity_reviews += 1
            queue.append({"candidateKey":key,"date":day.isoformat(),
                          **({"ambiguousIdentityHints": ambiguous,
                              "requiresDisambiguation": True} if not accepted else {}),
                          "acceptedIdentityHints":accepted,
                          "requiresIndependentEventIdentity":True,
                          "eventPublicationAllowed":False})
    queue.sort(key=lambda row:(row["date"], row["candidateKey"]))
    grouped = _group(queue, locations)
    report = {"futurePendingRecords":future,"musicalBlockerRecords":sum(counts.values()),
              "byMatchStatus":counts,"reviewQueueRecords":len(queue),
              "likelyAlreadyPublishedRecords":likely_published,
              "identityDisambiguationRecords":ambiguity_reviews,
              "reviewQueueGroups":len(grouped),
              "distinctResearchNames":len(research),
              "researchNamesBlockingMultipleDays":sum(len(v)>1 for v in research.values()),
              "eventPublicationAllowed":False,"persistencePerformed":False}
    return report, grouped


def committed(snapshot, *, today):
    """Use only the same authenticated private revision as the common index."""
    snapshot.check_heads()
    raw = match.committed_bytes(snapshot.private, snapshot.private_base, match.INTAKE_REGISTRY)
    scope.require(raw is not None)
    report, queue = analyze(git_store.decode(raw), snapshot.name_index(today=today), today=today,
                            catalogue=snapshot._catalogue)
    snapshot.check_heads()
    return report, queue
