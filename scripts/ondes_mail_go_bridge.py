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


def concert_report(row,index,venues,events,metrics):
    metrics["concertCandidates"]+=1
    identities=[]
    for artist in row["artists"]:
        hint=index.lookup(artist)
        require(hint["status"] in STATUSES and hint["eventPublicationAllowed"] is False
                and hint["requiresIndependentEventIdentity"] is True,"music_index_held")
        metrics["artistLookups"]+=1
        metrics["artistStatuses"][hint["status"]]+=1
        key=hint["identityKey"]
        if hint["status"]=="accepted_identity_candidate" and isinstance(key,str) and key.startswith("catalogue:"):
            identities.append(key.removeprefix("catalogue:"))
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


def festival_report(row,festivals,metrics):
    metrics["festivalCandidates"]+=1
    year=dt.date.fromisoformat(row["date"]).year
    matches=[]
    historical=False
    for old in festivals:
        try:
            old_year=dt.date.fromisoformat(old["startDate"]).year
        except (KeyError,ValueError,TypeError):
            continue
        if not (same_exact(row["city"],old.get("city")) and
                festival_name(row["title"],year) and
                festival_name(row["title"],year)==festival_name(old.get("name"),old_year)):
            continue
        if old_year==year:
            matches.append(old)
        else:
            historical=True
    if len(matches)>1:
        metrics["festivalEditionAmbiguous"]+=1
        return
    if not matches:
        metrics["festivalPriorEditionHint" if historical else "festivalNoEditionMatch"]+=1
        return
    old=matches[0]
    metrics["festivalExistingEditionHint"]+=1
    if (row["date"]!=old.get("startDate") or
            ("endDate" in row and row["endDate"]!=old.get("endDate"))):
        metrics["festivalDateConflict"]+=1
    proposed={scope.exact(name) for name in row.get("artists",[])}
    current=old.get("lineup",[])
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
          "knownVenueHint","unknownVenue","ambiguousVenue","venueConflict",
          "concertNoSlotMatch","concertExactBillSlotHints","concertSlotReview",
          "festivalEditionAmbiguous","festivalPriorEditionHint","festivalNoEditionMatch",
          "festivalExistingEditionHint","festivalDateConflict","festivalPartialLineupHeld",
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
                festival_report(row,published_festivals,metrics)
            else:
                raise Held("wrong_application")
        # Recheck organizer after read-only research; still no promotion.
        gate.recheck(db,APP,key,attestation,oid)
        return {**metrics,"status":"simulated"}
    except Held as exc:
        return {**base,"reason":str(exc)}
    except Exception:
        return {**base,"reason":"bridge_held"}
