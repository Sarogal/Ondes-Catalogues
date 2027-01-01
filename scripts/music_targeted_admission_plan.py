"""Read-only scheduling hints for independently reviewing concert blockers.

No network, reservation, mutation, admission or event authority. Directory
hints are not identity proof; the protected reviewer must independently
resolve identity and fetch fresh source data before using any candidate.
"""
import datetime as dt
from collections import Counter, defaultdict

from automation.concerts import open_world_frontier as frontier
from automation.concerts.festival_music_encyclopedia import archive_observations, date, name_key, slug_ok, website

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_admission_registry as international
from scripts import music_private_single_source_registry as single
from scripts import music_wikidata_name_review_hints as hints
from scripts import music_targeted_review_attempts as attempts
from scripts import music_booking_roster_nominations as booking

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


def festival_dates(catalogue, today):
    """Festival nominations only, never concert blockers or genre proofs."""
    dates, spellings = defaultdict(set), defaultdict(set)
    if catalogue is None:
        return dates
    scope.require(isinstance(catalogue, dict) and catalogue.get("schema") == 1
                  and isinstance(catalogue.get("festivals"), list)
                  and len(catalogue["festivals"]) <= 5000)
    seen = set()
    for row in catalogue["festivals"]:
        scope.require(isinstance(row, dict) and isinstance(row.get("slug"), str)
                      and bool(row["slug"]) and row["slug"] not in seen)
        seen.add(row["slug"])
        if row.get("status") not in ("Confirmé", "Annoncé") or row.get("cancelled") is True:
            continue
        try:
            start, end = (dt.date.fromisoformat(row[k]) for k in ("startDate", "endDate"))
        except (ValueError, KeyError, TypeError):
            continue
        if start > end or end < today:
            continue
        names = row.get("lineup")
        if names is None:
            continue
        scope.require(isinstance(names, list) and len(names) <= 1000)
        for name in names:
            key, folded = scope.exact(name), scope.folded(name)
            if not key or not folded or folded in {"tba", "tbc", "special guest",
                "very special guest", "a venir", "surprise", "artistes a venir",
                "premiere partie", "support act", "opening act", "a confirmer"}:
                continue
            spellings[folded].add(key)
            dates[key].add(max(start, today))
    return {key: value for key, value in dates.items()
            if len(spellings[scope.folded(key)]) == 1}


def committed_festivals(repo, base):
    """Read the exact public commit, never a working-tree or intake copy."""
    from scripts import music_publisher_registry_git as storage
    oid = storage.blob_at(repo, base, storage.FESTIVALS_PATH)
    # Older fixture or repository without a Festivals catalogue: no nominations.
    return None if oid is None else storage.read_blob(repo, oid)


def merge_archives(baseline, supplement):
    """Add review-only editions in memory; never change the public archive."""
    if supplement is None:
        return baseline
    scope.require(isinstance(baseline, dict) and baseline.get("schema") == 2
                  and isinstance(baseline.get("knownFestivals"), list)
                  and isinstance(supplement, dict)
                  and set(supplement) == {"schema", "publicationAllowed", "approvalsProposed", "editions"}
                  and supplement["schema"] == "grossesondes.music.historical-editions.v1"
                  and supplement["publicationAllowed"] is False
                  and type(supplement["approvalsProposed"]) is int
                  and supplement["approvalsProposed"] == 0
                  and isinstance(supplement["editions"], list)
                  and len(supplement["editions"]) <= 1000)
    original = baseline["knownFestivals"]
    scope.require(all(isinstance(row, dict) for row in original))
    from automation.concerts.music_specialized_archive_admissions import independent_review_rows
    seen = defaultdict(list)
    for r in original:
        seen[(r.get("slug"), r.get("startDate"), r.get("endDate"))].append(r)
    added = []
    for row in supplement["editions"]:
        scope.require(isinstance(row, dict)
                      and set(row) == {"slug", "startDate", "endDate", "source",
                                       "corroboratingSource", "lineup", "coverage", "performanceVerified"}
                      and slug_ok(row["slug"]) and date(row["startDate"]) and date(row["endDate"])
                      and row["startDate"] <= row["endDate"]
                      and website(row["source"]) and website(row["corroboratingSource"])
                      and row["source"] != row["corroboratingSource"]
                      and row["coverage"] in {"partial", "complete_announced"}
                      and row["performanceVerified"] is False
                      and isinstance(row["lineup"], list) and 0 < len(row["lineup"]) <= 1000
                      and all(name_key(n) for n in row["lineup"]))
        scope.require(len({name_key(n) for n in row["lineup"]}) == len(row["lineup"]))
        key = (row["slug"], row["startDate"], row["endDate"])
        previous = seen[key]
        scope.require(not previous or independent_review_rows(previous, row))
        previous.append(row)
        added.append(dict(row))
    scope.require(len(original) + len(added) <= 5000)
    return dict(baseline, knownFestivals=original + added)


def committed_archive(repo, base):
    from scripts import music_publisher_registry_git as storage
    oid = storage.blob_at(repo, base, storage.FESTIVAL_HISTORY_PATH)
    baseline = None if oid is None else storage.read_blob(repo, oid)
    supplemental = storage.blob_at(repo, base, storage.MUSIC_HISTORY_PATH)
    merged = merge_archives(baseline, None if supplemental is None else storage.read_blob(repo, supplemental))
    from automation.concerts.music_editorial_profiles import ADMISSION_FIELD
    scope.require(merged is None or ADMISSION_FIELD not in merged)
    from automation.concerts.music_wacken_historical_nominations import FIELD, RECENT_FIELD, review_artifact, review_recent_artifact
    scope.require(merged is None or (FIELD not in merged and RECENT_FIELD not in merged))
    wacken_oid = storage.blob_at(repo, base, storage.WACKEN_HISTORICAL_RESEARCH_PATH)
    if wacken_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, wacken_oid)
        review_artifact(research)
        merged = dict(merged, **{FIELD: research})
        # The continuation is usable only with the pinned historical base.
        recent_oid = storage.blob_at(repo, base, storage.WACKEN_RECENT_HISTORICAL_RESEARCH_PATH)
        if recent_oid is not None:
            recent_research = storage.read_blob(repo, recent_oid)
            review_recent_artifact(recent_research)
            merged = dict(merged, **{RECENT_FIELD: recent_research})
    from automation.concerts import music_graspop_historical_nominations as graspop
    scope.require(merged is None or graspop.FIELD not in merged)
    graspop_oid = storage.blob_at(repo, base, storage.GRASPOP_HISTORICAL_RESEARCH_PATH)
    if graspop_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, graspop_oid)
        graspop.review_artifact(research)
        merged = dict(merged, **{graspop.FIELD: research})
    from automation.concerts import music_summer_breeze_historical_nominations as summer_history
    scope.require(merged is None or summer_history.FIELD not in merged)
    summer_oid = storage.blob_at(repo, base, storage.SUMMER_BREEZE_HISTORICAL_RESEARCH_PATH)
    if summer_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, summer_oid)
        summer_history.review_artifact(research)
        merged = dict(merged, **{summer_history.FIELD: research})
    from automation.concerts import music_brutal_assault_historical_nominations as brutal_history
    scope.require(merged is None or brutal_history.FIELD not in merged)
    brutal_oid = storage.blob_at(repo, base, storage.BRUTAL_ASSAULT_HISTORICAL_RESEARCH_PATH)
    if brutal_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, brutal_oid)
        brutal_history.review_artifact(research)
        merged = dict(merged, **{brutal_history.FIELD: research})
    from automation.concerts import music_maryland_deathfest_historical_nominations as maryland_history
    scope.require(merged is None or maryland_history.FIELD not in merged)
    maryland_oid = storage.blob_at(repo, base, storage.MARYLAND_DEATHFEST_HISTORICAL_RESEARCH_PATH)
    if maryland_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, maryland_oid)
        maryland_history.review_artifact(research)
        merged = dict(merged, **{maryland_history.FIELD: research})
    from automation.concerts import music_obscene_extreme_historical_nominations as obscene_history
    scope.require(merged is None or obscene_history.FIELD not in merged)
    obscene_oid = storage.blob_at(repo, base, storage.OBSCENE_EXTREME_HISTORICAL_RESEARCH_PATH)
    if obscene_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, obscene_oid)
        obscene_history.review_artifact(research)
        merged = dict(merged, **{obscene_history.FIELD: research})
    from automation.concerts import music_party_san_historical_nominations as party_history
    scope.require(merged is None or party_history.FIELD not in merged)
    party_oid = storage.blob_at(repo, base, storage.PARTY_SAN_HISTORICAL_RESEARCH_PATH)
    if party_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        research = storage.read_blob(repo, party_oid)
        party_history.review_artifact(research)
        merged = dict(merged, **{party_history.FIELD: research})
    manual_oid = storage.blob_at(repo, base, storage.MANUAL_EDITORIAL_ADMISSIONS_PATH)
    if manual_oid is not None:
        scope.require(isinstance(merged, dict) and merged.get("schema") == 2)
        merged = dict(merged, **{ADMISSION_FIELD: storage.read_blob(repo, manual_oid)})
    licensed_oid = storage.blob_at(repo, base, storage.LICENSED_HELLFEST_PATH)
    later_oid = storage.blob_at(repo, base, storage.LICENSED_HELLFEST_2010S_PATH)
    newest_oid = storage.blob_at(repo, base, storage.LICENSED_HELLFEST_2020S_PATH)
    motocultor_oid = storage.blob_at(repo, base, storage.LICENSED_MOTOCULTOR_PATH)
    annual_oid = storage.blob_at(repo, base, storage.LICENSED_MOTOCULTOR_ANNUAL_PATH)
    if isinstance(merged, dict):
        scope.require("licensedMotocultorAnnualReview" not in merged)
    if all(oid is None for oid in (licensed_oid, later_oid, newest_oid, motocultor_oid, annual_oid)):
        return merged
    scope.require(isinstance(merged, dict) and merged.get("schema") == 2
                  and "licensedHistoricalReview" not in merged
                  and "licensedHistoricalReview2010s" not in merged
                  and "licensedHistoricalReview2020s" not in merged
                  and "licensedMotocultorReview" not in merged)
    result = dict(merged)
    if licensed_oid is not None:
        from automation.concerts.licensed_hellfest_nominations import nominations
        licensed = storage.read_blob(repo, licensed_oid)
        nominations(licensed)  # fail closed before any consumer receives it
        result["licensedHistoricalReview"] = licensed
    if later_oid is not None:
        from automation.concerts.licensed_hellfest_2010s_nominations import review_artifact
        licensed = storage.read_blob(repo, later_oid)
        review_artifact(licensed)
        result["licensedHistoricalReview2010s"] = licensed
    if newest_oid is not None:
        from automation.concerts.licensed_hellfest_2020s_nominations import review_artifact
        licensed = storage.read_blob(repo, newest_oid)
        review_artifact(licensed)
        result["licensedHistoricalReview2020s"] = licensed
    if motocultor_oid is not None:
        from automation.concerts.licensed_motocultor_nominations import review_artifact
        licensed = storage.read_blob(repo, motocultor_oid)
        review_artifact(licensed)
        result["licensedMotocultorReview"] = licensed
    if annual_oid is not None:
        from automation.concerts.licensed_motocultor_annual_nominations import review_artifact
        licensed = storage.read_blob(repo, annual_oid)
        review_artifact(licensed)
        result["licensedMotocultorAnnualReview"] = licensed
    return result


def historical_dates(archive, today, current_names):
    """Past dated nominations, never future dates or proof of performance."""
    dates, spellings = defaultdict(set), defaultdict(set)
    for name in current_names:
        folded = scope.folded(name)
        if folded:
            spellings[folded].add(name)
    for label, row in archive_observations(archive, today):
        key, folded = scope.exact(label), scope.folded(label)
        if not key or not folded:
            continue
        spellings[folded].add(key)
        dates[key].add(dt.date.fromisoformat(row["endDate"]))
    return {key: value for key, value in dates.items()
            if len(spellings[scope.folded(key)]) == 1}


def historical_review_ranks(archive, today):
    """Reuse the read-only editorial backlog plan as a scheduling hint only."""
    from scripts.music_historical_admission_audit import audit
    result = audit(archive, today)
    by_festival = {row["festival"]: rank for rank, row in enumerate(result["reviewPriority"])}
    # An observation shared by several festivals belongs to the earliest
    # planned review that covers it, not to several separate queue slots.
    return {row["reference"]: min(by_festival[obs["festival"]]
            for obs in row["observations"] if obs["festival"] in by_festival)
            for row in result["pending"]}


def plan(intake, memory, single_state, international_state, festivals=None, archive=None, booking_names=None, wacken_names=None, summer_breeze_names=None, *,
         today, limit=MAX_LIMIT, route=None):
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
    festival = festival_dates(festivals, today)
    historical = historical_dates(archive, today, set(dates) | set(festival))
    # A roster only nominates an exact, collision-free name for review.
    archive_labels = booking.archive_roster.labels(archive)
    roster = booking.nomination_keys(booking.combined_labels(booking_names, wacken_names, summer_breeze_names, archive_labels))
    archive_roster = booking.nomination_keys(archive_labels) & roster
    agency = booking.nomination_keys(booking_names) & roster
    wacken = booking.nomination_keys(wacken_names) & roster
    summer = booking.nomination_keys(summer_breeze_names) & roster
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
        if (key not in dates and key not in festival and key not in historical and key not in roster) or not folded or folded in known_names:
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
                           "distinctBlockedDates": len(dates.get(key, ())),
                           "earliestBlockedDate": min(dates[key]).isoformat() if key in dates else None,
                           "festivalNomination": key in festival,
                           "earliestFestivalDate": min(festival[key]).isoformat() if key in festival else None,
                           "historicalNomination": key in historical,
                           "latestHistoricalDate": max(historical[key]).isoformat() if key in historical else None})
        if key in agency:
            candidates[-1]["bookingNomination"] = True
        if key in wacken:
            candidates[-1]["wackenNomination"] = True
        if key in summer:
            candidates[-1]["summerBreezeNomination"] = True
        if key in archive_roster:
            candidates[-1]["archiveRosterNomination"] = True
    eligible = [row for row in candidates
                if name_counts[scope.folded(row["artistNameHint"])] == 1
                and q_counts[row["wikidataIdHint"]] == 1
                and (row["musicbrainzIdHint"] is None or m_counts[row["musicbrainzIdHint"]] == 1)]
    eligible = [row for row in eligible
                if (route is None or row["route"] == route)
                and (row["route"] != "wikidata_only" or not attempts.held(
                    retry_rows, row["wikidataIdHint"], today=today))]
    # Do not displace urgent event candidates or change any eligibility
    # gate. Only history-only candidates use the offline backlog priorities.
    # Known editorial names remain eligible for identity review, not a new
    # editorial admission. The existing enrichment lanes are unchanged.
    from automation.concerts.festival_music_encyclopedia import stable_name_key
    ranks = (historical_review_ranks(archive, today)
             if archive is not None and any(r["historicalNomination"] and
                not (r["distinctBlockedDates"] or r["festivalNomination"])
                for r in eligible) else {})
    fallback_rank = max(ranks.values(), default=-1) + 1

    def history_rank(row):
        if row["distinctBlockedDates"] or row["festivalNomination"]:
            return 0
        if not row["historicalNomination"]:
            return fallback_rank
        return ranks.get(stable_name_key(row["artistNameHint"]), fallback_rank)

    eligible.sort(key=lambda r: (-r["distinctBlockedDates"],
                                 r["earliestFestivalDate"] is None if not r["distinctBlockedDates"] else False,
                                 r["earliestBlockedDate"] or r["earliestFestivalDate"] or "",
                                 history_rank(r),
                                 -dt.date.fromisoformat(r["latestHistoricalDate"]).toordinal()
                                 if r["latestHistoricalDate"] else 0,
                                 (r.get("bookingNomination", False) or r.get("wackenNomination", False) or r.get("summerBreezeNomination", False) or r.get("archiveRosterNomination", False)) and not (r["distinctBlockedDates"] or
                                     r["festivalNomination"] or r["historicalNomination"]),
                                 scope.exact(r["artistNameHint"]), r["wikidataIdHint"]))
    return {"eligibleCandidates": len(eligible), "candidates": eligible[:limit],
            "networkQualificationAllowed": False, "admissionAllowed": False,
            "eventPublicationAllowed": False}
