"""Private profile projection, with real admission schema and independent hints."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

import music_encyclopedia_active_profiles as view
from test_music_visual_library_view import fixtures, Q, M, DAY


def data():
    e, _, _, a = fixtures()
    e["artists"]["band"].update(name="Group", aliases=[])
    d = {"schema": "grossesondes.music.wikidata-cycle.v1",
         "publicationAllowed": False, "approvalsProposed": 0,
         "research": {"schema": "grossesondes.music.festival-wikidata-research.v1",
                      "publicationAllowed": False, "approvalsProposed": 0,
                      "festivalNames": {},
                      "wikidataCandidates": {Q: {"qid": Q, "publicationAllowed": False,
                          "identifierConflict": False, "musicbrainzIdHints": [M],
                          "lastObserved": DAY.isoformat(),
                          "websiteHints": ["https://band.example.org/"]}}}}
    return e, a, d


class ActiveProfileTests(unittest.TestCase):
    def test_same_cycle_offline_archive_refresh_is_atomic_and_preserves_local_memory(self):
        import festival_music_encyclopedia as seed
        import wikidata_music_cycle as cycle
        e, admissions, stale = data()
        e["asOf"] = DAY.isoformat()
        e["commonProfiles"] = view.build(e, admissions, stale, today=DAY)
        e["commonProfilesOutcome"] = "refreshed"
        e["visualLibrary"] = {"privateExample": "must survive"}
        e["artists"]["band"]["concertAdmissionNominations"] = [{"eventId": "retained"}]
        before = copy.deepcopy(e)
        archive = {"schema": 2, "knownFestivals": [
            r for r in json.loads((view.ROOT / "reviews/grossesondes-music-historical-editions.json")
                                  .read_text("utf-8"))["editions"] if r["slug"] == "bloodstock-open-air"]}
        now = dt.datetime.combine(DAY, dt.time(12), tzinfo=dt.timezone.utc)
        def collect(*args, **kwargs):
            self.fail("Offline refresh must not access the network")
        fresh = cycle.step(e, {"schema": 1, "festivals": []}, now, prior=None,
            build=lambda *args, **kwargs: seed.build(*args, archive=archive, **kwargs),
            collect=collect, allow_network=False, held_error=RuntimeError, page_error=ValueError)
        self.assertEqual(fresh["lastOutcome"], "offline_seed_refreshed")
        self.assertEqual(fresh["successfulPages"], 0)
        with tempfile.TemporaryDirectory() as folder:
            target, registry, state = (Path(folder) / p for p in ("encyclopedia.json", "admissions.json", "state.json"))
            for path, obj in ((target, e), (registry, admissions), (state, fresh)):
                path.write_text(json.dumps(obj), encoding="utf-8")
            updated = view.refresh_file(target, registry, state, today=DAY)
            self.assertEqual(json.loads(target.read_text("utf-8")), updated)
            self.assertEqual(updated["commonProfilesOutcome"], "refreshed")
            old_audit = e["commonProfiles"]["admissionAudit"]["counts"]
            new_audit = updated["commonProfiles"]["admissionAudit"]["counts"]
            self.assertEqual(new_audit["admittedReferences"] - old_audit["admittedReferences"], 881)
            self.assertEqual(new_audit["concertResearchEligibleReferences"], new_audit["admittedReferences"])
            self.assertFalse(updated["commonProfiles"]["admissionAudit"]["publicationAllowed"])
            self.assertEqual({k:v for k,v in updated.items() if k != "commonProfiles"},
                             {k:v for k,v in before.items() if k != "commonProfiles"})
            snapshot = target.read_bytes()
            state.write_text('{"schema":"invalid"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                view.refresh_file(target, registry, state, today=DAY)
            self.assertEqual(target.read_bytes(), snapshot)
            with self.assertRaises(ValueError):
                view.refresh_file(target, registry, state, today=DAY + dt.timedelta(days=1))
            self.assertEqual(target.read_bytes(), snapshot)

    def test_project_cc0_genres_and_exact_id_site_hint(self):
        args = data()
        before = copy.deepcopy(args)
        result = view.build(*args, today=DAY)
        p = result["internationalProfiles"][Q]
        self.assertEqual(p["wikidataGenres"], ["heavy metal"])
        self.assertEqual(p["websiteHints"], ["https://band.example.org/"])
        self.assertFalse(p["officialWebsiteAuthenticated"])
        self.assertFalse(p["eventPublicationAllowed"])
        self.assertEqual(result["counts"]["groupsWithWebsiteHints"], 1)
        self.assertTrue(view.navigation.lookup(result["nameIndex"], "Group")["requiresDisambiguation"])
        self.assertEqual(args, before)

    def test_mismatch_and_conflict_do_not_transfer_website(self):
        for changes in ({"identifierConflict":True}, {"musicbrainzIdHints":[]},
                        {"musicbrainzIdHints":[M,"other"]}, {"lastObserved":"2027-01-01"},
                        {"qid":"Q999"}, {"websiteHints":["http://band.example.org/"]}):
            e,a,d = data()
            d["research"]["wikidataCandidates"][Q].update(changes)
            self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"][Q]["websiteHints"], [])

    def test_revoke_removes_profile_and_future_admission_not_visible(self):
        e,a,d = data()
        a["admissions"]["artists"] = {}
        self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"], {})
        e,a,d = data()
        a["admissions"]["artists"][Q]["admittedAt"] = "2027-01-01"
        self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"], {})

    def test_origin_projection_requires_matching_current_group_and_unambiguous_claim(self):
        e,a,d = data()
        names = {"schema": "grossesondes.concert.wikidata-research.v1",
                 "publicationAllowed": False, "approvalsProposed": 0,
                 "logoBackfill": {"lastAttempt": DAY.isoformat(), "groups": {
                     Q: {"musicbrainzId": M, "observedOn": DAY.isoformat(),
                         "status": "no_logo", "commonsFilenames": [],
                         "countryOriginObservations": {"Q142": DAY.isoformat()}}}}}
        before = copy.deepcopy(names)
        result = view.build(e,a,d,today=DAY,names=names)
        self.assertEqual(result["counts"]["withCountryOriginHint"], 1)
        self.assertEqual(result["internationalProfiles"][Q]["countryOriginHint"]["countryWikidataId"], "Q142")
        self.assertEqual(result["admissionAudit"], view.build(e,a,d,today=DAY)["admissionAudit"])
        self.assertEqual(names, before)
        for changes in ({"musicbrainzId": "11111111-1111-4111-8111-111111111111"},
                        {"status": "identity_unconfirmed"},
                        {"countryOriginObservations": {"Q142": DAY.isoformat(), "Q30": DAY.isoformat()}},
                        {"countryOriginObservations": {"Q142": "2027-01-01"}}):
            modified = copy.deepcopy(names)
            modified["logoBackfill"]["groups"][Q].update(changes)
            self.assertNotIn("countryOriginHint", view.build(e,a,d,today=DAY,names=modified)["internationalProfiles"][Q])
        a["admissions"]["artists"] = {}
        self.assertEqual(view.build(e,a,d,today=DAY,names=names)["internationalProfiles"], {})

    def test_raw_logo_cycle_country_observation_roundtrips_to_private_profile(self):
        e,a,d = data()
        current = dt.date(2026,12,28)
        e["asOf"] = current.isoformat()
        def claim(prop, value, datatype, value_type):
            return {"rank": "normal", "mainsnak": {"property": prop, "snaktype": "value",
                    "datatype": datatype, "datavalue": {"type": value_type, "value": value}}}

        def item(prop, qid):
            return claim(prop, {"entity-type": "item", "id": qid},
                         "wikibase-item", "wikibase-entityid")

        raw = {"id": Q, "claims": {
            "P434": [claim("P434", M, "external-id", "string")],
            "P31": [item("P31", "Q215380")],
            "P495": [item("P495", "Q142")],
            "P154": [claim("P154", "Group logo.svg", "commonsMedia", "string")]}}
        names = {"schema": "grossesondes.concert.wikidata-research.v1",
                 "publicationAllowed": False, "approvalsProposed": 0}
        stored = view.backfill.apply(names, a["admissions"], [Q], {Q: raw}, today=current)
        restored = json.loads(json.dumps(stored))
        result = view.build(e,a,d,today=current,names=restored)
        self.assertEqual(result["counts"]["withCountryOriginHint"], 1)
        self.assertEqual(result["internationalProfiles"][Q]["countryOriginHint"]["countryWikidataId"], "Q142")
        self.assertEqual(result["counts"]["withCountryOriginLabel"], 1)
        self.assertEqual(result["internationalProfiles"][Q]["countryOriginResolved"]["countryIsoAlpha3"], "FRA")
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertEqual(restored["logoBackfill"]["groups"][Q]["commonsFilenames"], ["Group logo.svg"])

    def test_country_label_projection_keeps_raw_evidence_and_admission_audit(self):
        e,a,d = data()
        current = dt.date(2026,12,28)
        e["asOf"] = current.isoformat()
        names = {"schema": "grossesondes.concert.wikidata-research.v1",
                 "publicationAllowed": False, "approvalsProposed": 0,
                 "logoBackfill": {"lastAttempt": DAY.isoformat(), "groups": {
                     Q: {"musicbrainzId": M, "observedOn": DAY.isoformat(),
                         "status": "no_logo", "commonsFilenames": [],
                         "countryOriginObservations": {"Q142": DAY.isoformat()}}}}}
        before = copy.deepcopy(names)
        result = view.build(e,a,d,today=current,names=names)
        profile = result["internationalProfiles"][Q]
        self.assertEqual(result["counts"]["withCountryOriginHint"], 1)
        self.assertEqual(result["counts"]["withCountryOriginLabel"], 1)
        self.assertEqual(result["counts"]["withUnresolvedCountryOriginHint"], 0)
        self.assertEqual(profile["countryOriginResolved"]["countryIsoAlpha3"], "FRA")
        self.assertEqual(profile["countryOriginResolved"]["countryLabelFr"], "France")
        self.assertEqual(profile["countryOriginResolved"]["observedOn"], DAY.isoformat())
        self.assertEqual(profile["countryOriginResolved"]["originEvidenceStatus"], "wikidata_claim_only")
        self.assertEqual(result["admissionAudit"], view.build(e,a,d,today=current)["admissionAudit"])
        self.assertFalse(profile["eventPublicationAllowed"])
        self.assertEqual(names, before)
        row = names["logoBackfill"]["groups"][Q]
        row["countryOriginObservations"] = {"Q15180": DAY.isoformat()}
        result = view.build(e,a,d,today=current,names=names)
        self.assertEqual(result["counts"]["withCountryOriginHint"], 1)
        self.assertEqual(result["counts"]["withCountryOriginLabel"], 0)
        self.assertEqual(result["counts"]["withUnresolvedCountryOriginHint"], 1)
        self.assertNotIn("countryOriginResolved", result["internationalProfiles"][Q])
        row["countryOriginObservations"] = {"Q142": DAY.isoformat(), "Q30": DAY.isoformat()}
        self.assertNotIn("countryOriginResolved", view.build(e,a,d,today=current,names=names)["internationalProfiles"][Q])
        row["countryOriginObservations"] = {"Q142": DAY.isoformat()}
        e["asOf"] = DAY.isoformat()
        self.assertNotIn("countryOriginResolved", view.build(e,a,d,today=DAY,names=names)["internationalProfiles"][Q])

    def test_legacy_genres_do_not_claim_cc0_provenance(self):
        e,a,d = data()
        p = a["admissions"]["artists"][Q]
        for field in ("genreEvidenceBySource", "genreEvidenceLicenses", "genreConfidence", "commercialReuseCleared"):
            p.pop(field,None)
        self.assertEqual(view.build(e,a,d,today=DAY)["internationalProfiles"][Q]["wikidataGenres"], [])


if __name__ == "__main__":
    unittest.main()
