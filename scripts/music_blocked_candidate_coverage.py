"""Read-only coverage and review queue for musical blockers.

The common index provides identity candidates, not event authority. The queue
is private and must not be logged or published. No source fetching or changes
to the existing Publisher, quotas, event or artist approval state.
"""
import datetime as dt
from collections import Counter, defaultdict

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


def analyze(registry, index, *, today):
    scope.require(type(today) is dt.date and isinstance(index, common.NameIndex)
                  and isinstance(registry, dict)
                  and registry.get("schema") == "grossesondes.concert.intake.v1"
                  and isinstance(registry.get("items"), dict))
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
        if status == "accepted_identity_candidate":
            accepted = sorted({result["identityKey"] for _, result in names
                               if result["status"] == status})
            scope.require(isinstance(key, str) and bool(key))
            queue.append({"candidateKey":key,"date":day.isoformat(),
                          "acceptedIdentityHints":accepted,
                          "requiresIndependentEventIdentity":True,
                          "eventPublicationAllowed":False})
    queue.sort(key=lambda row:(row["date"], row["candidateKey"]))
    report = {"futurePendingRecords":future,"musicalBlockerRecords":sum(counts.values()),
              "byMatchStatus":counts,"reviewQueueRecords":len(queue),
              "distinctResearchNames":len(research),
              "researchNamesBlockingMultipleDays":sum(len(v)>1 for v in research.values()),
              "eventPublicationAllowed":False,"persistencePerformed":False}
    return report, queue


def committed(snapshot, *, today):
    """Use only the same authenticated private revision as the common index."""
    snapshot.check_heads()
    raw = match.committed_bytes(snapshot.private, snapshot.private_base, match.INTAKE_REGISTRY)
    scope.require(raw is not None)
    report, queue = analyze(git_store.decode(raw), snapshot.name_index(), today=today)
    snapshot.check_heads()
    return report, queue
