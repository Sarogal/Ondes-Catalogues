"""Private qualified batch -> independent Publisher review scheduling.

A qualified proof is only a priority hint. No proof contents, genres or
names are copied to the Publisher; the existing reciprocal reviewer must
fetch raw source data again and authorize the artist independently.
"""
import datetime as dt

from scripts import concert_artist_scope_contract as scope
from scripts import musicbrainz_batch_pilot_storage as store
from scripts import musicbrainz_current_match_hints as matches
from scripts import musicbrainz_match_storage as match
from scripts import music_pilot_memory_bootstrap as memories
from scripts import music_publisher_registry_git as git_store
from scripts import music_international_admission_scheduler as scheduler
from scripts import music_blocker_priorities as priority
from scripts import music_targeted_admission_plan as targeted
from scripts import music_booking_roster_nominations as booking
from scripts import music_wacken_roster_nominations as wacken
from scripts import music_summer_breeze_roster_nominations as summer_breeze


def current_hints(history, discovery, single, *, today, intake=None):
    memories.single.validate(single)
    bound = set(single["artists"]) | set(single["revoked"])
    priorities = priority.by_qid(discovery,intake,today=today)
    return [dict(row,blockedDates=priorities.get(row["wikidataId"],(0,0))[0])
            for row in matches.hints(history, discovery, today=today)
            if memories.single.identity("wikidata", row["wikidataId"]) not in bound
            and memories.single.identity("musicbrainz", row["musicbrainzId"]) not in bound]


def nominated_hints(discovery, intake, names, single, state, festivals, archive, *, today, booking_names=None, wacken_names=None, summer_breeze_names=None):
    """Bounded name-research nominations; never qualify or bootstrap a pair."""
    if names is None or not state["admissions"]["artists"]:
        return []
    if intake is None:
        intake = {"schema": "grossesondes.concert.intake.v1", "items": {}}
    report = targeted.plan(intake, names, single, state["admissions"],
                           festivals, archive, booking_names, wacken_names, summer_breeze_names, today=today, route="reciprocal")
    candidates = discovery["research"]["wikidataCandidates"]
    result = []
    for row in report["candidates"]:
        q, m = row["wikidataIdHint"], row["musicbrainzIdHint"]
        label = scope.folded(row["artistNameHint"])
        # Conflicts in discovery, even rows excluded from current matches,
        # must not be bypassed by the independent name-research lane.
        if any(other != q and (m in value["musicbrainzIdHints"]
                   or label in {scope.folded(n) for n in value.get("labels", [])})
               for other, value in candidates.items()):
            continue
        if q in candidates:
            value = candidates[q]
            if (value["musicbrainzIdHints"] != [m] or any(value[flag] for flag in (
                    "identifierConflict", "externalNameAmbiguous",
                    "localNameAmbiguous", "identityReviewRequired"))):
                continue
        result.append({"wikidataId": q, "musicbrainzId": m,
                       "blockedDates": row["distinctBlockedDates"],
                       "festivalNomination": row["festivalNomination"],
                       "historicalNomination": row["historicalNomination"]})
        if row.get("bookingNomination"):
            result[-1]["bookingNomination"] = True
        if row.get("wackenNomination"):
            result[-1]["wackenNomination"] = True
        if row.get("summerBreezeNomination"):
            result[-1]["summerBreezeNomination"] = True
        if row.get("archiveRosterNomination"):
            result[-1]["archiveRosterNomination"] = True
    return result


def combined_hints(history, discovery, single, state, *, today, intake=None,
                   names=None, festivals=None, archive=None, booking_names=None, wacken_names=None, summer_breeze_names=None):
    existing = current_hints(history, discovery, single, today=today, intake=intake)
    nominations = nominated_hints(discovery, intake, names, single, state,
                                  festivals, archive, today=today, booking_names=booking_names, wacken_names=wacken_names, summer_breeze_names=summer_breeze_names)
    # Merge only exact ID pairs; conflicting pairs remain visible to choose.
    rows = {(r["wikidataId"], r["musicbrainzId"]): r for r in existing}
    for r in nominations:
        key = (r["wikidataId"], r["musicbrainzId"])
        old = rows.get(key, {})
        rows[key] = r if not old else dict(
            r, blockedDates=max(old["blockedDates"], r["blockedDates"]))
    return list(rows.values())


def qualified_keys(envelope, *, today):
    store.validate(envelope)
    scope.require(type(today) is dt.date)
    keys = set()
    for day, report in envelope["reports"].items():
        observed = dt.date.fromisoformat(day)
        archive = dt.date.fromisoformat(report["archiveDate"])
        scope.require(archive <= observed <= today)
        # Historical qualified proofs are hints only. Keeping them avoids
        # stranding a completed batch after its archive expires; current
        # matches must still be fresh, and the reviewer fetches raw data again.
        keys.update(scheduler.pair_key(p["wikidataId"],p["musicbrainzId"])
                    for p in report["privateProofs"])
    return keys


def choose(hints, envelope, state, *, now):
    """Concert blockers first; logo-bearing qualified pairs before other archive work."""
    scheduler.validate(state)
    scope.require(isinstance(hints,list) and len(hints)<=scheduler.MAX_HINTS)
    keys = qualified_keys(envelope,today=scheduler.day_for(now))
    q_links,m_links = {},{}
    for row in hints:
        q,m = row["wikidataId"],row["musicbrainzId"]
        scheduler.pair_key(q,m)
        q_links.setdefault(q,set()).add(m)
        m_links.setdefault(m,set()).add(q)
    # Check conflicts against ALL hints before restricting the candidate pool.
    # After bootstrap, do not let an archive-qualified artist with no
    # future concert dates displace an independently reviewable blocker.
    # A positive count is scheduling information, never identity evidence.
    unique = [row for row in hints
              if len(q_links[row["wikidataId"]])==1
              and len(m_links[row["musicbrainzId"]])==1]
    for row in unique:
        count = row.get("blockedDates", 0)
        scope.require(type(count) is int and 0 <= count <= 100_000
                      and all(type(row.get(k, False)) is bool for k in (
                          "festivalNomination", "historicalNomination", "bookingNomination", "wackenNomination", "summerBreezeNomination", "archiveRosterNomination")))
    if state["admissions"]["artists"]:
        targeted = [row for row in unique if row.get("blockedDates",0)>0]
        _, ticket = scheduler.reserve(state,targeted,now=now)
        if ticket is not None:
            # Preserve the exact qualified flag for the selected pair.
            return targeted,ticket["key"] in keys
        for field in ("festivalNomination", "historicalNomination"):
            nominated = [row for row in unique if row.get(field, False)]
            _, ticket = scheduler.reserve(state, nominated, now=now)
            if ticket is not None:
                return nominated, ticket["key"] in keys
    proven = [row for row in unique
              if scheduler.pair_key(row["wikidataId"],row["musicbrainzId"]) in keys]
    # The logo hint affects order ONLY within already-qualified, current,
    # unambiguous pairs, after the concert blocker path. A filename never
    # supplies musical evidence and cannot create an admission.
    with_logo = {scheduler.pair_key(h["wikidataId"], h["musicbrainzId"])
                 for report in envelope["reports"].values()
                 for h in report.get("logoFileHints", [])}
    visual = [row for row in proven
              if scheduler.pair_key(row["wikidataId"], row["musicbrainzId"]) in with_logo]
    _, ticket = scheduler.reserve(state, visual, now=now)
    if ticket is not None:
        return visual, True
    # The normal scheduler still enforces all revocations, conflicts,
    # retry dates, holds and budgets. Never replace those conditions.
    _,ticket = scheduler.reserve(state,proven,now=now)
    if ticket is not None:
        return proven,True
    if state["admissions"]["artists"]:
        roster = [row for row in unique if row.get("bookingNomination", False) or row.get("wackenNomination", False) or row.get("summerBreezeNomination", False) or row.get("archiveRosterNomination", False)]
        _, ticket = scheduler.reserve(state, roster, now=now)
        if ticket is not None:
            return roster, False
        return hints,False
    return [],False


def committed(repo, base, state, *, now, public=None, public_base=None):
    """Only trusted, committed inputs; used again after acquiring the lease."""
    envelope,_ = store.load(repo,base)
    if not envelope["reports"] and not state["admissions"]["artists"]:
        return [],False
    def read(path):
        raw = match.committed_bytes(repo,base,path)
        scope.require(raw is not None)
        return git_store.decode(raw)
    single,_ = memories.single_load(repo,base)
    raw = match.committed_bytes(repo,base,match.INTAKE_REGISTRY)
    scope.require((public is None) == (public_base is None))
    archive = targeted.committed_archive(public, public_base) if public is not None else None
    day = scheduler.day_for(now)
    labels = booking.committed_names(public, public_base, repo, base, today=day,
                                     archive=archive) if public is not None else []
    festival_labels = wacken.committed_names(public, public_base, repo, base, today=day,
                                             archive=archive) if public is not None else []
    summer_labels = summer_breeze.committed_names(public, public_base, repo, base, today=day,
                                                 archive=archive) if public is not None else []
    if public is not None:
        archive = booking.archive_roster.attach(public, public_base, repo, base, archive, today=day)
    hints = combined_hints(read(match.TARGET), read(match.SOURCE), single, state,
                           today=scheduler.day_for(now),
                           intake=git_store.decode(raw) if raw is not None else None,
                           names=read(match.NAME_RESEARCH) if public is not None else None,
                           festivals=targeted.committed_festivals(public, public_base)
                           if public is not None else None,
                           archive=archive, booking_names=labels, wacken_names=festival_labels, summer_breeze_names=summer_labels)
    return choose(hints,envelope,state,now=now)
