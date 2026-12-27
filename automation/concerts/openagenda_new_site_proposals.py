#!/usr/bin/env python3
"""Independent OpenAgenda concert + NEW named French site paired approvals.

A discovery row has no authority. Every initial proposal re-fetches the exact
OpenAgenda-owned UID-scoped export, validates agenda, event, date, complete
lineup, musical genre, scheduling and published physical address; then BAN
and named OSM geometry independently authenticate the venue. The production
Publisher repeats the entire chain. No second event domain or OSM website
ownership of OpenAgenda is required. No city centre or unlocated site passes.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from automation.concerts import openagenda_official_concert as oa
from automation.concerts import openagenda_discovery_identity as aliases
from automation.concerts import dynamic_new_site_approval_proposals as geography
from automation.concerts import event_site_pair_recheck as pairs
from automation.concerts import source_admission_intake as intake
from automation.concerts import source_cross_domain_corroboration as cross
from automation.concerts import source_evidence_probe as probe
from automation.concerts.independent_named_site_geo import _distance_meters
from scripts import concert_dynamic_new_site_source as publisher_source
from scripts import concert_event_site_contract as site_contract

SCHEMA = "grossesondes.concert.openagenda-new-site-proposals.v1"
MAX_CHECKS = 4
REVIEW_BUCKETS = frozenset({"genre_tag_review", "genre_unknown"})


def require(ok, reason):
    if not ok:
        raise ValueError("OpenAgenda new-site: " + reason)


def _site_key(name, city):
    # Routing only: use the existing-venue lane's conservative name key.
    # The original event's exact venue identity is still checked separately.
    return cross.clean_venue(name), intake.normalized(city)


def _registered_mirror_candidate(candidate):
    """Project a registered venue's mirror into the existing UID proof lane.

    No private observation is modified and no approval is granted. The
    pinned agenda ID is confirmed by the official UID export, including
    origin slug, event slug, date, place and entire visible roster.
    """
    from automation.concerts import nautilus_openagenda_review as mirror
    if candidate.get("source") != mirror.LABEL:
        return candidate
    detail = candidate.get("eventDetailUrl")
    if (not isinstance(detail, str) or candidate.get("sourcePage") != mirror.AGENDA
            or candidate.get("sourceUrl") != detail
            or mirror.detail_url(detail) != detail
            or candidate.get("venue") != mirror.PROFILE["name"]
            or candidate.get("city") != mirror.PROFILE["city"]
            or candidate.get("visibleBillEvidenceScope") !=
                "nautilus_index_artist_annotations_review_only"):
        return None
    names = candidate.get("visibleBillNames")
    if (not isinstance(names, list) or not names
            or not all(isinstance(n, str) and n.strip() for n in names)
            or candidate.get("leadArtist") != " + ".join(names)):
        return None
    event_uid = candidate.get("sourceEventId")
    agenda_uid = "64371698"
    try:
        oa.official_export_url(agenda_uid, event_uid)
    except (TypeError, ValueError):
        return None
    slug = detail.rsplit("/", 1)[-1]
    url = f"https://openagenda.com/le-nautilus-perpignan/events/{event_uid}_{slug}"
    if not oa.is_openagenda_event_url(url):
        return None
    return {**candidate, "source": "agenda_officiel_openagenda",
            "sourceUrl": url, "eventDetailUrl": url, "sourcePage": url,
            "openAgendaUid": agenda_uid, "openAgendaEventUid": event_uid,
            "mirrorObservedUrl": detail, "mirrorObservedBill": list(names)}


def eligible(registry, catalogue, today):
    require(isinstance(today, dt.date) and not isinstance(today, dt.datetime)
            and isinstance(registry, dict)
            and registry.get("schema") == intake.REGISTRY_SCHEMA
            and isinstance(registry.get("items"), dict)
            and isinstance(catalogue, dict)
            and catalogue.get("schemaVersion") == 1
            and all(isinstance(catalogue.get(k), list) for k in
                    ("venues", "events", "artists")),
            "untrusted candidate registry or catalogue")
    mapped = {_site_key(v.get("name"), v.get("city"))
              for v in catalogue["venues"] if isinstance(v, dict)}
    published = {(e.get("officialUrl"), e.get("date"))
                 for e in catalogue["events"] if isinstance(e, dict)}
    result = []
    for entry in registry["items"].values():
        if not isinstance(entry, dict):
            continue
        candidate = entry.get("candidate")
        if isinstance(candidate, dict):
            candidate = _registered_mirror_candidate(candidate)
        if (not isinstance(candidate, dict)
                or entry.get("status") != "pending_review"
                or type(entry.get("stableObservations")) is not int
                or entry["stableObservations"] < 1
                or candidate.get("source") != "agenda_officiel_openagenda"
                or candidate.get("reviewBucket") not in REVIEW_BUCKETS
                or candidate.get("possibleExistingConcert") is not False
                or candidate.get("publicationAllowed") is not False
                or candidate.get("reviewRequired") is not True
                or not all(isinstance(candidate.get(x), str)
                           and candidate[x].strip() for x in (
                               "venue", "city", "date", "leadArtist"))):
            continue
        url = candidate.get("eventDetailUrl") or candidate.get("sourceUrl")
        if (not oa.is_openagenda_event_url(url)
                or candidate.get("sourcePage") != url
                or candidate.get("sourceUrl") != url
                or _site_key(candidate["venue"], candidate["city"]) in mapped):
            continue
        try:
            day = dt.date.fromisoformat(candidate["date"])
            oa.official_export_url(candidate.get("openAgendaUid"),
                                   candidate.get("openAgendaEventUid"))
        except (TypeError, ValueError):
            continue
        if day < today or (url, candidate["date"]) in published:
            continue
        result.append((candidate["date"], url, candidate))
    # A finite network budget is NOT a whitelist of unknown cities/venues.
    # Genuine genre signals precede unclassified source hints, both rotate.
    result.sort(key=lambda x: (
        x[2]["reviewBucket"] != "genre_tag_review", x[0], x[1]))
    return aliases.unique_review_rows(result, 2)


def _unpublished_location(record):
    """Build only address research hints; NO coordinates or approval here."""
    require(isinstance(record, dict) and isinstance(record.get("location"), dict),
            "original physical place absent")
    place = record["location"]
    name, city, zip_code, address = (place.get("name"), place.get("city"),
                                      place.get("postalCode"), place.get("address"))
    require(all(isinstance(x, str) and 2 <= len(x.strip()) <= 220
                for x in (name, city, zip_code, address))
            and re.fullmatch(r"[0-9]{5}", zip_code) is not None
            and str(place.get("countryCode") or "").lower() in {
                "fr", "gp", "mq", "gf", "re", "yt", "nc", "pf",
                "wf", "pm", "bl", "mf",
            },
            "incomplete French street, named place or postal address")
    # The OA address often appends ", 76000 Rouen, France"; keep ONLY the
    # named street. Exact BAN proof must independently confirm its number,
    # postal code and municipality later.
    street = address.split(",", 1)[0].strip()
    require(4 <= len(street) <= 180, "original physical street missing")
    dept = (zip_code[:3] if zip_code.startswith(("97", "98"))
            else zip_code[:2])
    if zip_code.startswith("20"):
        # Corse 2A/2B: the INSEE commune code, when given, disambiguates.
        insee = str(place.get("insee") or "").upper()
        dept = insee[:2] if insee.startswith(("2A", "2B")) else ""
    require(site_contract.DEPT.fullmatch(dept) is not None,
            "official location department not independently identifiable")
    return {
        "name": name.strip(), "city": city.strip(), "address": street,
        "postalCode": zip_code, "department": dept, "region": "",
    }


def verified_openagenda_geography(place, official, fetch, cache):
    """Replay the same fresh geography in producer and Publisher."""
    from automation.concerts import independent_named_site_geo as named_geo
    lat, lon = official.get("latitude"), official.get("longitude")
    valid_point = (type(lat) in (float,int) and type(lon) in (float,int)
                   and all(math.isfinite(x) for x in (lat,lon))
                   and -56<=lat<=52 and -180<=lon<=180)
    mapped = dict(place)
    try:
        geography._independent_geo(mapped,fetch,cache)
    except named_geo.GovernmentAddressHeld as exc:
        if exc.code!="ban_street_name_mismatch" or not valid_point:
            raise

        def get(url, cap):
            body = fetch(url,cache)
            require(type(cap) is int and 0<cap<=650_000
                    and isinstance(body,str) and 0<len(body)<=min(cap,probe.MAX_BYTES),
                    "independent canonical street evidence unavailable")
            return body,url

        corrected = named_geo.numbered_street_variant(place,get,lat,lon)
        if corrected is None:
            raise
        geography._independent_geo(corrected,fetch,cache)
        mapped = corrected
    if lat is not None or lon is not None:
        require(valid_point and _distance_meters(lat,lon,mapped["latitude"],
                                                  mapped["longitude"])<=125,
                "OA GPS differs from independently named OSM feature")
    return mapped


def propose(row, catalogue, today, *, fetch=probe.safe_fetch):
    date, url, candidate = row
    require(oa.is_openagenda_event_url(url)
            and candidate.get("sourceUrl") == url
            and candidate.get("date") == date,
            "original source or date changed")
    agenda_uid, event_uid = (candidate.get("openAgendaUid"),
                             candidate.get("openAgendaEventUid"))
    cache = {}
    raw = fetch(oa.official_export_url(agenda_uid, event_uid), cache)
    try:
        doc = json.loads(raw)
        records = doc.get("events")
        require(doc.get("total") == 1 and isinstance(records, list)
                and len(records) == 1 and isinstance(records[0], dict),
                "original export does not contain unique event")
        place = _unpublished_location(records[0])
    except (TypeError, ValueError, KeyError, IndexError) as exc:
        raise ValueError("OpenAgenda new-site: original event data malformed") from exc
    require((intake.normalized(place["name"]), intake.normalized(place["city"])) ==
            (intake.normalized(candidate["venue"]), intake.normalized(candidate["city"])),
            "official place changed from discovered location")
    # A syndicated public agenda is only a discovery hint. Authenticate
    # the original UID pair, exact event slug and origin permalink from
    # the fresh export before signing or checking for published duplicates.
    url = oa.original_event_url_from_export(
        raw, url, agenda_uid=agenda_uid, event_uid=event_uid)
    names, genres = oa.verified_export(
        raw, url, date, place, agenda_uid=agenda_uid, event_uid=event_uid)
    if "mirrorObservedBill" in candidate:
        require([intake.normalized(n) for n in candidate["mirrorObservedBill"]] ==
                [intake.normalized(n) for n in names],
                "mirror and original complete bill differ")
    require(oa.observed_export_bill_matches(candidate["leadArtist"], names, raw, city=place["city"]),
            "observed headliner no longer on original bill")
    require(not any(_site_key(v.get("name"), v.get("city")) ==
                    _site_key(place["name"], place["city"])
                    for v in catalogue["venues"] if isinstance(v, dict)),
            "venue already published, use existing-site recheck")
    # BAN address score and unique OSM named site are independent of OA.
    # Missing OA GPS does not matter, but a contradictory one must fail.
    place = verified_openagenda_geography(
        place, records[0]["location"], fetch, cache)
    ids, fresh = pairs._artists(names, catalogue)
    lead_slug = intake.normalized(names[0]).replace(" ", "-")[:68]
    city_slug = intake.normalized(place["city"]).replace(" ", "-")[:70]
    event_id = "go-c-" + date.replace("-", "") + "-" + city_slug + "-" + lead_slug
    require(site_contract.SLUG.fullmatch(event_id) is not None
            and len(set(ids)) == len(names)
            and not any(e.get("id") == event_id
                or (e.get("officialUrl") == url and e.get("date") == date)
                or (e.get("date") == date and
                    e.get("venueId") == place["id"] and
                    bool(set(e.get("artistIds") or []) & set(ids)))
                for e in catalogue["events"] if isinstance(e, dict)),
            "existing or overlapping concert")
    checked = today.isoformat()
    event = {
        "reviewDecision": "approved",
        "reviewedBy": "independent-official-verifier",
        "reviewedAt": checked,
        "officialEvidence": [
            {"url": url, "proofType": "official-organizer-or-venue",
             "checkedAt": checked,
             "checkedFields": ["artists", "date", "venue", "genre"]},
            {"url": url, "proofType": publisher_source.OPENAGENDA_NEW_PROFILE,
             "checkedAt": checked,
             "checkedFields": list(publisher_source.OPENAGENDA_NEW_CHECKED),
             "officialArtistNames": names, "officialGenreLabels": genres,
             "officialOpenAgendaUid": str(agenda_uid),
             "officialOpenAgendaEventUid": str(event_uid),
             "namedOsmUrl": place["geoSource"]},
        ],
        "event": {
            "id": event_id, "title": " + ".join(names), "date": date,
            "time": None, "artistIds": ids, "venueId": place["id"],
            "genres": genres, "status": "confirmed",
            "officialUrl": url, "sourceType": "organisateur",
        },
        "newArtists": fresh,
    }
    site_approval = {
        "reviewDecision": "approved",
        "reviewedBy": "independent-official-verifier",
        "reviewedAt": checked,
        "venueKind": site_contract.PROFILE,
        "locationKind": "named-physical-site",
        "venue": place,
        "eventBinding": {
            "eventId": event_id, "eventDate": date,
            "eventOfficialUrl": url, "authoritySourceUrl": url,
            "authorityArtistId": None,
        },
        "officialEvidence": [
            {"url": url, "proofType": "official-event-location",
             "checkedAt": checked,
             "checkedFields": ["eventId", "date", "venueName", "city", "country"],
             "eventId": event_id, "venueName": place["name"],
             "city": place["city"], "country": "FR"},
            {"url": place["geoSource"], "proofType": "independent-osm-site",
             "checkedAt": checked,
             "checkedFields": ["venueName", "city", "coordinates", "country"],
             "venueName": place["name"], "city": place["city"],
             "country": "FR", "latitude": place["latitude"],
             "longitude": place["longitude"],
             "geoPrecision": place["geoPrecision"]},
        ],
    }
    original_venues = {v["id"]: v for v in catalogue["venues"]}
    original_artists = {a["id"]: a for a in catalogue["artists"]}
    # Re-fetch independently at the proposal boundary; then REAL Publisher
    # performs another full replay on the private preflight and cloud sync.
    publisher_source.verify_openagenda(
        event, site_approval, original_venues, original_artists, today,
        fetch=fetch)
    site_contract.validate(
        site_approval, today, [event], origin_venues=original_venues,
        origin_artists=original_artists, fetch=fetch)
    return event, site_approval


def _prioritize_previous_pair(chosen, eligible_rows, prior, signed_ids, limit):
    return geography.prioritize_previous_pair(
        chosen, eligible_rows, prior, signed_ids, limit,
        schema=SCHEMA, success_state="publisher_bound_openagenda_event_site_pair",
        preserve_genre_cohort=True)



# Revisit ONLY failures whose corresponding verifier has changed. This is
# scheduling memory, not evidence, and never modifies a review decision.
REVISION_FILES = {
    "genre": ("automation/concerts/openagenda_official_concert.py",
              "automation/concerts/artist_official_bio.py",
              "scripts/concert_event_site_contract.py"),
    "street": ("automation/concerts/independent_named_site_geo.py",
               "automation/concerts/openagenda_new_site_proposals.py",
               "scripts/concert_dynamic_new_site_source.py"),
}


def _proof_revisions():
    revisions = {}
    for kind, paths in REVISION_FILES.items():
        digest = hashlib.sha256()
        try:
            for path in paths:
                digest.update(path.encode("utf-8") + b"\0")
                digest.update(hashlib.sha256((ROOT / path).read_bytes()).digest())
        except OSError:
            continue
        revisions[kind] = digest.hexdigest()
    return revisions


def _revision_valid(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}",value) is not None


def _failure_kind(check):
    if (not isinstance(check,dict)
            or check.get("state")!="held_original_or_named_site_unverified"):
        return None
    if check.get("reason")=="OpenAgenda: original metal/punk genre evidence missing":
        return "genre"
    if (check.get("geoDiagnostic")=="ban_street_name_mismatch"
            and check.get("reason")=="Independent BAN/OSM site: one exact government street address required"):
        return "street"
    return None


def _proof_retry_memory(prior, selected):
    if (not isinstance(prior,dict) or prior.get("schema")!=SCHEMA
            or prior.get("publicationAllowed") is not False
            or prior.get("privateApprovalApplied") is not False):
        return {}
    active = {geography.site_review_key(row):row for row in selected}
    memory = prior.get("proofRetryMemory")
    if isinstance(memory,dict):
        return {k:v for k,v in list(memory.items())[-geography.MAX_SITE_REVIEW_MEMORY:]
                if k in active and isinstance(v,dict)
                and v.get("kind") in REVISION_FILES
                and (v.get("revision")=="legacy" or _revision_valid(v.get("revision")))}
    # One-time migration of the last report, never a guess about older holds.
    if "proofRetryMemory" in prior:
        return {}
    result = {}
    checks = prior.get("candidateChecks",[])
    if not isinstance(checks,list):
        return {}
    for check in checks[:6]:
        kind = _failure_kind(check)
        if not kind:
            continue
        key = check.get("reviewKey")
        row = active.get(key) if isinstance(key,str) else None
        if row is not None and row[0]==check.get("date") and row[2].get("candidateId")==check.get("candidateId"):
            result[key] = {"kind":kind,"revision":"legacy"}
    return result


def _prioritize_changed_proof(chosen, selected, memory, revisions, pair_retried, limit):
    """At most one retry, same cohort, no extra checks or pair displacement."""
    chosen = list(chosen)
    if limit<2 or pair_retried:
        return chosen,set()
    by_key = {geography.site_review_key(row):row for row in selected}
    for key, hold in memory.items():
        revision = revisions.get(hold["kind"])
        if not _revision_valid(revision) or revision==hold["revision"] or key not in by_key:
            continue
        row = by_key[key]
        if row in chosen:
            return chosen,{key}
        positions = [i for i, current in enumerate(chosen)
                     if current[2]["reviewBucket"]==row[2]["reviewBucket"]]
        # Preserve a normal check in this cohort; otherwise use ordinary
        # rotation instead of starving a one-check unknown cohort.
        if len(positions)>=2:
            chosen[positions[-1]] = row
            return chosen,{key}
    return chosen,set()


def build(registry, catalogue, before, today, *, slot=0, limit=MAX_CHECKS,
          fetch=probe.safe_fetch, prior=None):
    require(isinstance(before, dict) and
            before.get("schema") == "grossesondes.concert.approvals.v1"
            and isinstance(before.get("approvals"), list)
            and isinstance(before.get("venueApprovals"), list)
            and type(slot) is int and slot in (0, 1, 2)
            and type(limit) is int and 1 <= limit <= 6,
            "private approval ledger or bounded scan invalid")
    selected = eligible(registry, catalogue, today)
    memory = geography.site_review_memory(prior, SCHEMA, selected)
    proof_revisions = _proof_revisions()
    proof_memory = _proof_retry_memory(prior, selected)
    # Prefer leads already carrying an event-scoped metal/punk hint: the
    # broad OpenAgenda index also contains many nonmusic "metal" matches.
    # At the normal four-check budget use 3 priority + 1 unknown. The
    # unknown pool still rotates on every scheduled slot, so unknown bands
    # are never permanently excluded. This is scheduling ONLY: neither pool
    # grants trust and Publisher independently verifies every original event.
    priority = [x for x in selected
                if x[2]["reviewBucket"] == "genre_tag_review"]
    unknown = [x for x in selected
               if x[2]["reviewBucket"] != "genre_tag_review"]
    tick = (today - dt.date(2026, 11, 22)).days * 3 + slot
    if limit == 1 and priority and unknown:
        priority_quota = 0 if tick % 4 == 3 else 1
    else:
        priority_quota = (limit if not unknown else
                          max(1, limit - max(1, limit // 4)))
    priority_count = min(len(priority), priority_quota)
    unknown_count = min(len(unknown), limit - priority_count)
    chosen = geography.rank_site_reviews(
        priority, tick * max(1, priority_count), memory)[:priority_count]
    chosen.extend(geography.rank_site_reviews(
        unknown, tick * max(1, unknown_count), memory)[:unknown_count])
    if len(chosen) < min(limit, len(selected)):
        remaining = [row for row in selected if row not in chosen]
        chosen.extend(geography.rank_site_reviews(
            remaining, tick * limit, memory)[:limit - len(chosen)])
    output = copy.deepcopy(before)
    current = copy.deepcopy(catalogue)
    signed_ids = {a.get("event", {}).get("id") for a in before["approvals"]
                  if isinstance(a, dict)}
    signed_sites = {a.get("venue", {}).get("id") for a in before["venueApprovals"]
                    if isinstance(a, dict)}
    chosen, retried = _prioritize_previous_pair(
        chosen, selected, prior, signed_ids, limit)
    chosen, proof_retried = _prioritize_changed_proof(
        chosen, selected, proof_memory, proof_revisions, retried, limit)
    states, reasons, checks = Counter(), Counter(), []
    geo_diagnostics = Counter()
    for row in chosen:
        key = geography.site_review_key(row)
        check = {"candidateId": str(row[2].get("candidateId", ""))[:120],
                 "date": row[0], "reviewKey": key}
        if key in retried:
            check["immediatePairRetry"] = True
        if key in proof_retried:
            check["changedProofRetry"] = True
        try:
            event, site = propose(row, current, today, fetch=fetch)
            eid, vid = event["event"]["id"], site["venue"]["id"]
            require(eid not in signed_ids and vid not in signed_sites,
                    "concert or venue already approved privately")
            output["approvals"].append(event)
            output["venueApprovals"].append(site)
            signed_ids.add(eid)
            signed_sites.add(vid)
            current["events"].append(event["event"])
            current["venues"].append(site["venue"])
            current["artists"].extend({**a, "aliases": []}
                                      for a in event["newArtists"])
            check["state"] = "publisher_bound_openagenda_event_site_pair"
            check["proposedEventId"] = eid
        except (ValueError, KeyError, IndexError, TypeError, OSError,
                TimeoutError) as exc:
            check["state"] = "held_original_or_named_site_unverified"
            message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            check["reason"] = re.sub(
                r"https?://\S+", "[url]", " ".join(message.split()))[:180]
            reasons[check["reason"]] += 1
            # Diagnostics only; never modify the approval decision. Follow
            # the bounded explicit cause chain through producer wrappers.
            cause = exc
            for _ in range(4):
                code = getattr(cause, "code", None)
                if isinstance(code, str) and code in (
                        set(geography.named_geo.GovernmentAddressHeld.CODES)
                        | geography.named_geo.NamedFeatureHeld.CODES):
                    check["geoDiagnostic"] = code
                    geo_diagnostics[code] += 1
                    break
                cause = getattr(cause, "__cause__", None)
                if cause is None:
                    break
        proof_memory.pop(key,None)
        kind = _failure_kind(check)
        if kind and _revision_valid(proof_revisions.get(kind)):
            proof_memory[key] = {"kind":kind,"revision":proof_revisions[kind]}
        states[check["state"]] += 1
        checks.append(check)
    return output, {
        "schema": SCHEMA, "asOf": today.isoformat(), "scanSlot": slot,
        "eligibleUnknownSites": len(selected), "examined": len(chosen),
        "immediatePairRetries": len(retried),
        "changedProofRetries": len(proof_retried),
        "proofRevisions": proof_revisions,
        "proofRetryMemory": dict(list(proof_memory.items())[-geography.MAX_SITE_REVIEW_MEMORY:]),
        "stateCounts": dict(states), "rejectionReasons": dict(reasons),
        "candidateChecks": checks,
        "reviewMemory": geography.remember_site_reviews(memory, chosen),
        "firstReviewInMemory": sum(geography.site_review_key(row) not in memory for row in chosen),
        "geoDiagnostics": dict(sorted(geo_diagnostics.items())),
        "privateApprovalApplied": False, "publicationAllowed": False,
    }


def main():
    parser = argparse.ArgumentParser()
    for field in ("registry", "catalogue", "candidate", "output", "report"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--scan-slot", type=int, choices=(0, 1, 2), default=0)
    parser.add_argument("--limit", type=int, default=MAX_CHECKS)
    args = parser.parse_args()
    today = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    output, report = build(
        json.loads(args.registry.read_text(encoding="utf-8")),
        json.loads(args.catalogue.read_text(encoding="utf-8")),
        json.loads(args.candidate.read_text(encoding="utf-8")),
        today, slot=args.scan_slot, limit=args.limit,
        prior=geography.read_site_review_memory(args.report))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print("OpenAgenda new sites: publisher-bound private evidence checked")


if __name__ == "__main__":
    main()
