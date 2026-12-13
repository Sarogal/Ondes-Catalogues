"""Synthetic visual logo reference rehearsal, independent of OCR.

Inputs are bounded, explicitly supplied binary masks of reviewed regions,
NOT images from mail, decoded rasters, or a trained detector. Exact
canonical silhouettes only (translation and integral pixel scale).
A signed fixture manifest is not an authenticated artist asset or right
to reproduce a logo. No I/O, no automatic region detection, no fuzzy
matching and no authority to alter any music or festival catalogue.
"""
import datetime as dt
import hashlib
import hmac
import json
import math
import re

from scripts import concert_artist_scope_contract as scope
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_festival_confirmation as confirmation

SCHEMA="ondes.mail.logo-reference.fixture.v1"
PROFILE="binary-trim-integral-scale-v1"
MAX_SIDE=256
MAX_REFERENCES=128
MAX_REGIONS=30
HEX=re.compile(r"[0-9a-f]{64}")
REF=re.compile(r"fixture-[a-z0-9-]{1,80}")
FLAGS={"simulationOnly":True,"visualRecognitionCertified":False,
       "independentReferenceVerified":False,"automaticRegionDetection":False,
       "lineupCompletenessVerified":False,"lineupReplacementAllowed":False,
       "senderAuthenticated":False,"publicationAllowed":False,
       "mutationAllowed":False,"catalogueWrites":0,"productionWrites":0,
       "independentEventVerificationRequired":True}


def require(ok):
    if not ok:
        raise ValueError("logo_fixture_held")


def canonical(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,
                      sort_keys=True,separators=(",",":")).encode("utf-8")


def silhouette(mask):
    """Exact trim and integer-scale reduction. Never stretch or rotate."""
    require(type(mask) is tuple and 8<=len(mask)<=MAX_SIDE and
            all(type(row) is str for row in mask))
    width=len(mask[0])
    require(8<=width<=MAX_SIDE and
            all(len(row)==width and set(row)<={"0","1"} for row in mask))
    active=[(y,x) for y,row in enumerate(mask) for x,v in enumerate(row) if v=="1"]
    require(len(active)>=16)
    y0=min(y for y,_ in active)
    y1=max(y for y,_ in active)+1
    x0=min(x for _,x in active)
    x1=max(x for _,x in active)+1
    crop=tuple(row[x0:x1] for row in mask[y0:y1])
    h,w=len(crop),len(crop[0])
    require(h>=4 and w>=4 and max(h,w)<=12*min(h,w))
    # Every transition must occur at an integer multiple of the common
    # scale along both axes. Preserve the aspect ratio and every pixel.
    scale=math.gcd(h,w)
    for row in crop:
        for x in range(1,w):
            if row[x]!=row[x-1]:
                scale=math.gcd(scale,x)
    for y in range(1,h):
        if crop[y]!=crop[y-1]:
            scale=math.gcd(scale,y)
    reduced=tuple(row[::scale] for row in crop[::scale])
    require(min(len(reduced),len(reduced[0]))>=4)
    require(sum(row.count("1") for row in reduced)>=16 and
            sum(row.count("0") for row in reduced)>=16)
    # Reject trivial solid stripes and repeated rows/columns.
    require(len(set(reduced))>=4 and len(set(zip(*reduced)))>=4)
    return hashlib.sha256(canonical([PROFILE,list(reduced)])).hexdigest()


def seal(manifest,key):
    require(type(key) is bytes and len(key)==32)
    return hmac.new(key,b"ondes-fixture-logo-reference\0"+canonical(manifest),
                    hashlib.sha256).hexdigest()


def validate(manifest,tag,key,index,today):
    require(type(manifest) is dict and set(manifest)==
            {"schema","profile","app","references"} and
            manifest["schema"]==SCHEMA and manifest["profile"]==PROFILE and
            manifest["app"]=="grossesondes" and type(today) is dt.date)
    rows=manifest["references"]
    require(type(rows) is list and 0<len(rows)<=MAX_REFERENCES)
    ids=set()
    by_digest={}
    for row in rows:
        require(type(row) is dict and set(row)==
                {"referenceId","name","identityKey","digest","reviewedOn"})
        ref,name,identity,digest,date=(row[k] for k in
                ("referenceId","name","identityKey","digest","reviewedOn"))
        require(type(ref) is str and REF.fullmatch(ref) and ref not in ids and
                type(name) is str and scope.exact(name) and
                type(identity) is str and 0<len(identity)<=200 and
                type(digest) is str and HEX.fullmatch(digest) and
                type(date) is str and dt.date.fromisoformat(date)<=today)
        ids.add(ref)
        # Keep stale and revoked references as collision blockers.
        hint=index.lookup(name)
        accepted=(hint["status"]=="accepted_identity_candidate" and
                  hint["identityKey"]==identity and
                  hint["requiresIndependentEventIdentity"] is True and
                  hint["eventPublicationAllowed"] is False)
        by_digest.setdefault(digest,[]).append((identity,scope.exact(name),accepted))
    require(type(tag) is str and HEX.fullmatch(tag) and
            hmac.compare_digest(seal(manifest,key),tag))
    return by_digest


def review(app,regions,manifest,tag,key,*,claim,festivals,snapshots,today):
    """Aggregate only; fixture masks need an explicit matching edition."""
    base={"schema":"ondes.mail.logo-review.fixture.v1","status":"held",
          "regionsReviewed":0,"exactSilhouetteHints":0,"ambiguousRegions":0,
          "unknownRegions":0,"revokedOrUnacceptedRegions":0,
          "outsideLineupRegions":0,"distinctExistingIdentityHints":0,
          "duplicateIdentityRegions":0,**FLAGS}
    try:
        require(app=="grossesondes" and type(snapshots) is dict and
                snapshots.get("festivals")==festivals and type(today) is dt.date)
        outcome,entry=confirmation.match_entry(claim,festivals)
        require(outcome in {"matching_date_and_edition_hint","matching_date_hint"}
                and entry is not None)
        index=consumer.context(app,snapshots,today)[0]
        references=validate(manifest,tag,key,index,today)
        lineup=entry.get("lineup",[])
        require(type(lineup) is list and len(lineup)<=MAX_REGIONS and
                all(type(n) is str and scope.exact(n) for n in lineup))
        known={scope.exact(n) for n in lineup}
        require(len(known)==len(lineup) and type(regions) is tuple and
                0<len(regions)<=MAX_REGIONS)
        result=dict(base)
        matched=set()
        seen=[]
        for region in regions:
            require(type(region) is dict and set(region)=={"box","mask"})
            box=region["box"]
            require(type(box) is tuple and len(box)==4 and
                    all(type(v) is int for v in box))
            x,y,w,h=box
            require(0<=x<6000 and 0<=y<6000 and 8<=w<=MAX_SIDE and
                    8<=h<=MAX_SIDE and x+w<=6000 and y+h<=6000)
            require(type(region["mask"]) is tuple and len(region["mask"])==h and
                    all(type(row) is str and len(row)==w for row in region["mask"]))
            require(all(x+w<=a or a+c<=x or y+h<=b or b+d<=y
                        for a,b,c,d in seen))
            seen.append(box)
            digest=silhouette(region["mask"])
            result["regionsReviewed"]+=1
            rows=references.get(digest,[])
            if not rows:
                result["unknownRegions"]+=1
                continue
            identities={row[0] for row in rows}
            names={row[1] for row in rows}
            if len(identities)!=1 or len(names)!=1:
                result["ambiguousRegions"]+=1
                continue
            if not all(row[2] for row in rows):
                result["revokedOrUnacceptedRegions"]+=1
                continue
            if not names<=known:
                result["outsideLineupRegions"]+=1
                continue
            identity=next(iter(identities))
            result["exactSilhouetteHints"]+=1
            if identity in matched:
                result["duplicateIdentityRegions"]+=1
            matched.add(identity)
        return {**result,"status":"simulated",
                "distinctExistingIdentityHints":len(matched)}
    except Exception:
        return base
