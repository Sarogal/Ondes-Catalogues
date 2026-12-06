"""Read-only scheduling hints for independently reviewing concert blockers.

No network, reservation, mutation, admission or event authority. Directory
hints are not identity proof; the protected reviewer must independently
resolve identity and fetch fresh source data before using any candidate.
"""
import datetime as dt
from collections import Counter, defaultdict

from automation.concerts import open_world_frontier as frontier

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_admission_registry as international
from scripts import music_private_single_source_registry as single
from scripts import music_wikidata_name_review_hints as hints
from scripts import music_targeted_review_attempts as attempts

NAME_SCHEMA = "grossesondes.concert.wikidata-research.v1"
MAX_LIMIT = 24


def blocked_dates(intake, today):
    scope.require(isinstance(intake, dict)
                  and intake.get("schema") == "grossesondes.concert.intake.v1"
                  and isinstance(intake.get("items"), dict))
    dates = defaultdict(set)
    for record in intake["items"].values():
        if not isinstance(record, dict) or record.get("status") != "pending_review":
            continue
        lead = record.get("candidate")
        if (not isinstance(lead, dict) or lead.get("reviewBucket") not in {"genre_unknown", "genre_tag_review"}
                or lead.get("publicationAllowed") is not False
                or lead.get("reviewRequired") is not True
                or lead.get("cancellationNotice") is True):
            continue
        # A legacy intake often contains only leadArtist. Use the existing
        # investigation-name parser, never treat that field as official
        # event attribution. Explicit malformed/empty rosters stay held.
        if "officialArtistNames" not in lead:
            names = frontier.observed_artists(lead)
            names = [n for n in names if frontier.normalized(n) not in {
                "1re partie", "1ere partie", "1 er partie", "1 ere partie",
                "premiere partie", "premiere partie surprise", "support act",
                "opening act", "special guest", "guests", "surprise"}]
        else:
            names = lead["officialArtistNames"]
        if (not isinstance(names, list) or not 1 <= len(names) <= 30
                or not all(scope.exact(n) for n in names)):
            continue
        try:
            day = dt.date.fromisoformat(lead["date"])
            if day < today or day.isoformat() != lead["date"]:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        for name in names:
            if scope.folded(name) in {"concert", "concert du dimanche", "concert tot",
                                      "open mic", "scene ouverte", "jeudi chanson",
                                      "guest", "guests", "surprise", "premiere partie",
                                      "1re partie", "1ere partie", "support act",
                                      "opening act", "special guest", "tba", "a confirmer"}:
                continue
            dates[scope.exact(name)].add(day)
    return dates


def plan(intake, memory, single_state, international_state, *, today, limit=MAX_LIMIT, route=None):
    """Prioritize distinct future blocked dates, not duplicate observations.

    A linked directory identity must take the reciprocal route. Missing or
    stale projections never imply absence of a link. Known admissions,
    revocations and ambiguous names/identifiers are withheld, not merged.
    """
    scope.require(type(today) is dt.date and type(limit) is int and 1 <= limit <= MAX_LIMIT
                  and isinstance(memory, dict) and memory.get("schema") == NAME_SCHEMA
                  and memory.get("publicationAllowed") is False
                  and type(memory.get("approvalsProposed")) is int
                  and memory["approvalsProposed"] == 0
                  and isinstance(memory.get("entries"), dict))
    scope.require(route in (None, "wikidata_only", "reciprocal"))
    retry_rows = attempts.read(memory, today=today)
    single.validate(single_state)
    owners, revoked_q, revoked_m = international.validate(international_state)
    known_names = {scope.folded(row["name"]) for row in single_state["artists"].values()}
    known_names.update(scope.folded(row["name"]) for row in international_state["artists"].values())
    unavailable_q = set(international_state["artists"]) | revoked_q
    unavailable_m = set(owners) | revoked_m
    for identity in set(single_state["artists"]) | set(single_state["revoked"]):
        source, identifier = identity.split(":", 1)
        if source == "wikidata":
            unavailable_q.add(identifier)
        elif source == "musicbrainz":
            unavailable_m.add(identifier)
    dates = blocked_dates(intake, today)
    candidates = []
    name_counts, q_counts, m_counts = Counter(), Counter(), Counter()
    for entry in memory["entries"].values():
        scope.require(isinstance(entry, dict)
                      and entry.get("identityVerified") is False
                      and entry.get("publicationAllowed") is False)
        name = entry.get("artistName")
        key = scope.exact(name)
        folded = scope.folded(name)
        if key and folded:
            name_counts[folded] += 1
        if entry.get("status") != "hypothesis":
            continue
        qid = entry.get("qid")
        if not contract.qid(qid):
            continue
        q_counts[qid] += 1
        projection = entry.get("directoryReviewHints")
        if projection is None:
            continue
        hints.validate(projection)
        links = projection["musicbrainzIdHints"]
        mbid = links[0] if links else None
        if mbid:
            m_counts[mbid] += 1
        if key not in dates or not folded or folded in known_names:
            continue
        try:
            observed = dt.date.fromisoformat(entry["checkedAt"])
            if observed.isoformat() != entry["checkedAt"] or not 0 <= (today-observed).days <= 30:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        if qid in unavailable_q or mbid in unavailable_m:
            continue
        if not mbid and not (set(projection["genreQidHints"]) & contract.GENRES.keys()):
            continue
        candidates.append({"artistNameHint": name, "wikidataIdHint": qid,
                           "musicbrainzIdHint": mbid,
                           "route": "reciprocal" if mbid else "wikidata_only",
                           "distinctBlockedDates": len(dates[key]),
                           "earliestBlockedDate": min(dates[key]).isoformat()})
    eligible = [row for row in candidates
                if name_counts[scope.folded(row["artistNameHint"])] == 1
                and q_counts[row["wikidataIdHint"]] == 1
                and (row["musicbrainzIdHint"] is None or m_counts[row["musicbrainzIdHint"]] == 1)]
    eligible = [row for row in eligible
                if (route is None or row["route"] == route)
                and (row["route"] != "wikidata_only" or not attempts.held(
                    retry_rows, row["wikidataIdHint"], today=today))]
    eligible.sort(key=lambda r: (-r["distinctBlockedDates"], r["earliestBlockedDate"],
                                 scope.exact(r["artistNameHint"]), r["wikidataIdHint"]))
    return {"eligibleCandidates": len(eligible), "candidates": eligible[:limit],
            "networkQualificationAllowed": False, "admissionAllowed": False,
            "eventPublicationAllowed": False}
