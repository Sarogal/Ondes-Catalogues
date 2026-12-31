#!/usr/bin/env python3
"""Private-only measurable status of the Concerts intake/review pipeline.

Never exports candidates, official evidence or URLs into public Actions logs.
The cloud sync separately measures *actual* publications: this intake report
must never misrepresent an approval as a published concert.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from source_transport_observation import validate_cost


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


ROBOTS_BUCKETS = (
    "sameDecision", "legacyAllowedCommonHeld", "legacyHeldCommonAllowed",
    "legacyAllowedCommonDeferred", "legacyHeldCommonDeferred", "observationErrors",
)
ROBOTS_OUTCOMES = frozenset({
    "ROBOTS_ABSENT_ALLOWED", "ROBOTS_ALLOWED", "ROBOTS_ALLOWED_WITH_DELAY",
    "ROBOTS_CRAWL_DELAY_HELD", "ROBOTS_DISALLOWED", "ROBOTS_EMPTY_ALLOWED",
    "ROBOTS_HTTP_STATUS", "ROBOTS_INVALID", "ROBOTS_ORIGIN_MISMATCH",
    "ROBOTS_PARSED", "ROBOTS_SITEMAP_ONLY_ALLOWED", "ROBOTS_SIZE_REJECTED",
    "ROBOTS_UNAVAILABLE", "SOURCE_EDITORIALLY_EXCLUDED",
    "ROBOTS_OBSERVATION_UNAVAILABLE",
})


def describe_robots_observation(discovery):
    """Persist only bounded, internally consistent shadow diagnostics.

    Missing or malformed optional telemetry is distinct from a measured zero
    and can never prevent archiving or publishing independently eligible facts.
    """
    if "robotsPolicyObservation" not in discovery:
        return {"status": "not_observed"}
    raw = discovery["robotsPolicyObservation"]
    invalid = {"status": "invalid_observation"}

    def bounded(value):
        return type(value) is int and 0 <= value <= 100_000

    def counters(value, keys, max_entries):
        return (isinstance(value, dict) and len(value) <= max_entries
                and all(k in keys and bounded(v) for k, v in value.items()))

    if (not isinstance(raw, dict) or raw.get("mode") != "shadow_only"
            or type(raw.get("additionalNetworkRequests")) is not int
            or raw["additionalNetworkRequests"] != 0
            or not all(bounded(raw.get(k)) for k in
                       ("checks", "differenceChecksBeyondCap", *ROBOTS_BUCKETS))):
        return invalid
    checks = raw["checks"]
    if sum(raw[k] for k in ROBOTS_BUCKETS) != checks:
        return invalid
    outcomes = raw.get("commonOutcomes")
    differences = raw.get("differencesByOriginDigest")
    if (not counters(outcomes, ROBOTS_OUTCOMES, len(ROBOTS_OUTCOMES))
            or not checks - raw["observationErrors"] <= sum(outcomes.values()) <= checks
            or not isinstance(differences, dict) or len(differences) > 128):
        return invalid
    by_bucket = {k: 0 for k in ROBOTS_BUCKETS[1:]}
    for digest, row in differences.items():
        if (not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None
                or not counters(row, by_bucket, len(by_bucket))
                or not row or not all(row.values())):
            return invalid
        for key, value in row.items():
            by_bucket[key] += value
    if (any(v > raw[k] for k, v in by_bucket.items())
            or sum(by_bucket.values()) + raw["differenceChecksBeyondCap"]
               > checks - raw["sameDecision"]):
        return invalid
    # Optional duration telemetry must not invalidate the original observation.
    bands = raw.get("cadenceChecksByIntervalBand")
    durations = raw.get("cadenceSecondsByOriginDigest")
    band_keys = {"1-3", "4-10", "11-60", "61-86400"}
    cadence_total = raw["legacyAllowedCommonDeferred"] + raw["legacyHeldCommonDeferred"]
    duration_keys = {digest for digest, row in differences.items()
                     if row.get("legacyAllowedCommonDeferred", 0)
                     or row.get("legacyHeldCommonDeferred", 0)}
    duration_fields = {"cadenceDurationStatus": "not_observed"}
    if "cadenceChecksByIntervalBand" in raw or "cadenceSecondsByOriginDigest" in raw:
        duration_fields = {"cadenceDurationStatus": "invalid_observation"}
        if (counters(bands, band_keys, len(band_keys))
                and set(bands) == band_keys and sum(bands.values()) == cadence_total
                and isinstance(durations, dict) and set(durations) == duration_keys
                and all(type(value) is int and 1 <= value <= 86400
                        for value in durations.values())):
            duration_fields = {
                "cadenceDurationStatus": "observed",
                "cadenceChecksByIntervalBand": dict(sorted(bands.items())),
                "cadenceSecondsByOriginDigest": dict(sorted(durations.items())),
            }
    return {
        **duration_fields,
        "status": "observed", "mode": "shadow_only",
        "additionalNetworkRequests": 0, "checks": checks,
        **{k: raw[k] for k in ROBOTS_BUCKETS},
        "commonOutcomes": dict(sorted(outcomes.items())),
        "differencesByOriginDigest": {k: dict(sorted(v.items())) for k, v in
                                      sorted(differences.items())},
        "differenceChecksBeyondCap": raw["differenceChecksBeyondCap"],
    }


def _short_cadence_origin_metrics(value):
    if not isinstance(value, dict):
        return None
    digest, interval, count, elapsed = (value.get(k) for k in (
        "originDigest", "intervalSeconds", "waitedRequests", "waitedSeconds"))
    if (not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None
            or type(interval) is not int or not 0 <= interval <= 3
            or type(count) is not int or not 0 <= count <= 100000
            or type(elapsed) not in (int, float) or not 0 <= elapsed <= 86400):
        return None
    return {"originDigest": digest, "intervalSeconds": interval,
            "waitedRequests": count, "waitedSeconds": elapsed}


def describe_short_cadence_pilot(discovery):
    """Optional numeric telemetry; never an admission or publication input."""
    value = discovery.get("shortCadencePilot")
    if value is None:
        return {"status": "not_observed"}
    invalid = {"status": "invalid_observation"}
    if not isinstance(value, dict):
        return invalid
    status = value.get("status")
    if status in ("not_requested", "no_eligible_origin"):
        return {"status": status}
    if status != "observed":
        return invalid
    if value.get("mode") == "short_cadence_pilot":
        row = _short_cadence_origin_metrics(value)
        return {"status": status, **row} if row is not None else invalid
    if value.get("mode") != "short_cadence_group":
        return invalid
    raw = value.get("origins")
    if not isinstance(raw, list) or len(raw) != 2:
        return invalid
    rows = [_short_cadence_origin_metrics(item) for item in raw]
    if any(row is None for row in rows) or rows[0]["originDigest"] == rows[1]["originDigest"]:
        return invalid
    return {"status": status, "origins": rows,
            "waitedRequests": sum(row["waitedRequests"] for row in rows),
            "waitedSeconds": round(sum(row["waitedSeconds"] for row in rows), 3)}


def describe_venue(item):
    if item.get("error"):
        error = str(item["error"]).lower()
        status = ("robots_denied_or_unavailable" if "robots.txt" in error
                  else "source_error")
    else:
        status = "fetched"
    details = item.get("adapterDiagnostic") or {}
    # Keep only non-sensitive bounded counters in the private report:
    # page URL, concert ID, HTML excerpts and artist names remain private in
    # the discovery worker and are never sent to Actions logs.
    def count(value):
        return value if type(value) is int and 0 <= value <= 100_000 else 0

    result = {
        "name": item.get("venue", "unknown"), "status": status,
        "detailsRead": count(details.get("detailPagesRead", 0)),
        "detailsErrors": count(details.get("detailErrors", 0)),
        "pagesChecked": count(item.get("pagesChecked", 0)),
        "eventDetailLinksFound": count(item.get("eventDetailLinksFound", 0)),
        "eventDetailPagesFetched": count(item.get("eventDetailPagesFetched", 0)),
        "htmlVisibleBillLeads": count(item.get("htmlVisibleBillLeads", 0)),
        "candidatesDetected": count(item.get("candidatesDetected", 0)),
    }

    source_id = item.get("sourceId")
    cost = validate_cost(item.get("transportObservation"))
    if (isinstance(source_id, str)
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,160}", source_id)
            and cost is not None):
        result["sourceId"] = source_id
        result["transportObservation"] = cost
    return result


def describe_organizer(item):
    """Only non-sensitive counters; no organizer URL or event identity in metrics."""
    def bounded(value):
        return value if type(value) is int and 0 <= value <= 100_000 else 0

    status = item.get("status", "unknown")
    if status not in {"read", "held_source_unavailable"}:
        status = "unknown"
    return {
        "organizerSourceId": item.get("organizerSourceId", "unknown"),
        "status": status,
        "listingPageFetched": item.get("listingPageFetched") is True,
        "eventDetailLinks": bounded(item.get("eventDetailLinks")),
        "individualPagesRead": bounded(item.get("individualPagesRead")),
        "individualPagesHeld": bounded(item.get("individualPagesHeld")),
        "candidateCount": bounded(item.get("candidateCount")),
    }



def describe_osm(discovery, archive):
    """Bounded COUNTERS only; never copy untrusted site/artist/URL records."""
    fields = ("osmEligibleVenues", "osmRoomsConsidered", "osmSitesVerified",
              "osmDetailPagesQueued", "osmDetailPagesRead",
              "osmHeldSources", "osmDiscoveryCandidates",
              "osmNewPrivateCandidates", "osmRediscoveredPrivateCandidates")
    if discovery is None and archive is None:
        return {key: 0 for key in fields}
    if not isinstance(discovery, dict) or not isinstance(archive, dict):
        raise ValueError("Incomplete OSM metrics inputs")
    if (discovery.get("schema") != "grossesondes.concert.discovery.v1"
            or discovery.get("publicationAllowed") is not False
            or discovery.get("automaticPublication") is not False
            or not isinstance(discovery.get("candidates"), list)
            or not isinstance(discovery.get("triageCounts"), dict)
            or not isinstance(discovery.get("sourceChecks", {}), dict)):
        raise ValueError("Untrusted OSM discovery metrics")
    candidates = discovery["candidates"]
    values = discovery["triageCounts"]
    if (not all(type(v) is int and 0 <= v <= 100_000
                for v in values.values())
            or sum(values.values()) != len(candidates)):
        raise ValueError("OSM discovery counts inconsistent")
    if (len(candidates) > 100_000
            or not all(isinstance(c, dict)
                       and c.get("publicationAllowed") is False
                       and c.get("reviewRequired") is True
                       for c in candidates)):
        raise ValueError("OSM discovery candidates not quarantined")
    source = discovery.get("sourceChecks", {})
    def number(value):
        return value if type(value) is int and 0 <= value <= 100_000 else 0
    return {
        "osmEligibleVenues": number(discovery.get("eligiblePhysicalVenues")),
        "osmRoomsConsidered": number(source.get("roomsConsidered")),
        "osmSitesVerified": number(source.get("namedOsmWebsitesVerified")),
        "osmDetailPagesQueued": number(source.get("individualDetailsQueued")),
        "osmDetailPagesRead": number(source.get("detailPagesRead")),
        "osmHeldSources": number(source.get("sourcesHeld")),
        "osmDiscoveryCandidates": len(candidates),
        "osmNewPrivateCandidates": number(archive.get("added")),
        "osmRediscoveredPrivateCandidates": number(archive.get("seenAgain")),
    }


def describe_open_world(report):
    """Report only validated, private discovery counters; never approval claims."""
    keys = ("openWorldSitesConsidered", "openWorldBatchWikidataSites",
            "openWorldInternationalPilotSites", "openWorldInternationalPilotCandidates",
            "openWorldCandidates")
    unknown = dict.fromkeys(keys)
    if (not isinstance(report, dict)
            or report.get("schema") != "grossesondes.concert.discovery.v1"
            or report.get("sourceChannel") != "open_world_research"
            or report.get("publicationAllowed") is not False
            or report.get("automaticPublication") is not False):
        return unknown
    candidates = report.get("candidates")
    if (not isinstance(candidates, list) or len(candidates) > 100_000
            or not all(isinstance(c, dict) and c.get("publicationAllowed") is False
                       and c.get("reviewRequired") is True for c in candidates)):
        return unknown
    total, batch, pilot, leads = (report.get(k) for k in (
        "sitesConsidered", "batchWikidataSitesConsidered",
        "internationalPilotSitesConsidered", "internationalPilotCandidateCount"))
    if (not all(type(n) is int for n in (total, batch, pilot, leads))
            or not 0 <= pilot <= min(batch, 1)
            or not 0 <= batch <= total <= 5
            or not 0 <= leads <= 100_000
            or (not pilot and leads)):
        return unknown
    return dict(zip(keys, (total, batch, pilot, leads, len(candidates))))


def describe_preflight(report):
    """Distinguish all-lane proposal, validation and ledger counts from publication.

    Absent, blocked or malformed reports never imply zero proposals or a
    successful validation. The actual Publisher delta remains separate.
    """
    unknown = {"publisherPreflightStatus": "unavailable",
               "publisherProposals": None, "publisherValidatedApprovals": None,
               "publisherAppliedApprovals": None, "publisherRejectedProposals": None}
    if not isinstance(report, dict):
        return unknown
    status = report.get("status")
    if status == "blocked" and report.get("applied") is False and report.get("validatedByPublisher") is False:
        return {**unknown, "publisherPreflightStatus": "blocked",
                "publisherValidatedApprovals": 0, "publisherAppliedApprovals": 0}
    if status not in {"no_changes", "validated", "partially_validated"}:
        return unknown
    proposed, accepted, publishable, rejected = (
        report.get(k) for k in ("proposedApprovals", "newApprovals",
                                "publishableEvents", "rejectedCount"))
    if not all(type(v) is int and 0 <= v <= 100_000
               for v in (proposed, accepted, publishable, rejected)):
        return unknown
    if (proposed != accepted + rejected or accepted != publishable
            or report.get("validatedByPublisher") is not bool(accepted)
            or type(report.get("applied")) is not bool
            or (report["applied"] and not accepted)
            or status != ("partially_validated" if rejected else
                          "validated" if accepted else "no_changes")):
        return unknown
    return {"publisherPreflightStatus": status,
            "publisherProposals": proposed,
            "publisherValidatedApprovals": accepted,
            "publisherAppliedApprovals": accepted if report["applied"] else 0,
            "publisherRejectedProposals": rejected}



def _archive_counts(report):
    """Missing/invalid archives must never masquerade as a measured zero."""
    if not isinstance(report, dict):
        return None
    values = (report.get("added"), report.get("seenAgain"))
    if not all(type(v) is int and 0 <= v <= 100_000 for v in values):
        return None
    return {"added": values[0], "seenAgain": values[1]}


def describe_openagenda(report, archive):
    """Expose counters only, including the incremental yield over ODS."""
    unknown = {"status": "not_measured", "candidateCount": None,
               "odsCandidateCount": None, "failedPublicIndexRequests": None,
               "directStatus": "not_measured", "directCandidateCount": None,
               "directAdditionalCandidates": None, "agendasRead": None,
               "pagesRead": None, "heldRows": None, "truncated": None,
               "newPrivateCandidates": None, "rediscoveredPrivateCandidates": None}
    if (not isinstance(report, dict)
            or report.get("schema") != "grossesondes.concert.discovery.v1"
            or report.get("publicationAllowed") is not False
            or report.get("automaticPublication") is not False
            or not isinstance(report.get("candidates"), list)
            or len(report["candidates"]) > 100_000
            or not all(isinstance(c, dict) and c.get("publicationAllowed") is False
                       and c.get("reviewRequired") is True
                       for c in report["candidates"])):
        return unknown
    def bounded(value, cap):
        return value if type(value) is int and 0 <= value <= cap else None
    direct = report.get("directOpenAgenda")
    direct = direct if isinstance(direct, dict) else {}
    status = direct.get("status")
    if status not in ("not_configured", "public_read_key_unavailable",
                      "invalid_agenda_configuration", "agenda_identity_unavailable",
                      "read", "partial", "unavailable"):
        status = "not_measured"
    count = len(report["candidates"])
    ods = bounded(report.get("odsCandidateCount"), count)
    direct_count = bounded(direct.get("candidateCount"), min(count, 40))
    extra = bounded(direct.get("additionalCandidates"), min(count, 40))
    if (ods is None or direct_count is None or extra is None
            or extra > direct_count or ods+extra != count
            or direct_count-extra > ods):
        direct_count = extra = None
    archive_counts = _archive_counts(archive)
    if archive_counts and sum(archive_counts.values()) != count:
        archive_counts = None
    return {
        "status": "measured", "candidateCount": count,
        "odsCandidateCount": ods,
        "failedPublicIndexRequests": bounded(report.get("failedPublicIndexRequests"), 5),
        "directStatus": status,
        "directCandidateCount": direct_count, "directAdditionalCandidates": extra,
        "agendasRead": bounded(direct.get("agendasRead"), 1),
        "pagesRead": bounded(direct.get("pagesRead"), 2),
        "heldRows": bounded(direct.get("heldRows"), 40),
        "truncated": direct.get("truncated") if type(direct.get("truncated")) is bool else None,
        "newPrivateCandidates": archive_counts["added"] if archive_counts else None,
        "rediscoveredPrivateCandidates": archive_counts["seenAgain"] if archive_counts else None,
    }


def build(discovery, tours, registry, official, watch, archive_summaries, when,
          organizers=None, osm_venues=None, osm_archive=None, preflight=None,
          open_world=None, openagenda=None, openagenda_archive=None,
          referral_archives=None):
    if discovery.get("schema") != "grossesondes.concert.discovery.v1":
        raise ValueError("Invalid venue discovery")
    if tours.get("schema") != "grossesondes.concert.discovery.v1":
        raise ValueError("Invalid artist tour discovery")
    if registry.get("schema") != "grossesondes.concert.intake.v1":
        raise ValueError("Invalid private registry")
    if not isinstance(official.get("results"), list):
        raise ValueError("Official review missing")
    if not isinstance(watch.get("needsReview"), list):
        raise ValueError("Published watch missing")
    if organizers is None:
        organizers = {"schema": "grossesondes.concert.discovery.v1",
                      "candidates": [], "sourceChecks": []}
    if (organizers.get("schema") != "grossesondes.concert.discovery.v1"
            or not isinstance(organizers.get("candidates"), list)
            or not isinstance(organizers.get("sourceChecks"), list)):
        raise ValueError("Invalid first-party organizer report")
    osm_metrics = describe_osm(osm_venues, osm_archive)
    organizer_sources = [describe_organizer(x)
                         for x in organizers["sourceChecks"]
                         if isinstance(x, dict)]
    sources = [describe_venue(x) for x in discovery.get("venueChecks", [])]
    partner = [dict(x) for x in discovery.get("partnerChecks", [])]
    tour_checks = tours.get("sourceChecks", [])
    items = list(registry["items"].values())
    oa = describe_openagenda(openagenda, openagenda_archive)
    optional_archives = {"openagenda": _archive_counts(openagenda_archive)}
    for key in ("festivalReferrals", "municipalReferrals", "publishedFestivals"):
        optional_archives[key] = _archive_counts((referral_archives or {}).get(key))
    extra_added = sum(v["added"] for v in optional_archives.values() if v is not None)
    extra_seen = sum(v["seenAgain"] for v in optional_archives.values() if v is not None)
    return {
        "schema": "grossesondes.concert.intake.metrics.v1",
        **osm_metrics,
        **describe_preflight(preflight),
        **describe_open_world(open_world),
        "generatedAt": when,
        "venueObservationAt": discovery.get("generatedAt"),
        "venueScanSlot": (discovery.get("scanSlot")
                          if type(discovery.get("scanSlot")) is int
                          and discovery["scanSlot"] in (0, 1, 2) else None),
        "openAgendaDiscovery": oa,
        "additionalArchiveChannels": optional_archives,
        "additionalArchiveCoverageComplete": all(v is not None for v in optional_archives.values()),
        "publicCatalogueEventsObservedAtDiscovery": discovery.get(
            "catalogue", {}).get("events"),
        "venueSources": sources,
        "robotsPolicyObservation": describe_robots_observation(discovery),
        "shortCadencePilot": describe_short_cadence_pilot(discovery),
        "venueScanElapsedSeconds": (
            discovery["venueScanElapsedSeconds"]
            if type(discovery.get("venueScanElapsedSeconds")) in (float, int)
            and 0 <= discovery["venueScanElapsedSeconds"] <= 86400 else None),
        "venueHtmlVisibleBillLeads": sum(
            x["htmlVisibleBillLeads"] for x in sources),
        "venueEventDetailPagesFetched": sum(
            x["eventDetailPagesFetched"] for x in sources),
        "venueEventLinksDiscovered": sum(
            x["eventDetailLinksFound"] for x in sources),
        "venueSourcesFetched": sum(x["status"] == "fetched" for x in sources),
        "venueSourcesRobotsDeniedOrUnavailable": sum(
            x["status"] == "robots_denied_or_unavailable" for x in sources),
        "venueSourcesOtherErrors": sum(
            x["status"] == "source_error" for x in sources),
        "partnerChecks": partner,
        "tourSources": [
            {"artistId": x.get("artistId"), "status": x.get("status", "unknown"),
             "candidateCount": x.get("candidateCount", 0),
             "detailPagesRead": x.get("detailPagesRead", 0),
             "heldDetailErrors": x.get("heldDetailErrors", 0)}
            for x in tour_checks],
        "venueDiscoveriesThisRun": len(discovery["candidates"]),
        "tourDiscoveriesThisRun": len(tours["candidates"]),
        "organizerDiscoveriesThisRun": len(organizers["candidates"]),
        "organizerSources": organizer_sources,
        "organizerSourcesFetched": sum(
            x["status"] == "read" for x in organizer_sources),
        "organizerSourcesHeld": sum(
            x["status"] == "held_source_unavailable" for x in organizer_sources),
        "organizerDetailPagesRead": sum(
            x["individualPagesRead"] for x in organizer_sources),
        "organizerDetailPagesHeld": sum(
            x["individualPagesHeld"] for x in organizer_sources),
        "newPrivateCandidates": (sum(x.get("added", 0)
                                    for x in archive_summaries)
                                 + osm_metrics["osmNewPrivateCandidates"] + extra_added),
        "rediscoveredPrivateCandidates": (sum(x.get("seenAgain", 0)
                                              for x in archive_summaries)
                                           + osm_metrics["osmRediscoveredPrivateCandidates"] + extra_seen),
        "privateCandidatesTotal": len(items),
        "privatePending": sum(x.get("status") == "pending_review" for x in items),
        "privateEligibleStable": sum(
            x.get("status") == "pending_review"
            and x.get("stableObservations", 0) >= 2 for x in items),
        "privateDecided": sum(
            x.get("status") in ("approved", "rejected", "superseded") for x in items),
        "officialEvaluated": official.get("evaluated", 0),
        "officialHeld": len(official.get("held", [])),
        # Legacy lane only; all-lane counts are in publisherProposals.
        "approvalsProposed": len(official.get("newApprovals", [])),
        "expiredSkipped": official.get("expiredSkipped", 0),
        "publishedWatchChecked": watch.get("checked", 0),
        "publishedWatchAnomalies": len(watch["needsReview"]),
        # To avoid treating proposed approvals as actually published:
        "actuallyPublishedByThisIntake": 0,
        "actualPublicationMeasuredBy": "grossesondes-concerts-cloud-sync",
    }


def main():
    parser = argparse.ArgumentParser()
    for flag in ("discovery", "tours", "registry", "official", "watch",
                 "venue-archive", "tour-archive", "out"):
        parser.add_argument("--" + flag, required=True)
    parser.add_argument("--organizers", required=True)
    parser.add_argument("--organizer-archive", required=True)
    parser.add_argument("--osm-venues")
    parser.add_argument("--osm-archive")
    parser.add_argument("--preflight")
    parser.add_argument("--open-world")
    parser.add_argument("--openagenda")
    parser.add_argument("--openagenda-archive")
    parser.add_argument("--festival-referrals-archive")
    parser.add_argument("--municipal-referrals-archive")
    parser.add_argument("--published-festivals-archive")
    def read_preflight(path):
        try:
            return read(path) if path else None
        except (OSError, ValueError):
            return None
    args = parser.parse_args()
    data = build(read(args.discovery), read(args.tours), read(args.registry),
                 read(args.official), read(args.watch),
                 [read(args.venue_archive), read(args.tour_archive),
                  read(args.organizer_archive)],
                 dt.datetime.now(dt.timezone.utc).isoformat(),
                 organizers=read(args.organizers),
                 osm_venues=read(args.osm_venues) if args.osm_venues else None,
                 osm_archive=read(args.osm_archive) if args.osm_archive else None,
                 preflight=read_preflight(args.preflight),
                 open_world=read_preflight(args.open_world),
                 openagenda=read_preflight(args.openagenda),
                 openagenda_archive=read_preflight(args.openagenda_archive),
                 referral_archives={
                     "festivalReferrals": read_preflight(args.festival_referrals_archive),
                     "municipalReferrals": read_preflight(args.municipal_referrals_archive),
                     "publishedFestivals": read_preflight(args.published_festivals_archive),
                 })
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8")
    # Fixed marker, never expose private report or URL in a public job log.
    print("Private concert intake metrics written; no publication.")


if __name__ == "__main__":
    main()
