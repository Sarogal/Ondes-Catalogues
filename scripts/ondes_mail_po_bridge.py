"""P'tites Ondes mail referral rehearsal, using existing editorial rules.

Read-only aggregate simulation. No invented official source, age proof,
coordinates, access permission, approval or patch. No network or storage.
Existing PO modules require the normal repository scripts import path.
"""
import datetime as dt

from scripts import ondes_mail_bridge_common as gate
from scripts import ptitesondes_family_activity_classification as editorial
from scripts import ptitesondes_places as places
from proof import norm

APP="ptitesondes"
MAX_ROWS=100000
DECISIONS={"invalid_activity_text","primary_activity_outside_editorial_scope",
           "adult_only_or_contradictory_audience","no_explicit_family_audience_cue",
           "existing_musical_path_only","ambiguous_activity_category",
           "out_of_radio_editorial_scope","read_only_proposal_requires_full_proof"}
COUNTERS=("outingCandidates","permanentPlaceCandidates","pastOutings",
          "adultAgeHeld","editorialHeld","musicalPathHints","readingHints",
          "performanceHints","outingNoMatch","outingSameSessionHints",
          "outingIdentityReview","permanentPlaceExistingHints",
          "permanentPlaceAmbiguous","permanentPlaceNoMatch",
          "permanentPlaceAddressConflict","permanentPlaceAccessReview")


def catalogue(doc,field):
    gate.require(isinstance(doc,dict) and doc.get("version")==1
                 and isinstance(doc.get(field),list) and len(doc[field])<=MAX_ROWS,
                 "catalogue_held")
    ids=set()
    for row in doc[field]:
        gate.require(isinstance(row,dict) and isinstance(row.get("id"),str)
                     and row["id"] and row["id"] not in ids,"catalogue_held")
        ids.add(row["id"])
    return doc[field]


def match(a,b):
    # Existing PO normalizer, only for potential identity collisions.
    return isinstance(a,str) and isinstance(b,str) and bool(norm(a)) and norm(a)==norm(b)


def audience_claim(row):
    """Only explicit age in source, not a fictional audience certification."""
    value=row.get("ageYears")
    if value is None:
        return ""
    low,high=value["minimumYears"],value["maximumYears"]
    if high is not None:
        return f"de {low} à {high} ans"
    # The existing editorial classifier recognizes 'dès X ans'.
    return f"dès {low} ans"


def adult_age(row):
    age=row.get("ageYears")
    return age is not None and age["minimumYears"]>=18


def outing(row,current,metrics,today):
    if dt.date.fromisoformat(row.get("endDate",row["date"]))<today:
        metrics["pastOutings"]+=1
        return
    if adult_age(row):
        metrics["adultAgeHeld"]+=1
        return
    report=editorial.propose_family_activity(row["title"],audience_claim(row))
    decision=report.get("decision")
    gate.require(decision in DECISIONS and report.get("publication_ready") is False
                 and report.get("requires_independent_event_proof") is True
                 and report.get("public_writes")==0,"editorial_held")
    metrics["editorialDecisions"][decision]+=1
    if decision=="existing_musical_path_only":
        metrics["musicalPathHints"]+=1
    elif decision=="read_only_proposal_requires_full_proof":
        category=report.get("category_proposal")
        gate.require(category in {"lecture-jeunesse","spectacle-jeunesse"},"editorial_held")
        metrics["readingHints" if category=="lecture-jeunesse" else "performanceHints"]+=1
    else:
        metrics["editorialHeld"]+=1
        return
    metrics["outingCandidates"]+=1
    matches=[old for old in current if match(row["title"],old.get("title"))
             and match(row["city"],old.get("city")) and match(row["venue"],old.get("venue"))]
    if not matches:
        metrics["outingNoMatch"]+=1
        return
    exact=[old for old in matches if row["date"]==old.get("date_start")
           and row.get("endDate",row["date"])==old.get("date_end",old.get("date_start"))
           and row.get("time") is not None and row["time"]==old.get("time")]
    # Never expand a date range, assume unspecified time, or remove a
    # published occurrence; related sessions require independent review.
    if len(exact)==1:
        metrics["outingSameSessionHints"]+=1
    else:
        metrics["outingIdentityReview"]+=1


def permanent(row,current,metrics):
    if adult_age(row):
        metrics["adultAgeHeld"]+=1
        return
    gate.require(not any(k in row for k in ("date","endDate","time")),"place_dated")
    # Permanent place admission needs independently fetched official/OSM
    # or BAN evidence. A name claim cannot establish the category/access.
    metrics["permanentPlaceCandidates"]+=1
    metrics["permanentPlaceAccessReview"]+=1
    matches=[old for old in current if match(row["title"],old.get("name"))
             and match(row["city"],old.get("city"))]
    if len(matches)>1:
        metrics["permanentPlaceAmbiguous"]+=1
        return
    if not matches:
        metrics["permanentPlaceNoMatch"]+=1
        return
    old=matches[0]
    gate.require(old.get("category") in places.CATEGORIES
                 and old.get("kind")=="lieu-permanent"
                 and not (set(old)&places.FORBIDDEN),"catalogue_held")
    if ("postalCode" in row and row["postalCode"]!=old.get("postal_code")):
        metrics["permanentPlaceAddressConflict"]+=1
        return
    if "address" in row:
        # Existing place catalogue uses combined street/postcode/city.
        street=str(old.get("address") or "").split(",",1)[0].strip()
        if not match(row["address"],street):
            metrics["permanentPlaceAddressConflict"]+=1
            return
    metrics["permanentPlaceExistingHints"]+=1


def empty_report():
    base={k:0 for k in COUNTERS}
    base.update(status="held",reason=None,editorialDecisions={s:0 for s in sorted(DECISIONS)},
                publicationAllowed=False,senderAuthenticated=False,publicUseVerified=False,
                simulationOnly=True,registryWrites=0,publisherCalls=0,
                independentEventVerificationRequired=True)
    return base


def simulate(raw,db,key,*,now,attestation,verify_attestation,outings,permanent_places,today):
    base=empty_report()
    try:
        gate.require(type(today) is dt.date,"invalid_context")
        candidates,oid=gate.parse_bound(raw,APP,key,db,now=now,attestation=attestation,
                                       verify_attestation=verify_attestation)
        events=catalogue(outings,"events")
        permanent_rows=catalogue(permanent_places,"places")
        metrics={**base,"editorialDecisions":dict(base["editorialDecisions"])}
        for row in candidates:
            if row["kind"]=="outing":
                outing(row,events,metrics,today)
            elif row["kind"]=="permanent_place":
                permanent(row,permanent_rows,metrics)
            else:
                raise gate.Held("wrong_application")
        gate.recheck(db,APP,key,attestation,oid)
        return {**metrics,"status":"simulated"}
    except gate.Held as exc:
        return {**base,"reason":str(exc)}
    except Exception:
        return {**base,"reason":"bridge_held"}
