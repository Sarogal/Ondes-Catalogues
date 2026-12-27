"""Non-regression: private funnel may diagnose, never change approval gates."""
import copy
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import registry_funnel as f


def row(candidate_id, **changes):
    candidate = {
        "candidateId": candidate_id,
        "source": "agenda_officiel_atabal_detail",
        "sourceUrl": "https://official.example/events/" + candidate_id,
        "date": "2027-03-11",
        "name": "A + B",
        "venue": "Test Hall",
        "city": "Nantes",
        "reviewBucket": "genre_tag_review",
        "officialDetailFound": True,
        "possibleExistingConcert": False,
        "publicationAllowed": False,
        "reviewRequired": True,
    }
    record_updates = changes.pop("_record", {})
    candidate.update(changes)
    return {"candidate": candidate, "status": "pending_review",
            "stableObservations": 2, "identitySignature": "signed",
            **record_updates}


def fixtures(*rows):
    return (
        {"schema": f.REGISTRY_SCHEMA, "items": {str(i): r for i, r in enumerate(rows)}},
        {"schema": f.APPROVALS_SCHEMA, "approvals": []},
        {"schemaVersion": 1, "events": []},
    )


class FunnelTests(unittest.TestCase):
    def test_future_stable_source_is_only_ready_for_recheck(self):
        r, a, c = fixtures(row("one"))
        before = copy.deepcopy((r, a, c))
        result = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(result["readyForIndependentRecheck"], 1)
        self.assertEqual(result["privateApprovedEventsTotal"], 0)
        self.assertEqual(result["publicEventsTotal"], 0)
        self.assertIs(result["publicationAllowed"], False)
        self.assertEqual((r, a, c), before)

    def test_first_observation_matches_reviewed_rechecker_but_never_approves(self):
        r, a, c = fixtures(
            row("first", _record={"stableObservations": 1, "observations": 99}),
            row("missing", _record={"stableObservations": 0, "observations": 99}),
            row("unknown", source="agenda_officiel_unknown",
                _record={"stableObservations": 1}),
        )
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["readyForIndependentRecheck"], 1)
        self.assertEqual(out["stableCandidatesInSupportedSourceQueue"], 0)
        self.assertEqual(out["exclusiveBlockingReasons"]["observation_identity_missing"], 1)
        self.assertEqual(out["exclusiveBlockingReasons"]["awaiting_distinct_day_stability"], 1)
        self.assertEqual(out["privateApprovedEventsTotal"], 0)
        self.assertFalse(out["publicationAllowed"])

    def test_openagenda_new_site_uses_real_offline_admission_selector(self):
        url = "https://openagenda.com/fr/agenda/events/12345678_example"
        def oa(key, bucket, event_uid="12345678", **kwargs):
            return row(key, source="agenda_officiel_openagenda",
                       sourceUrl=url + "-" + key,
                       sourcePage=url + "-" + key,
                       eventDetailUrl=url + "-" + key,
                       openAgendaUid="9969608", openAgendaEventUid=event_uid,
                       leadArtist="A", reviewBucket=bucket,
                       _record={"stableObservations": 1}, **kwargs)
        r, a, c = fixtures(oa("tagged", "genre_tag_review"),
                           oa("unknown", "genre_unknown", event_uid="12345679"),
                           oa("duplicate", "genre_tag_review", possibleExistingConcert=True))
        c.update(venues=[], artists=[])
        saved = copy.deepcopy((r, a, c))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        route = out["dynamicIndependentRecheck"]
        self.assertTrue(route["evaluated"])
        self.assertEqual(route["eligibleByRoute"], {"openAgendaNewSite": 2})
        self.assertEqual(route["eligibleDistinctCandidateRows"], 2)
        self.assertEqual(route["genreUnknownEligibleRows"], 1)
        self.assertEqual(out["exclusiveBlockingReasons"], {
            "ready_for_dynamic_independent_recheck": 1,
            "musical_genre_unconfirmed": 1,
            "possible_duplicate_requires_reconciliation": 1})
        self.assertFalse(route["publicationAllowed"])
        self.assertEqual((r, a, c), saved)
        self.assertNotIn(url, str(route))

    def test_openagenda_funnel_counts_exact_alias_once_in_actual_review_queue(self):
        def oa(key, bucket):
            url = "https://openagenda.com/" + key + "/events/example"
            return row(key, source="agenda_officiel_openagenda",
                       sourceUrl=url, sourcePage=url, eventDetailUrl=url,
                       openAgendaUid="9969608", openAgendaEventUid="12345678",
                       leadArtist="A", reviewBucket=bucket,
                       _record={"stableObservations": 1})
        r, a, c = fixtures(oa("original", "genre_tag_review"),
                           oa("syndicated", "genre_unknown"))
        c.update(venues=[], artists=[])
        saved = copy.deepcopy((r, a, c))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        route = out["dynamicIndependentRecheck"]
        self.assertEqual(route["eligibleByRoute"], {"openAgendaNewSite": 1})
        self.assertEqual(route["eligibleDistinctCandidateRows"], 1)
        self.assertEqual(route["genreUnknownEligibleRows"], 0)
        self.assertEqual(out["privateApprovedEventsTotal"], 0)
        self.assertEqual(out["publicEventsTotal"], 0)
        self.assertEqual((r, a, c), saved)

    def test_registered_mirror_reports_actual_route_and_exact_public_match(self):
        source = "https://le-nautilus.org/agenda/le-nautilus/concert-punk-4955913"
        canonical = "https://openagenda.com/le-nautilus-perpignan/events/95867768_concert-punk-4955913"
        r, a, c = fixtures(row("mirror", source="nautilus_openagenda_index_review",
            sourcePage="https://le-nautilus.org/agenda/le-nautilus/", sourceUrl=source,
            eventDetailUrl=source, sourceEventId="95867768", venue="Le Nautilus",
            city="Perpignan", department="66", name="Concert Punk", leadArtist="A + B",
            visibleBillNames=["A", "B"], officialDetailFound=False,
            visibleBillEvidenceScope="nautilus_index_artist_annotations_review_only"))
        c.update(venues=[], artists=[])
        day = dt.date(2026, 11, 9)
        pristine = copy.deepcopy((r, a, c))
        out = f.build(r, a, c, day)
        self.assertEqual(out["dynamicIndependentRecheck"]["eligibleByRoute"], {"openAgendaNewSite": 1})
        self.assertEqual(out["exclusiveBlockingReasons"], {"ready_for_dynamic_independent_recheck": 1})
        self.assertEqual(out["publicEventsTotal"], 0)
        self.assertEqual((r, a, c), pristine)
        c["venues"].append({"id": "test-nautilus", "name": "Le Nautilus",
                            "city": "Perpignan", "department": "66"})
        out = f.build(r, a, c, day)
        self.assertEqual(out["dynamicIndependentRecheck"]["eligibleByRoute"], {"existingOfficialSite": 1})
        self.assertEqual(out["exclusiveBlockingReasons"], {"ready_for_dynamic_independent_recheck": 1})
        c["events"].append({"id": "test-event", "officialUrl": canonical,
                            "date": "2027-03-11", "venueId": "test-nautilus"})
        out = f.build(r, a, c, day)
        self.assertEqual(out["exactPublishedUrlDateInRegistry"], 1)
        self.assertEqual(out["exclusiveBlockingReasons"], {"already_published_exact_url_date": 1})
        self.assertFalse(out["publicationAllowed"])
        self.assertNotIn(canonical, str(out))

    def test_unlisted_outdoor_places_are_reported_without_granting_trust(self):
        r, a, c = fixtures(
            row("synthetic-unlisted-place", source="artist_official_tour",
                venue="Esplanade de la place publique", city="Paris",
                newVenueToReview=True, reviewBucket="genre_tag_review",
                sameCityArtistCollisionAdvisory=True),
            row("synthetic-genre-unknown", source="promoter_official_tour",
                venue="Parc municipal", city="Nîmes",
                reviewBucket="genre_unknown", newVenueToReview=True,
                _record={"stableObservations": 1}),
            row("known-salle", newVenueToReview=False),
            row("missing-place", venue="", city=""),
        )
        before = copy.deepcopy((r, a, c))
        report = f.build(r, a, c, dt.date(2026, 11, 9))
        loc = report["eventLocationReview"]
        self.assertEqual(loc["futureUnlistedLocationLeads"], 2)
        self.assertEqual(loc["genreEvidencePresent"], 1)
        self.assertEqual(loc["stableOnDistinctDays"], 1)
        self.assertEqual(loc["differentNamedVenueCollisionAdvisories"], 1)
        self.assertEqual(loc["missingNamedPlaceOrCity"], 1)
        self.assertIs(loc["publicationAllowed"], False)
        self.assertEqual((r, a, c), before)
        for secret in ("synthetic-unlisted-place", "Esplanade de la place publique",
                       "synthetic-genre-unknown", "Parc municipal"):
            self.assertNotIn(secret, str(report))

    def test_unlisted_location_counters_ignore_expired_published_and_future_decided(self):
        arow = row("to-ignore", newVenueToReview=True,
                   sameCityArtistCollisionAdvisory=True)
        r, a, c = fixtures(
            arow,
            row("expired", date="2026-10-01", newVenueToReview=True),
            row("published", newVenueToReview=True),
            row("rejected", newVenueToReview=True,
                _record={"status": "rejected"}),
        )
        c["events"].append({
            "id": "published-id", "date": "2027-03-11",
            "officialUrl": "https://official.example/events/published",
            "venueId": "known",
        })
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["eventLocationReview"]["futureUnlistedLocationLeads"], 1)
        self.assertEqual(out["eventLocationReview"]["differentNamedVenueCollisionAdvisories"], 1)
        self.assertIs(out["publicationAllowed"], False)

    def test_supported_source_is_required_for_current_auto_recheck(self):
        x = row("one", source="agenda_officiel_future_venue_detail")
        r, a, c = fixtures(x)
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["documentedOfficialGenreLeadsPendingFreshVerification"], 1)
        self.assertEqual(out["exclusiveBlockingReasons"]["verified_adapter_not_available"], 1)
        self.assertEqual(out["readyForIndependentRecheck"], 0)

    def test_three_new_official_venue_sources_are_ready_but_not_approved(self):
        sources = (
            "bbc_official_detail_review",
            "agenda_officiel_cave_poetes_detail",
            "agenda_officiel_bonjour_minuit_detail_review",
        )
        r, a, c = fixtures(*(row("new-venue-" + str(i), source=source)
                              for i, source in enumerate(sources)))
        before = copy.deepcopy((r, a, c))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["readyForIndependentRecheck"], 3)
        self.assertEqual(out["stableCandidatesInSupportedSourceQueue"], 3)
        self.assertEqual(out["privateApprovedEventsTotal"], 0)
        self.assertEqual(out["publicEventsTotal"], 0)
        self.assertIs(out["publicationAllowed"], False)
        self.assertEqual((r, a, c), before)
        for source in sources:
            self.assertEqual(out["sourceBlockingReasons"][source],
                             {"ready_for_independent_recheck": 1})

    def test_molotov_rex_backstage_do_not_require_discovery_detail_flag(self):
        # Their actual recheck contracts fetch the official individual page;
        # the registry's discovery-only flag must not hide them as blockers.
        sources = (
            "agenda_officiel_molotov_genre",
            "agenda_officiel_rex_genre",
            "agenda_officiel_backstage_detail",
        )
        r, a, c = fixtures(*(row("candidate-" + str(i), source=source,
                                  officialDetailFound=False)
                              for i, source in enumerate(sources)))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["readyForIndependentRecheck"], 3)
        self.assertEqual(out["stableCandidatesInSupportedSourceQueue"], 3)
        self.assertEqual(out["privateApprovedEventsTotal"], 0)
        for source in sources:
            self.assertEqual(out["sourceBlockingReasons"][source],
                             {"ready_for_independent_recheck": 1})
        self.assertNotIn("missing_first_party_detail_evidence",
                         out["exclusiveBlockingReasons"])

    def test_detail_required_adapters_stay_held_without_discovery_flag(self):
        sources = sorted(f.DISCOVERY_DETAIL_FLAG_REQUIRED_SOURCES)
        r, a, c = fixtures(*(row("required-" + str(i), source=source,
                                  officialDetailFound=False)
                              for i, source in enumerate(sources)))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["readyForIndependentRecheck"], 0)
        self.assertEqual(
            out["exclusiveBlockingReasons"]["missing_first_party_detail_evidence"],
            len(sources))
        for source in sources:
            self.assertEqual(out["sourceBlockingReasons"][source],
                             {"missing_first_party_detail_evidence": 1})

    def test_private_source_blocker_matrix_is_exclusive_and_anonymized(self):
        r, a, c = fixtures(
            row("private-molotov-123",
                source="agenda_officiel_molotov_genre",
                officialDetailFound=False),
            row("private-rex-456",
                source="agenda_officiel_rex_genre",
                reviewBucket="genre_unknown"),
            row("private-molotov-789",
                source="agenda_officiel_molotov_genre",
                _record={"stableObservations": 1}),
        )
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        matrix = out["sourceBlockingReasons"]
        self.assertEqual(sum(sum(k.values()) for k in matrix.values()), 3)
        self.assertEqual(matrix["agenda_officiel_molotov_genre"],
                         {"ready_for_independent_recheck": 2})
        self.assertEqual(matrix["agenda_officiel_rex_genre"],
                         {"musical_genre_unconfirmed": 1})
        self.assertEqual(out["readyForIndependentRecheck"], 2)
        self.assertNotIn("private-molotov-123", str(matrix))
        self.assertNotIn("official.example", str(matrix))
        self.assertIs(out["publicationAllowed"], False)

    def test_bateau_official_recheck_is_counted_after_adapter_activation(self):
        r, a, c = fixtures(row("bateau", source="bateau_ivre_official_detail_review"))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["readyForIndependentRecheck"], 1)
        self.assertEqual(out["stableCandidatesInSupportedSourceQueue"], 1)
        self.assertIs(out["publicationAllowed"], False)

    def test_exact_url_date_published_or_approved_takes_precedence(self):
        r, a, c = fixtures(row("one"), row("two"), row("three"))
        a["approvals"].append({
            "reviewDecision": "approved",
            "event": {"officialUrl": "https://official.example/events/two",
                      "date": "2027-03-11"}})
        c["events"].append({
            "officialUrl": "https://official.example/events/three",
            "date": "2027-03-11"})
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["readyForIndependentRecheck"], 1)
        self.assertEqual(out["exactApprovedUrlDateInRegistry"], 1)
        self.assertEqual(out["exactPublishedUrlDateInRegistry"], 1)
        self.assertEqual(out["exclusiveBlockingReasons"]["already_approved_exact_url_date"], 1)
        self.assertEqual(out["exclusiveBlockingReasons"]["already_published_exact_url_date"], 1)

    def test_undated_expired_unknown_and_possible_duplicate_are_separate(self):
        r, a, c = fixtures(
            row("no-date", date=None, reviewBucket="undated_lead"),
            row("old", date="2026-11-08"),
            row("no-genre", reviewBucket="genre_unknown"),
            row("possible", possibleExistingConcert=True),
        )
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        counts = out["exclusiveBlockingReasons"]
        self.assertEqual(counts["undated"], 1)
        self.assertEqual(counts["expired"], 1)
        self.assertEqual(counts["musical_genre_unconfirmed"], 1)
        self.assertEqual(counts["possible_duplicate_requires_reconciliation"], 1)
        self.assertEqual(sum(counts.values()), 4)

    def test_effective_states_and_approximate_discovery_lag_are_private_aggregates(self):
        r, a, c = fixtures(
            row("published", _record={"firstSeenAt": "2026-11-10T12:00:00+00:00"}),
            row("published-same-day", _record={"firstSeenAt": "2026-11-13T09:00:00+00:00"}),
            row("approved"),
            row("pending"),
            row("rejected", _record={"status": "rejected"}),
        )
        a["approvals"] = [{
            "reviewDecision": "approved",
            "event": {"date": "2027-03-11",
                      "officialUrl": "https://official.example/events/approved"}
        }]
        def published_event(id_, history_day):
            return {
                "id": "go-c-" + id_,
                "date": "2027-03-11",
                "officialUrl": "https://official.example/events/" + id_,
                "history": [{"date": history_day,
                             "change": "Ajout après revue des preuves officielles"}],
            }
        c["events"] = [published_event("published", "2026-11-12"),
                       published_event("published-same-day", "2026-11-13")]
        saved = copy.deepcopy((r, a, c))
        report = f.build(r, a, c, dt.date(2026, 11, 15))
        self.assertEqual(report["candidatePrivateStatuses"], {
            "pending_review": 4, "rejected": 1})
        self.assertEqual(report["effectiveCandidateStates"], {
            "approved_not_published_exact_url_date": 1,
            "pending_not_exactly_matched": 1,
            "privately_decided_not_exactly_matched": 1,
            "published_exact_url_date": 2,
        })
        delays = report["discoveryToFirstRecordedPublication"]
        self.assertTrue(delays["estimated"])
        self.assertEqual(delays["measuredDistinctEvents"], 2)
        self.assertEqual((delays["minDays"], delays["medianDays"], delays["maxDays"]),
                         (0, 1, 2))
        self.assertEqual(report["lastSevenDaysInclusive"][
            "publicEventsFirstRecordedInHistoryByDay"],
            {"2026-11-12": 1, "2026-11-13": 1})
        self.assertEqual((r, a, c), saved)
        self.assertNotIn("official.example", str(delays))
        self.assertNotIn("published-same-day", str(report["effectiveCandidateStates"]))

    def test_time_zone_and_unreliable_publication_history_are_excluded(self):
        r, a, c = fixtures(
            row("paris-midnight", _record={
                "firstSeenAt": "2026-11-10T23:40:00+00:00"}),
            row("first-seen-later", _record={
                "firstSeenAt": "2026-11-15T10:00:00+00:00"}),
            row("legacy", _record={
                "firstSeenAt": "2026-11-10T10:00:00+00:00"}),
            row("invalid-timestamp", _record={
                "firstSeenAt": "not-a-timestamp"}),
        )
        for name, history_day, change in (
            ("paris-midnight", "2026-11-11",
             "Ajout après revue des preuves officielles"),
            ("first-seen-later", "2026-11-14",
             "Ajout après revue des preuves officielles"),
            ("legacy", "2026-11-11", "Ajout historique"),
            ("invalid-timestamp", "2026-11-14",
             "Ajout après revue des preuves officielles"),
        ):
            c["events"].append({
                "date": "2027-03-11",
                "officialUrl": "https://official.example/events/" + name,
                "history": [{"date": history_day, "change": change}],
            })
        report = f.build(r, a, c, dt.date(2026, 11, 15))
        self.assertEqual(report["effectiveCandidateStates"][
            "published_exact_url_date"], 4)
        metric = report["discoveryToFirstRecordedPublication"]
        self.assertEqual(metric["measuredDistinctEvents"], 1)
        self.assertEqual(metric["minDays"], 0)  # Paris local date is Nov 11
        self.assertEqual(metric["publishedBeforeRegistryFirstSeen"], 1)
        self.assertEqual(metric["excludedNonPublisherHistory"], 1)

    def test_collisions_are_diagnostic_only(self):
        r, a, c = fixtures(row("one"), row("two"))
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["discoveredRegistryRows"], 2)
        self.assertEqual(out["diagnosticIdentityCollisionGroups"], 1)
        self.assertEqual(out["diagnosticCollisionExcessRows"], 1)
        self.assertEqual(out["readyForIndependentRecheck"], 2)

    def test_fail_closed_on_unquarantined_or_corrupt_registry(self):
        r, a, c = fixtures(row("one", publicationAllowed=True))
        with self.assertRaises(ValueError):
            f.build(r, a, c, dt.date(2026, 11, 9))
        r["items"]["0"]["candidate"]["publicationAllowed"] = False
        r["items"]["0"]["candidate"] = "bad"
        with self.assertRaises(ValueError):
            f.build(r, a, c, dt.date(2026, 11, 9))

    def test_legacy_observations_never_make_row_stable(self):
        x = row("one", _record={"observations": 100})
        x.pop("stableObservations")
        x.pop("identitySignature")
        r, a, c = fixtures(x)
        out = f.build(r, a, c, dt.date(2026, 11, 9))
        self.assertEqual(out["legacyRowsWithoutStabilityProof"], 1)
        self.assertEqual(out["readyForIndependentRecheck"], 0)

    def test_seven_day_auto_approval_and_actual_public_snapshot(self):
        r, a, c = fixtures()
        a["approvals"] = [
            {"reviewDecision": "approved",
             "reviewedBy": "automated-official-recheck",
             "reviewedAt": "2026-11-09",
             "event": {"officialUrl": "https://venue.example/e1",
                       "date": "2027-03-11"}},
            {"reviewDecision": "approved",
             "reviewedBy": "independent-official-verifier",
             "reviewedAt": "2026-11-08",
             "event": {"officialUrl": "https://venue.example/e2",
                       "date": "2027-03-12"}},
            {"reviewDecision": "approved",
             "reviewedBy": "automated-official-recheck",
             "reviewedAt": "2026-11-01",
             "event": {"officialUrl": "https://venue.example/e3",
                       "date": "2027-03-13"}},
        ]
        c["events"] = [
            {"officialUrl": "https://venue.example/e1", "date": "2027-03-11",
             "history": [{"date": "2026-11-09", "change": "Ajout"}]},
            {"officialUrl": "https://venue.example/e2", "date": "2027-03-12",
             "history": [{"date": "2026-11-02", "change": "Ajout"}]},
        ]
        out = f.build(r, a, c, dt.date(2026, 11, 9))["lastSevenDaysInclusive"]
        self.assertEqual(out["start"], "2026-11-03")
        self.assertEqual(out["automaticallyApproved"], 1)
        self.assertEqual(out["automaticallyApprovedAndObservedPublished"], 1)
        self.assertEqual(out["publicEventsFirstRecordedInHistory"], 1)



if __name__ == "__main__":
    unittest.main()
