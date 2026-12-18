"""Grosses Ondes mail referral simulation, with actual read-only music index.

No authority is fabricated: the mail is not a first-party fetched web page,
a concert approval, a festival patch or an authenticated production proof.
Only aggregate diagnostics leave this rehearsal. No writes or network.
"""
import datetime as dt
import re

from scripts import concert_artist_scope_contract as scope
from scripts import music_common_name_index as common
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_bridge_common as gate

APP="grossesondes"
MAX_CATALOGUE_ROWS=100000
STATUSES={"accepted_identity_candidate","ambiguous","known_not_accepted",
          "needs_identity_review","unknown","invalid"}


Held=gate.Held
require=gate.require


def rows(doc,key):
    require(isinstance(doc,dict) and isinstance(doc.get(key),list)
            and len(doc[key])<=MAX_CATALOGUE_ROWS,"catalogue_held")
    require(all(isinstance(row,dict) for row in doc[key]),"catalogue_held")
    return doc[key]


def indexed(values):
    result={}
    for row in values:
        key=row.get("id")
        require(isinstance(key,str) and bool(key) and key not in result,"catalogue_held")
        result[key]=row
    return result


def same_exact(a,b):
    return bool(scope.exact(a) and scope.exact(a)==scope.exact(b))


def venue_candidates(row,venues):
    # A name/city match is a discovery hint, not proof of coordinates.
    matches=[v for v in venues.values()
             if same_exact(row["venue"],v.get("name")) and same_exact(row["city"],v.get("city"))]
    if len(matches)!=1:
        return None,"ambiguousVenue" if matches else "unknownVenue"
    venue=matches[0]
    for field in ("address","postalCode"):
        if field in row and not same_exact(row[field],venue.get(field)):
            return None,"venueConflict"
    return venue["id"],"knownVenueHint"


def artist_research(names,index,metrics,kind):
    """Reuse the shared index for festivals as well as concerts; no admission."""
    identities=[]
    for artist in names:
        hint=index.lookup(artist)
        require(hint["status"] in STATUSES and hint["eventPublicationAllowed"] is False
                and hint["requiresIndependentEventIdentity"] is True,"music_index_held")
        metrics["artistLookups"]+=1
        metrics[kind+"ArtistLookups"]+=1
        metrics["artistStatuses"][hint["status"]]+=1
        key=hint["identityKey"]
        if hint["status"]=="accepted_identity_candidate" and isinstance(key,str) and key.startswith("catalogue:"):
            identities.append(key.removeprefix("catalogue:"))
    return identities


def concert_report(row,index,venues,events,metrics):
    metrics["concertCandidates"]+=1
    identities=artist_research(row["artists"],index,metrics,"concert")
    venue,status=venue_candidates(row,venues)
    metrics[status]+=1
    if venue is None:
        return
    same_slot=[e for e in events.values() if e.get("date")==row["date"] and e.get("venueId")==venue]
    if not same_slot:
        metrics["concertNoSlotMatch"]+=1
        return
    # Slot matches or overlapping bills must be independently reviewed.
    # Exact complete local identity hints are stronger, but still not
    # a duplicate decision. Never copy artist IDs or event fields out.
    exact=[e for e in same_slot if len(identities)==len(row["artists"])
           and len(set(identities))==len(identities)
           and isinstance(e.get("artistIds"),list)
           and set(e["artistIds"])==set(identities)]
    if len(exact)==1 and len(same_slot)==1:
        metrics["concertExactBillSlotHints"]+=1
    else:
        metrics["concertSlotReview"]+=1


def festival_name(value,year):
    """Match only exact names, optionally removing the explicit same year."""
    label=scope.exact(value)
    if not label:
        return ""
    return re.sub(r" "+str(year)+r"$","",label)


def festival_daily_report(row,old,metrics):
    if "lineupByDate" not in row:
        return
    existing=old.get("lineupByDate",{})
    require(isinstance(existing,dict) and
            all(isinstance(d,str) and isinstance(v,list)
                and all(isinstance(n,str) and scope.exact(n) for n in v)
                for d,v in existing.items()),"catalogue_held")
    mode=row["dailyLineupScope"]
    require(mode in {"partial","complete","additions"},"catalogue_held")
    for day,names in row["lineupByDate"].items():
        proposed={scope.exact(n) for n in names}
        if day not in existing or not existing[day]:
            metrics["festivalDailyNewDateReview"]+=1
            continue
        known={scope.exact(n) for n in existing[day]}
        if mode=="complete" and known-proposed:
            metrics["festivalDailyConflict"]+=1
        elif proposed-known:
            metrics["festivalDailyAdditionsReview"]+=1
        elif proposed==known:
            metrics["festivalDailySameHint"]+=1
        else:
            metrics["festivalDailyPartialHint"]+=1


def edition_year(row):
    """Use a real date, or an explicit consistent year in title/slug.

    A future undated family without an explicit year is not a new edition.
    """
    raw=row.get("startDate")
    if raw not in (None,""):
        try:
            return dt.date.fromisoformat(raw).year
        except (ValueError,TypeError):
            return None
    years=set()
    for value,pattern in ((row.get("name"),r" (20[0-9]{2})$"),
                          (row.get("slug"),r"-(20[0-9]{2})$")):
        if isinstance(value,str):
            hit=re.search(pattern,value)
            if hit:
                years.add(int(hit.group(1)))
    return next(iter(years)) if len(years)==1 else None


def festival_report(row,festivals,index,metrics):
    metrics["festivalCandidates"]+=1
    # General and per-day rosters are research, even for an unpublished
    # edition. Do not count the same exact name twice across daily lists.
    names={}
    for name in row.get("artists",[]):
        names.setdefault(scope.exact(name),name)
    for daily in row.get("lineupByDate",{}).values():
        for name in daily:
            names.setdefault(scope.exact(name),name)
    artist_research(names.values(),index,metrics,"festival")

    year=dt.date.fromisoformat(row["date"]).year
    expected=festival_name(row["title"],year)
    matches=[]
    historical=False
    undated=False
    for old in festivals:
        old_year=edition_year(old)
        old_name=festival_name(old.get("name"),old_year if old_year is not None else year)
        if not expected or expected!=old_name:
            continue
        city=same_exact(row["city"],old.get("city"))
        missing_city=old.get("city") in (None,"")
        if old_year==year:
            # Missing city is not evidence that the identified edition is
            # absent. Preserve the unique exact-name/year/date hint; a known
            # different city or date must instead go to conflict review.
            matches.append((old,city,missing_city))
        elif old_year is None and (city or missing_city):
            undated=True
        elif city:
            historical=True
    if len(matches)>1:
        metrics["festivalEditionAmbiguous"]+=1
        return
    if not matches:
        if undated:
            metrics["festivalUndatedFamilyReview"]+=1
        else:
            metrics["festivalPriorEditionHint" if historical else "festivalNoEditionMatch"]+=1
        return
    old,city,missing_city=matches[0]
    if not city and not missing_city:
        metrics["festivalLocationConflict"]+=1
        return
    start=old.get("startDate")
    if missing_city:
        if start != row["date"]:
            # An absent location and a different/unknown date cannot bind
            # even a unique title; retain the unresolved edition, no new one.
            metrics["festivalIncompleteEditionReview"]+=1
            if start not in (None,""):
                metrics["festivalDateConflict"]+=1
            return
        metrics["festivalIncompleteLocationHint"]+=1
    metrics["festivalExistingEditionHint"]+=1
    if start in (None,""):
        metrics["festivalMissingDateHint"]+=1
    elif (row["date"]!=start or
            ("endDate" in row and old.get("endDate") not in (None,"")
             and row["endDate"]!=old["endDate"])):
        metrics["festivalDateConflict"]+=1
    if "endDate" in row and old.get("endDate") in (None,""):
        metrics["festivalMissingEndDateHint"]+=1
    proposed={scope.exact(name) for name in row.get("artists",[])}
    current=old.get("lineup")
    if current is None:
        current=[]
    require(isinstance(current,list) and all(isinstance(n,str) for n in current),
            "catalogue_held")
    existing={scope.exact(name) for name in current}
    # A smaller, changed, or larger bill is not a replacement. No daily
    # schedule can be inferred from a general line-up.
    if proposed and proposed<existing:
        metrics["festivalPartialLineupHeld"]+=1
    elif proposed-existing:
        metrics["festivalLineupChangeReview"]+=1
    elif proposed and proposed==existing:
        metrics["festivalSameLineupHint"]+=1
    festival_daily_report(row,old,metrics)


def empty_report():
    base={k:0 for k in ("concertCandidates","festivalCandidates","artistLookups",
          "concertArtistLookups","festivalArtistLookups",
          "knownVenueHint","unknownVenue","ambiguousVenue","venueConflict",
          "concertNoSlotMatch","concertExactBillSlotHints","concertSlotReview",
          "festivalEditionAmbiguous","festivalPriorEditionHint","festivalNoEditionMatch",
          "festivalExistingEditionHint","festivalDateConflict","festivalPartialLineupHeld",
          "festivalIncompleteLocationHint","festivalLocationConflict","festivalMissingDateHint",
          "festivalMissingEndDateHint","festivalIncompleteEditionReview","festivalUndatedFamilyReview",
          "festivalLineupChangeReview","festivalSameLineupHint","pastCandidates",
          "festivalDailyNewDateReview","festivalDailyConflict","festivalDailyAdditionsReview",
          "festivalDailySameHint","festivalDailyPartialHint")}
    base.update(status="held",reason=None,artistStatuses={s:0 for s in sorted(STATUSES)},
                publicationAllowed=False,senderAuthenticated=False,publicUseVerified=False,
                simulationOnly=True,registryWrites=0,publisherCalls=0,
                independentEventVerificationRequired=True)
    return base


def simulate(raw,db,key,*,now,attestation,verify_attestation,current,history,
             single_state,international_state,festivals,genre_attested,today):
    """Reparse the bound raw message; never accept mail-built candidates.

    Only plain, explicit blocks, no attachments yet. Inputs to the real
    music index must be independently trusted snapshots in a future pilot.
    Here they are fixtures. No public catalogues/registries are mutated.
    """
    base=empty_report()
    try:
        require(type(today) is dt.date and callable(genre_attested),"invalid_context")
        candidates,oid=gate.parse_bound(raw,APP,key,db,now=now,attestation=attestation,
                                       verify_attestation=verify_attestation)
        # Reuse actual existing NameIndex, including archive and international
        # admissions, homonym protection and revocations.
        index=common.NameIndex(current,history,single_state,international_state,
                               genre_attested=genre_attested,today=today)
        venues=indexed(rows(current,"venues"))
        events=indexed(rows(current,"events"))
        published_festivals=rows(festivals,"festivals")
        metrics={**base,"artistStatuses":dict(base["artistStatuses"])}
        for row in candidates:
            if dt.date.fromisoformat(row.get("endDate",row["date"]))<today:
                metrics["pastCandidates"]+=1
                continue
            if row["kind"]=="concert":
                concert_report(row,index,venues,events,metrics)
            elif row["kind"]=="festival":
                festival_report(row,published_festivals,index,metrics)
            else:
                raise Held("wrong_application")
        # Recheck organizer after read-only research; still no promotion.
        gate.recheck(db,APP,key,attestation,oid)
        return {**metrics,"status":"simulated"}
    except Held as exc:
        return {**base,"reason":str(exc)}
    except Exception:
        return {**base,"reason":"bridge_held"}
