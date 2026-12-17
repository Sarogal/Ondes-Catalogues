"""Reviewed edition-specific discovery priorities, not artist admissions.

A festival's style does not establish an individual genre or identity. Even
specialized editions need independent confirmation of the official roster,
performer identity and exceptions before a future admission route can use
this policy. Never use review URLs as arbitrary network targets.
"""
import datetime as dt
from urllib.parse import urlsplit

from scripts import concert_artist_scope_contract as scope

SCHEMA = "grossesondes.music.festival-trust-policy.v1"
POLICIES = ("specialized_scope_candidate", "individual_genre_required")


def day(value):
    scope.require(isinstance(value, str))
    result = dt.date.fromisoformat(value)
    scope.require(result.isoformat() == value)
    return result


def https(value):
    scope.require(isinstance(value, str) and 0 < len(value) <= 2048)
    p = urlsplit(value)
    scope.require(p.scheme == "https" and bool(p.hostname)
                  and not p.username and not p.password and not p.fragment
                  and p.port in (None, 443))
    return p


def validate(policy):
    scope.require(isinstance(policy, dict)
                  and set(policy) == {"schema", "admissionAllowed",
                                      "eventPublicationAllowed", "editions"}
                  and policy["schema"] == SCHEMA
                  and policy["admissionAllowed"] is False
                  and policy["eventPublicationAllowed"] is False
                  and isinstance(policy["editions"], list)
                  and len(policy["editions"]) <= 5000)
    by_edition = {}
    for entry in policy["editions"]:
        scope.require(isinstance(entry, dict) and set(entry) == {
            "slug", "startDate", "endDate", "officialSite", "reviewUrl",
            "scopePolicy", "reviewedOn"})
        scope.require(isinstance(entry["slug"], str)
                      and 0 < len(entry["slug"]) <= 250
                      and entry["scopePolicy"] in POLICIES)
        start, end, reviewed = (day(entry[k]) for k in
                                 ("startDate", "endDate", "reviewedOn"))
        scope.require(start <= end and reviewed <= end)
        site, proof = https(entry["officialSite"]), https(entry["reviewUrl"])
        scope.require(site.hostname == proof.hostname)
        key = (entry["slug"], entry["startDate"], entry["endDate"])
        scope.require(key not in by_edition)
        by_edition[key] = entry
    return by_edition


def classify(festival, entries, *, today):
    scope.require(type(today) is dt.date and isinstance(festival, dict))
    key = tuple(festival.get(k) for k in ("slug", "startDate", "endDate"))
    scope.require(all(k is None or isinstance(k, str) for k in key))
    entry = entries.get(key)
    if (entry is None or festival.get("officialSite") != entry["officialSite"]
            or festival.get("status") not in ("Confirmé", "Annoncé")
            or day(entry["reviewedOn"]) > today or day(entry["endDate"]) < today):
        return "unreviewed"
    return entry["scopePolicy"]


def summarize(catalogue, policy, *, today):
    """Public aggregate, no private identities, no network or publication."""
    entries = validate(policy)
    scope.require(isinstance(catalogue, dict) and catalogue.get("schema") == 1
                  and isinstance(catalogue.get("festivals"), list))
    counts = {k: {"editions": 0, "lineupSlots": 0} for k in
              (*POLICIES, "unreviewed")}
    names = {k: set() for k in counts}
    seen = set()
    for row in catalogue["festivals"]:
        scope.require(isinstance(row, dict) and isinstance(row.get("slug"), str)
                      and row["slug"] not in seen)
        seen.add(row["slug"])
        if row.get("status") not in ("Confirmé", "Annoncé"):
            continue
        try:
            if day(row.get("endDate")) < today:
                continue
        except ValueError:
            continue
        bucket = classify(row, entries, today=today)
        lineup = row.get("lineup") or []
        scope.require(isinstance(lineup, list))
        labels = {scope.exact(x) for x in lineup if scope.exact(x)}
        counts[bucket]["editions"] += 1
        counts[bucket]["lineupSlots"] += len(labels)
        names[bucket].update(labels)
    for k in counts:
        counts[k]["distinctNames"] = len(names[k])
    return {"asOf": today.isoformat(), "counts": counts,
            "admissionAllowed": False, "eventPublicationAllowed": False}
