"""Exact artist spelling hints from a date/city-bound poster.

A bare segment may only corroborate a name in the matched edition's
existing lineup. An explicitly labelled artist segment may suggest
an addition for independent review. No substring, fuzzy, logo or
proximity matching. Never create artist identities or replace a lineup.
"""
import datetime as dt
import re

from scripts import concert_artist_scope_contract as scope
from scripts import ondes_mail_go_bridge as go
from scripts import ondes_mail_referral_consumer as consumer
from scripts import ondes_mail_festival_confirmation as confirmation
from scripts import ondes_mail_ocr_geometry as geometry
from scripts import ondes_mail_event_blocks as blocks

MAX_NAMES=30
LABEL=re.compile(r"artistes? *: *(.+)",re.I)


def review(value,entry,festivals,snapshots,today):
    base={"status":"held","existingLineupSize":0,"exactExistingNamesRead":0,
          "existingNamesUnread":0,"explicitOtherNamesRead":0,
          "acceptedExistingHints":0,"acceptedAdditionHints":0,
          "artistStatuses":{k:0 for k in sorted(go.STATUSES)},
          "identityCollisions":0,"lineupReplacementAllowed":False,
          "lineupCompletenessVerified":False,"eventPublicationAllowed":False,
          "requiresIndependentEventIdentity":True}
    try:
        confirmation.require(type(today) is dt.date and type(snapshots) is dict
                             and snapshots.get("festivals")==festivals)
        # Reuse the actual common musical index and its revocation checks.
        index=consumer.context(go.APP,snapshots,today)[0]
        lineup=entry.get("lineup",[])
        confirmation.require(type(lineup) is list and len(lineup)<=MAX_NAMES
                             and all(type(n) is str and scope.exact(n) for n in lineup))
        known={scope.exact(n) for n in lineup}
        confirmation.require(len(known)==len(lineup))
        words=geometry.validated(value)
        segments=geometry.lines(words)
        strings=[" ".join(w["text"] for w in seg) for seg in segments]
        confirmation.guarded(" ".join(w["text"] for w in words)+"\n"+" ".join(strings))
        observed={}
        for seg,line in zip(segments,strings):
            if any(w["confidence"]<geometry.PAIR_CONFIDENCE for w in seg):
                continue
            # A bare whole segment is not proof of a new performer.
            key=scope.exact(line)
            if key in known:
                observed[key]=line
                continue
            match=LABEL.fullmatch(line)
            if not match:
                continue
            names=[blocks.field_text(n.strip()) for n in match[1].split(";")]
            confirmation.require(0<len(names)<=MAX_NAMES and
                                 all(scope.exact(n) for n in names))
            for n in names:
                observed[scope.exact(n)]=n
            confirmation.require(len(observed)<=MAX_NAMES)
        confirmation.require(len(observed)<=MAX_NAMES)
        statuses=dict(base["artistStatuses"])
        identities={}
        for key,name in observed.items():
            hint=index.lookup(name)
            confirmation.require(hint["status"] in statuses and
                                 hint["eventPublicationAllowed"] is False and
                                 hint["requiresIndependentEventIdentity"] is True)
            statuses[hint["status"]]+=1
            if hint["status"]=="accepted_identity_candidate":
                ident=hint["identityKey"]
                confirmation.require(type(ident) is str and bool(ident))
                identities.setdefault(ident,[]).append(key)
        # Two OCR names resolving to one identity are not two performers.
        collisions=sum(len(keys)>1 for keys in identities.values())
        accepted={keys[0] for keys in identities.values() if len(keys)==1}
        exact=set(observed)&known
        return {**base,"status":"simulated","existingLineupSize":len(known),
                "exactExistingNamesRead":len(exact),"existingNamesUnread":len(known-exact),
                "explicitOtherNamesRead":len(set(observed)-known),
                "acceptedExistingHints":len(accepted&known),
                "acceptedAdditionHints":len(accepted-known),"artistStatuses":statuses,
                "identityCollisions":collisions}
    except Exception:
        return base
