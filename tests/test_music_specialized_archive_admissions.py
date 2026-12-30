"""Reviewed historical lineups confer musical membership, not event authority."""
import copy
import datetime as dt
import unittest

from automation.concerts import festival_music_encyclopedia as seed
from automation.concerts import music_editorial_profiles as editorial
from automation.concerts import music_specialized_archive_admissions as registry
from test_music_editorial_profiles import archive, ENC, FEST, read
from automation.concerts.music_admission_authority import build, navigation

DAY = dt.date(2026, 12, 30)


def reviewed_rows():
    return [row for row in read("reviews/grossesondes-music-historical-editions.json")["editions"]
            if row["slug"] == "bloodstock-open-air"]


def active():
    return {"schema": "grossesondes.music.international-admissions.v1",
            "eventPublicationAllowed": False, "artists": {},
            "revokedWikidataIds": [], "revokedMusicBrainzIds": []}


class SpecializedArchiveAdmissions(unittest.TestCase):
    def test_committed_editions_and_end_to_end_admission(self):
        rows = reviewed_rows()
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(len(row["lineup"]) for row in rows), 1139)
        expected = {seed.stable_name_key(name) for row in rows for name in row["lineup"]}
        self.assertEqual(len(expected), 881)
        a = archive()
        before = editorial.membership(a, DAY)
        a["knownFestivals"].extend(rows)
        report = seed.build(ENC, FEST, DAY, archive=a)
        members = editorial.membership(a, DAY)
        self.assertEqual(set(members), set(before) | expected)
        self.assertEqual(len(set(members) - set(before)), 610)
        self.assertEqual(len(members), 2496)
        self.assertEqual({key for key, row in members.items()
                          if "bloodstock-open-air" in row["membership"].get("festivals", [])}, expected)
        projection = build(ENC, report, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], len(members))
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], len(members))
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        new_key = sorted(expected - set(before))[0]
        row = report["festivalNames"][new_key]
        result = navigation.lookup(projection["nameIndex"], row["observedNames"][0])
        self.assertEqual(result["references"], [{"source": "festival_name", "reference": new_key}])
        self.assertFalse(result["identityResolved"])
        self.assertFalse(result["eventPublicationAllowed"])
        self.assertTrue(row["futureConcertResearchEnabled"])
        for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
            self.assertFalse(row[flag])
        offline = seed.build(ENC, FEST, DAY, prior=report)
        self.assertEqual(offline["festivalNames"][new_key]["universeMembership"],
                         row["universeMembership"])

    def test_same_slug_and_domain_do_not_authorize_unreviewed_or_changed_rows(self):
        row = reviewed_rows()[0]
        for change in ({"lineup": ["Not in reviewed lineup"]},
                       {"corroboratingSource": "https://example.org/fake"},
                       {"source": "https://bloodstock.uk.com/unreviewed"},
                       {"startDate": "2021-01-01", "endDate": "2021-01-02"},
                       {"cancelled": True}):
            with self.subTest(change=change):
                a = {"schema": 2, "knownFestivals": [dict(row, **change)]}
                self.assertEqual(editorial.membership(a, DAY), {})
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [row]},
                                             dt.date(2010, 1, 1)), {})
        ordinary = dict(row, slug="unrelated-generalist-festival")
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [ordinary]}, DAY), {})

    def test_projection_refuses_nonreviewed_provenance(self):
        a = {"schema": 2, "knownFestivals": reviewed_rows()}
        report = seed.build(ENC, FEST, DAY, archive=a)
        key = seed.stable_name_key(reviewed_rows()[0]["lineup"][0])
        row = report["festivalNames"][key]
        for obs in row["archiveObservations"]:
            self.assertTrue(registry.reviewed_observation(obs))
        invalid = copy.deepcopy(report)
        for obs in invalid["festivalNames"][key]["archiveObservations"]:
            obs["source"] = "https://bloodstock.uk.com/fabricated"
        projection = build(ENC, invalid, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        match = navigation.lookup(projection["nameIndex"], row["observedNames"][0])
        self.assertEqual(match["references"], [])
        self.assertEqual(projection["counts"]["admittedReferences"], 880)

    def test_artifact_admission_requires_exact_reviewed_input_and_keeps_music_scope(self):
        from automation.concerts import (
            music_obscene_extreme_historical_nominations as obscene,
            music_party_san_historical_nominations as party,
            music_maryland_deathfest_historical_nominations as maryland,
        )
        sources = (
            (obscene, "reviews/grossesondes-music-obscene-extreme-1999-2026-research.json", 943, 813),
            (party, "reviews/grossesondes-music-party-san-1998-2026-research.json", 683, 357),
            (maryland, "reviews/grossesondes-music-maryland-deathfest-2003-2026-cc-by-sa.json", 861, 474),
        )
        a = archive()
        a["knownFestivals"].extend(reviewed_rows())
        before = editorial.membership(a, DAY)
        self.assertEqual(len(before), 2496)
        for module, path, count, gain in sources:
            raw = read(path)
            a[module.FIELD] = raw
            editions = module.review_artifact(raw)
            labels = {seed.stable_name_key(name) for row in editions for name in row["lineup"]}
            self.assertEqual(len(labels), count)
            members = editorial.membership(a, DAY)
            self.assertEqual(set(members), set(before) | labels)
            self.assertEqual(len(set(members) - set(before)), gain)
            self.assertTrue(all(registry.reviewed_observation({
                "slug": row["slug"], "startDate": row["startDate"], "endDate": row["endDate"],
                "source": row["source"], "performanceVerified": False}) for row in editions))
            # The exact source dates alone are not authorization for a generic row.
            fake = dict(editions[0], lineup=["Injected artist"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [fake]}, DAY), {})
            modified = copy.deepcopy(raw)
            modified["editions"][0]["lineup"].append("Injected artist")
            with self.assertRaises(ValueError):
                editorial.membership({"schema": 2, "knownFestivals": [], module.FIELD: modified}, DAY)
            before = members
        report = seed.build(ENC, FEST, DAY, archive=a)
        projection = build(ENC, report, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], 4140)
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], 4140)
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        self.assertNotIn("Injected artist", {v["name"] for v in before.values()})
        for label in ("Gride", "Ferox", "Devourment"):
            key = seed.stable_name_key(label)
            row = report["festivalNames"][key]
            self.assertTrue(row["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(row[flag])
            self.assertFalse(navigation.lookup(projection["nameIndex"], label)["eventPublicationAllowed"])
        # The existing editorial manual facts must remain untouched.
        old = seed.build(ENC, FEST, DAY, archive=archive())
        for key, row in old["festivalNames"].items():
            if "manualProfile" in row:
                self.assertEqual(report["festivalNames"][key]["manualProfile"], row["manualProfile"])

    def test_graspop_official_corroboration_only_admits_reviewed_intersection(self):
        from automation.concerts import music_graspop_historical_nominations as graspop
        from automation.concerts import (
            music_obscene_extreme_historical_nominations as obscene,
            music_party_san_historical_nominations as party,
            music_maryland_deathfest_historical_nominations as maryland,
        )
        raw = read("reviews/grossesondes-music-graspop-1996-2025-cc-by-sa.json")
        original = {r["startDate"]: r for r in graspop.review_artifact(raw)}
        rows = [r for r in read("reviews/grossesondes-music-historical-editions.json")["editions"]
                if r["slug"] == "graspop-metal-meeting"]
        self.assertEqual(len(rows), 24)
        self.assertEqual(sum(len(r["lineup"]) for r in rows), 1538)
        labels = {seed.stable_name_key(n) for row in rows for n in row["lineup"]}
        self.assertEqual(len(labels), 819)
        for row in rows:
            self.assertEqual(row["source"], "https://www.graspop.be/en/history/" + row["startDate"][:4])
            self.assertEqual(row["corroboratingSource"], graspop.SOURCE)
            previous = original[row["startDate"]]
            self.assertEqual(previous["endDate"], row["endDate"])
            self.assertTrue(set(row["lineup"]) <= set(previous["lineup"]))
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [],
                                               graspop.FIELD: raw}, DAY), {})
        a = archive()
        a["knownFestivals"].extend(reviewed_rows())
        for module, path in (
            (obscene, "reviews/grossesondes-music-obscene-extreme-1999-2026-research.json"),
            (party, "reviews/grossesondes-music-party-san-1998-2026-research.json"),
            (maryland, "reviews/grossesondes-music-maryland-deathfest-2003-2026-cc-by-sa.json"),
        ):
            a[module.FIELD] = read(path)
        a[graspop.FIELD] = raw
        before = editorial.membership(a, DAY)
        self.assertEqual(len(before), 4140)
        a["knownFestivals"].extend(rows)
        members = editorial.membership(a, DAY)
        self.assertEqual(set(members), set(before) | labels)
        self.assertEqual(len(set(members) - set(before)), 250)
        report = seed.build(ENC, FEST, DAY, archive=a)
        projection = build(ENC, report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], 4390)
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], 4390)
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        altered = dict(rows[0], lineup=["Injected artist"])
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [altered]}, DAY), {})

    def test_summer_breeze_dated_gallery_intersection_only(self):
        from automation.concerts import (
            music_summer_breeze_historical_nominations as summer,
            music_obscene_extreme_historical_nominations as obscene,
            music_party_san_historical_nominations as party,
            music_maryland_deathfest_historical_nominations as maryland,
        )
        raw = read("reviews/grossesondes-music-summer-breeze-1997-2026-cc-by-sa.json")
        original = {r["startDate"]: r for r in summer.review_artifact(raw)}
        editions = read("reviews/grossesondes-music-historical-editions.json")["editions"]
        rows = [r for r in editions if r["slug"] == "summer-breeze" and r["startDate"] >= "2019"]
        self.assertEqual(len(rows), 6)
        self.assertEqual([len(r["lineup"]) for r in rows], [96, 89, 112, 42, 61, 112])
        labels = {seed.stable_name_key(n) for row in rows for n in row["lineup"]}
        self.assertEqual(len(labels), 412)
        for row in rows:
            self.assertEqual(row["source"], "https://www.summer-breeze.de/en/bilder/festival/summer-breeze-" + row["startDate"][:4] + "/")
            self.assertEqual(row["corroboratingSource"], summer.SOURCE)
            self.assertEqual(row["endDate"], original[row["startDate"]]["endDate"])
            self.assertTrue(set(row["lineup"]) <= set(original[row["startDate"]]["lineup"]))
        self.assertNotIn(seed.stable_name_key("Rodscha aus Kambodscha und Tom Palme"), labels)
        self.assertNotIn(seed.stable_name_key("Bembers"), labels)
        self.assertIn(seed.stable_name_key("Party Cannon"), labels)
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [],
                                               summer.FIELD: raw}, DAY), {})
        a = archive()
        a["knownFestivals"].extend(r for r in editions if r["slug"] in
                                   {"bloodstock-open-air", "graspop-metal-meeting"})
        for module, path in (
            (obscene, "reviews/grossesondes-music-obscene-extreme-1999-2026-research.json"),
            (party, "reviews/grossesondes-music-party-san-1998-2026-research.json"),
            (maryland, "reviews/grossesondes-music-maryland-deathfest-2003-2026-cc-by-sa.json"),
        ):
            a[module.FIELD] = read(path)
        a[summer.FIELD] = raw
        before = editorial.membership(a, DAY)
        self.assertEqual(len(before), 4390)
        a["knownFestivals"].extend(rows)
        members = editorial.membership(a, DAY)
        self.assertEqual(set(members), set(before) | labels)
        self.assertEqual(len(set(members) - set(before)), 137)
        report = seed.build(ENC, FEST, DAY, archive=a)
        projection = build(ENC, report, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], 4527)
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], 4527)
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        key = sorted(labels - set(before))[0]
        self.assertTrue(report["festivalNames"][key]["futureConcertResearchEnabled"])
        self.assertFalse(report["festivalNames"][key]["concertVerified"])
        self.assertFalse(report["festivalNames"][key]["publicationAllowed"])
        for change in ({"lineup": ["Injected artist"]}, {"corroboratingSource": "https://invalid.example/"}, {"cancelled": True}):
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(rows[0], **change)]}, DAY), {})

    def test_wacken_running_orders_reuse_frozen_research_without_blanket_admission(self):
        from automation.concerts import (
            music_wacken_historical_nominations as wacken,
            music_obscene_extreme_historical_nominations as obscene,
            music_party_san_historical_nominations as party,
            music_maryland_deathfest_historical_nominations as maryland,
        )
        historical = read("reviews/grossesondes-music-wacken-1990-2019-cc-by-sa.json")
        raw = read("reviews/grossesondes-music-wacken-2022-2026-cc-by-sa.json")
        original = {r["startDate"]: r for r in wacken.review_recent_artifact(raw)}
        editions = read("reviews/grossesondes-music-historical-editions.json")["editions"]
        rows = [r for r in editions if r["slug"] == "wacken-open-air" and r["startDate"] >= "2022" and r["source"] in {
            "https://www.wacken.com/fileadmin/user_upload/pdf/WOA22_RunningOrder_SW.pdf",
            "https://www.wacken.com/fileadmin/user_upload/pdf/woa_24_running-order_print_A3_240726.pdf"}]
        self.assertEqual([len(r["lineup"]) for r in rows], [94, 127])
        labels = {seed.stable_name_key(n) for row in rows for n in row["lineup"]}
        self.assertEqual(len(labels), 217)
        # Keep the previously reviewed 2024 references intact.
        prior_2024 = ['Accept', 'The Amity Affliction', 'Amon Amarth', 'Ankor', 'Architects', 'Armored Saint', 'Axel Rudi Pell', 'Beast in Black', 'Betontod', 'Blind Guardian', 'Blues Pills', 'Bury Tomorrow', 'Butcher Babies', 'Cradle of Filth', 'Crystal Viper', 'The Darkness', 'DragonForce', 'Emil Bulls', 'Feuerschwanz', 'Fiddler’s Green', 'Flogging Molly', 'Girlschool', 'KK’s Priest', 'Korn', 'Knorkator', 'Motionless in White', 'Oomph!', 'Pain', 'Red Fang', 'Sonata Arctica', 'Spiritbox', 'Suzi Quatro', 'The Sweet', 'Testament', 'The Warning', 'Uli Jon Roth', 'Whitechapel', 'Zebrahead']
        self.assertTrue(set(prior_2024) <= set(rows[1]["lineup"]))
        for row, source in zip(rows, (
            "https://www.wacken.com/fileadmin/user_upload/pdf/WOA22_RunningOrder_SW.pdf",
            "https://www.wacken.com/fileadmin/user_upload/pdf/woa_24_running-order_print_A3_240726.pdf",
        )):
            self.assertEqual(row["source"], source)
            self.assertEqual(row["corroboratingSource"], wacken.SOURCE)
            self.assertEqual(row["endDate"], original[row["startDate"]]["endDate"])
            self.assertTrue(set(row["lineup"]) <= set(original[row["startDate"]]["lineup"]))
        self.assertNotIn(seed.stable_name_key("Limp Bizkit"), labels)
        self.assertNotIn(seed.stable_name_key("Wacken Firefighters"), labels)
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [],
            wacken.FIELD: historical, wacken.RECENT_FIELD: raw}, DAY), {})
        a = archive()
        a["knownFestivals"].extend(r for r in editions if r["slug"] in
                                   {"bloodstock-open-air", "graspop-metal-meeting", "summer-breeze"}
                                   and not (r["slug"] == "summer-breeze" and r["startDate"] < "2019"))
        for module, path in (
            (obscene, "reviews/grossesondes-music-obscene-extreme-1999-2026-research.json"),
            (party, "reviews/grossesondes-music-party-san-1998-2026-research.json"),
            (maryland, "reviews/grossesondes-music-maryland-deathfest-2003-2026-cc-by-sa.json"),
        ):
            a[module.FIELD] = read(path)
        a[wacken.FIELD], a[wacken.RECENT_FIELD] = historical, raw
        before = editorial.membership(a, DAY)
        self.assertEqual(len(before), 4527)
        a["knownFestivals"].extend(rows)
        members = editorial.membership(a, DAY)
        self.assertEqual(set(members), set(before) | labels)
        self.assertEqual(len(set(members) - set(before)), 79)
        report = seed.build(ENC, FEST, DAY, archive=a)
        projection = build(ENC, report, active(), today=DAY,
                           revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection["counts"]["admittedReferences"], 4606)
        self.assertEqual(projection["counts"]["concertResearchEligibleReferences"], 4606)
        self.assertFalse(projection["publicationAllowed"])
        self.assertEqual(projection["approvalsProposed"], 0)
        key = seed.stable_name_key("Voice of Baceprot")
        self.assertTrue(report["festivalNames"][key]["futureConcertResearchEnabled"])
        self.assertFalse(report["festivalNames"][key]["identityAuthenticated"])
        self.assertFalse(report["festivalNames"][key]["concertVerified"])
        self.assertFalse(report["festivalNames"][key]["publicationAllowed"])
        self.assertFalse(navigation.lookup(projection["nameIndex"], "Voice of Baceprot")["eventPublicationAllowed"])
        for change in ({"lineup": ["Injected artist"]},
                       {"corroboratingSource": "https://invalid.example/"}, {"cancelled": True}):
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(rows[0], **change)]}, DAY), {})

        # 2019 is an independent bounded review of the original frozen archive.
        older = [r for r in editions if r["slug"] == "wacken-open-air"
                 and r["startDate"] < "2020" and r["source"] ==
                 "https://www.wacken.com/fileadmin/user_upload/pdf/WOA2019-RunningOrder-Tage-20190724.pdf"]
        self.assertEqual(len(older), 1)
        row = older[0]
        self.assertEqual(row["source"], "https://www.wacken.com/fileadmin/user_upload/pdf/WOA2019-RunningOrder-Tage-20190724.pdf")
        self.assertEqual(row["corroboratingSource"], wacken.SOURCE)
        old = wacken.review_artifact(historical)[-1]
        self.assertEqual((row["startDate"], row["endDate"]),
                         (old["startDate"], old["endDate"]))
        self.assertEqual(len(row["lineup"]), 109)
        self.assertTrue(set(row["lineup"]) <= set(old["lineup"]))
        self.assertNotIn("Burning Witches", row["lineup"])  # scheduled on 31 July, outside the pinned dates
        self.assertNotIn("Karaoke Till Death", row["lineup"])
        self.assertNotIn("Body Count feat. Ice-T", row["lineup"])
        a["knownFestivals"].append(row)
        fresh = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for n in row["lineup"]}
        self.assertEqual(set(fresh), set(members) | expected)
        self.assertEqual(len(set(fresh) - set(members)), 33)
        refreshed = seed.build(ENC, FEST, DAY, prior=report, archive=a)
        latest = build(ENC, refreshed, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(latest["counts"]["admittedReferences"], 4639)
        self.assertEqual(latest["counts"]["concertResearchEligibleReferences"], 4639)
        self.assertFalse(latest["publicationAllowed"])
        self.assertEqual(latest["approvalsProposed"], 0)
        candidate = refreshed["festivalNames"][seed.stable_name_key("Doch Chkae")]
        self.assertTrue(candidate["futureConcertResearchEnabled"])
        for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
            self.assertFalse(candidate[flag])
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
            [dict(row, lineup=["Injected artist"])]}, DAY), {})

        # Brutal Assault uses the independently corroborated musical lineup only.
        from automation.concerts import music_brutal_assault_historical_nominations as brutal
        raw_brutal = read("reviews/grossesondes-music-brutal-assault-1996-2025-cc-by-sa.json")
        source_rows = {r["startDate"]: r for r in brutal.review_artifact(raw_brutal)}
        reviewed = [r for r in editions if r["slug"] == "brutal-assault" and r["startDate"] == "2023-08-09"]
        self.assertEqual(len(reviewed), 1)
        row = reviewed[0]
        self.assertEqual(row["source"], "https://brutalassault.cz/en/a/416/kal-stage-has-line-up-brutal-is-complete")
        self.assertEqual(row["corroboratingSource"], brutal.SOURCE)
        self.assertEqual(row["endDate"], source_rows[row["startDate"]]["endDate"])
        self.assertEqual(len(row["lineup"]), 117)
        self.assertTrue(set(row["lineup"]) <= set(source_rows[row["startDate"]]["lineup"]))
        self.assertNotIn("Kollaps", row["lineup"])
        self.assertNotIn("Bad Groupy", row["lineup"])
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [],
            brutal.FIELD: raw_brutal}, DAY), {})
        a[brutal.FIELD] = raw_brutal
        a["knownFestivals"].append(row)
        final_members = editorial.membership(a, DAY)
        self.assertEqual(len(set(final_members) - set(fresh)), 14)
        final_report = seed.build(ENC, FEST, DAY, prior=refreshed, archive=a)
        final_projection = build(ENC, final_report, active(), today=DAY,
                                 revoked_events=set(), revoked_artists=set())
        self.assertEqual(final_projection["counts"]["admittedReferences"], 4653)
        self.assertEqual(final_projection["counts"]["concertResearchEligibleReferences"], 4653)
        self.assertFalse(final_projection["publicationAllowed"])
        self.assertEqual(final_projection["approvalsProposed"], 0)


        # Older Summer Breeze retrospectives: independently bounded musical admission.
        from automation.concerts import music_summer_breeze_historical_nominations as summer
        raw_summer = read("reviews/grossesondes-music-summer-breeze-1997-2026-cc-by-sa.json")
        source_summer = {r["startDate"]: r for r in summer.review_artifact(raw_summer)}
        older_summer = [r for r in editions if r["slug"] == "summer-breeze" and "2016" <= r["startDate"] < "2019"]
        self.assertEqual([len(r["lineup"]) for r in older_summer], [113, 114, 115])
        for r in older_summer:
            self.assertEqual(r["corroboratingSource"], summer.SOURCE)
            self.assertEqual(r["endDate"], source_summer[r["startDate"]]["endDate"])
            self.assertTrue(set(r["lineup"]) <= set(source_summer[r["startDate"]]["lineup"]))
            self.assertNotIn("Bembers", r["lineup"])
            self.assertNotIn("Randale", r["lineup"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=["Injected artist"])]}, DAY), {})
        a[summer.FIELD] = raw_summer
        a["knownFestivals"].extend(older_summer)
        more = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in older_summer for n in row["lineup"]}
        self.assertEqual(set(more), set(final_members) | expected)
        self.assertEqual(len(expected), 325)
        self.assertEqual(len(set(more) - set(final_members)), 68)
        self.assertEqual(len(more), 4721)
        new_report = seed.build(ENC, FEST, DAY, prior=final_report, archive=a)
        new_projection = build(ENC, new_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(new_projection["counts"]["admittedReferences"], len(more))
        self.assertEqual(new_projection["counts"]["concertResearchEligibleReferences"], len(more))
        self.assertFalse(new_projection["publicationAllowed"])
        self.assertEqual(new_projection["approvalsProposed"], 0)
        new_key = sorted(set(more) - set(final_members))[0]
        self.assertTrue(new_report["festivalNames"][new_key]["futureConcertResearchEnabled"])
        for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
            self.assertFalse(new_report["festivalNames"][new_key][flag])
        self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
            [dict(row, lineup=["Injected artist"])]}, DAY), {})

        # Earlier organizer retrospectives (2014–2015) preserve the combined corpus.
        earliest_summer = [r for r in editions if r["slug"] == "summer-breeze" and "2014" <= r["startDate"] < "2016"]
        self.assertEqual([len(r["lineup"]) for r in earliest_summer], [63, 109])
        for r in earliest_summer:
            self.assertEqual(r["source"], "https://www.summer-breeze.de/en/rueckblick/summer-breeze-" + r["startDate"][:4] + "/")
            self.assertEqual(r["corroboratingSource"], summer.SOURCE)
            self.assertEqual(r["endDate"], source_summer[r["startDate"]]["endDate"])
            self.assertTrue(set(r["lineup"]) <= set(source_summer[r["startDate"]]["lineup"]))
            self.assertNotIn("Blasmusik Illenschwang", r["lineup"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=["Injected artist"])]}, DAY), {})
        a["knownFestivals"].extend(earliest_summer)
        last = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in earliest_summer for n in row["lineup"]}
        self.assertEqual(set(last), set(more) | expected)
        self.assertEqual(len(expected), 172)
        self.assertEqual(len(set(last) - set(more)), 33)
        self.assertEqual(len(last), 4754)
        last_report = seed.build(ENC, FEST, DAY, prior=new_report, archive=a)
        last_projection = build(ENC, last_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(last_projection["counts"]["admittedReferences"], len(last))
        self.assertEqual(last_projection["counts"]["concertResearchEligibleReferences"], len(last))
        self.assertFalse(last_projection["publicationAllowed"])
        self.assertEqual(last_projection["approvalsProposed"], 0)

        # Dated organizer galleries (2011–2013), with no label-only scope shortcut.
        gallery_summer = [r for r in editions if r["slug"] == "summer-breeze" and "2011" <= r["startDate"] < "2014"]
        self.assertEqual([len(r["lineup"]) for r in gallery_summer], [92, 90, 78])
        for r in gallery_summer:
            self.assertEqual(r["source"], "https://www.summer-breeze.de/en/bilder/festival/summer-breeze-" + r["startDate"][:4] + "/")
            self.assertEqual(r["corroboratingSource"], summer.SOURCE)
            self.assertEqual(r["endDate"], source_summer[r["startDate"]]["endDate"])
            self.assertTrue(set(r["lineup"]) <= set(source_summer[r["startDate"]]["lineup"]))
            self.assertNotIn("Blasmusik Illenschwang", r["lineup"])
            self.assertNotIn("Bembers", r["lineup"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=["Injected artist"])]}, DAY), {})
        a["knownFestivals"].extend(gallery_summer)
        expanded = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in gallery_summer for n in row["lineup"]}
        self.assertEqual(set(expanded), set(last) | expected)
        self.assertEqual(len(expected), 249)
        self.assertEqual(len(set(expanded) - set(last)), 46)
        self.assertEqual(len(expanded), 4800)
        expanded_report = seed.build(ENC, FEST, DAY, prior=last_report, archive=a)
        expanded_projection = build(ENC, expanded_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(expanded_projection["counts"]["admittedReferences"], len(expanded))
        self.assertEqual(expanded_projection["counts"]["concertResearchEligibleReferences"], len(expanded))
        self.assertFalse(expanded_projection["publicationAllowed"])
        self.assertEqual(expanded_projection["approvalsProposed"], 0)

        # Dated organizer galleries (2006–2010), using pinned row digests.
        early_gallery = [r for r in editions if r["slug"] == "summer-breeze" and "2006" <= r["startDate"] < "2011"]
        self.assertEqual([len(r["lineup"]) for r in early_gallery], [47, 62, 82, 86, 93])
        for r in early_gallery:
            self.assertEqual(r["source"], "https://www.summer-breeze.de/en/bilder/festival/summer-breeze-" + r["startDate"][:4] + "/")
            self.assertEqual(r["corroboratingSource"], summer.SOURCE)
            self.assertEqual(r["endDate"], source_summer[r["startDate"]]["endDate"])
            self.assertTrue(set(r["lineup"]) <= set(source_summer[r["startDate"]]["lineup"]))
            self.assertNotIn("Blasmusik Illenschwang", r["lineup"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=["Injected artist"])]}, DAY), {})
        a["knownFestivals"].extend(early_gallery)
        extended = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in early_gallery for n in row["lineup"]}
        self.assertEqual(set(extended), set(expanded) | expected)
        self.assertEqual(len(expected), 310)
        self.assertEqual(len(set(extended) - set(expanded)), 87)
        self.assertEqual(len(extended), 4887)
        extended_report = seed.build(ENC, FEST, DAY, prior=expanded_report, archive=a)
        extended_projection = build(ENC, extended_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(extended_projection["counts"]["admittedReferences"], len(extended))
        self.assertEqual(extended_projection["counts"]["concertResearchEligibleReferences"], len(extended))
        self.assertFalse(extended_projection["publicationAllowed"])
        self.assertEqual(extended_projection["approvalsProposed"], 0)

        # Oldest available gallery editions; no uncorroborated 1997 admission.
        oldest_gallery = [r for r in editions if r["slug"] == "summer-breeze" and r["startDate"] < "2006"]
        self.assertEqual([r["startDate"][:4] for r in oldest_gallery],
                         ["1999", "2000", "2001", "2002", "2003", "2004", "2005"])
        self.assertEqual([len(r["lineup"]) for r in oldest_gallery], [10, 34, 38, 60, 44, 46, 50])
        for r in oldest_gallery:
            self.assertEqual(r["source"], "https://www.summer-breeze.de/en/bilder/festival/summer-breeze-" + r["startDate"][:4] + "/")
            self.assertEqual(r["corroboratingSource"], summer.SOURCE)
            self.assertEqual(r["endDate"], source_summer[r["startDate"]]["endDate"])
            self.assertTrue(set(r["lineup"]) <= set(source_summer[r["startDate"]]["lineup"]))
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=r["lineup"] + ["Injected artist"])]}, DAY), {})
        a["knownFestivals"].extend(oldest_gallery)
        oldest_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in oldest_gallery for n in row["lineup"]}
        self.assertEqual(set(oldest_members), set(extended) | expected)
        self.assertEqual(len(expected), 211)
        self.assertEqual(len(set(oldest_members) - set(extended)), 89)
        self.assertEqual(len(oldest_members), 4976)
        oldest_report = seed.build(ENC, FEST, DAY, prior=extended_report, archive=a)
        oldest_projection = build(ENC, oldest_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(oldest_projection["counts"]["admittedReferences"], len(oldest_members))
        self.assertEqual(oldest_projection["counts"]["concertResearchEligibleReferences"], len(oldest_members))
        self.assertFalse(oldest_projection["publicationAllowed"])
        self.assertEqual(oldest_projection["approvalsProposed"], 0)

        # Dated organizer posters: separate, restricted evidence from both pinned datasets.
        posters = [r for r in editions if r["slug"] == "wacken-open-air"
                   and r["source"].startswith("https://www.wacken.com/fileadmin/_processed_/")]
        self.assertEqual([r["startDate"][:4] for r in posters], ['1991', '1993', '1994', '1996', '1997', '1998', '1999', '2001', '2002', '2003', '2004', '2005', '2006', '2007', '2008', '2009', '2012', '2013', '2014', '2015', '2016', '2017', '2018', '2023', '2025'])
        self.assertEqual([len(r["lineup"]) for r in posters], [5, 11, 11, 12, 22, 36, 55, 17, 17, 35, 32, 36, 32, 43, 36, 37, 36, 33, 33, 33, 36, 35, 40, 27, 32])
        pinned = {r["startDate"]: r for r in wacken.review_artifact(historical)}
        pinned.update(original)
        for r in posters:
            self.assertEqual(r["corroboratingSource"], wacken.SOURCE)
            self.assertIn("csm_woa_" + r["startDate"][:4] + "_", r["source"])
            self.assertEqual(r["endDate"], pinned[r["startDate"]]["endDate"])
            self.assertTrue(set(r["lineup"]) <= set(pinned[r["startDate"]]["lineup"]))
            self.assertFalse(r["performanceVerified"])
            self.assertNotIn("Wacken Firefighters", r["lineup"])
            self.assertNotIn("Karaoke Till Death", r["lineup"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=r["lineup"] + ["Injected artist"])]}, DAY), {})
        a["knownFestivals"].extend(posters)
        poster_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in posters for n in row["lineup"]}
        self.assertEqual(set(poster_members), set(oldest_members) | expected)
        self.assertEqual(len(expected), 395)
        self.assertEqual(len(set(poster_members) - set(oldest_members)), 79)
        self.assertEqual(len(poster_members), 5055)
        poster_report = seed.build(ENC, FEST, DAY, prior=oldest_report, archive=a)
        poster_projection = build(ENC, poster_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(poster_projection["counts"]["admittedReferences"], len(poster_members))
        self.assertEqual(poster_projection["counts"]["concertResearchEligibleReferences"], len(poster_members))
        self.assertFalse(poster_projection["publicationAllowed"])
        self.assertEqual(poster_projection["approvalsProposed"], 0)
        for key in set(poster_members) - set(oldest_members):
            candidate = poster_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])

        # Dated Brutal Assault programs; 2022 fixes source dates without changing the research artifact.
        programs = [r for r in editions if r["slug"] == "brutal-assault"
                    and r["startDate"] >= "2017" and r["startDate"] != "2023-08-09"]
        self.assertEqual([r["startDate"][:4] for r in programs],
                         ["2017", "2018", "2019", "2022", "2024", "2025"])
        self.assertEqual([len(r["lineup"]) for r in programs], [78, 100, 14, 122, 112, 104])
        raw_years = {r["startDate"][:4]: r for r in source_rows.values()}
        for r in programs:
            raw = raw_years[r["startDate"][:4]]
            self.assertEqual(r["corroboratingSource"], brutal.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw["lineup"]))
            self.assertFalse(r["performanceVerified"])
            if r["startDate"][:4] == "2022":
                self.assertEqual((raw["startDate"], raw["endDate"]), ("2022-08-10", "2022-08-14"))
                self.assertEqual((r["startDate"], r["endDate"]), ("2022-08-09", "2022-08-13"))
            else:
                self.assertEqual((r["startDate"], r["endDate"]), (raw["startDate"], raw["endDate"]))
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, lineup=r["lineup"] + ["Injected artist"])]}, DAY), {})
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals":
                [dict(r, source="https://brutalassault.cz/unreviewed")]}, DAY), {})
        self.assertNotIn("Gost", programs[2]["lineup"])
        self.assertNotIn("This Is Hell", programs[4]["lineup"])
        self.assertNotIn("Counterparts", programs[5]["lineup"])
        from scripts.music_targeted_admission_plan import merge_archives
        a = merge_archives(a, {"schema": "grossesondes.music.historical-editions.v1",
                               "publicationAllowed": False, "approvalsProposed": 0,
                               "editions": programs})
        program_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in programs for n in row["lineup"]}
        self.assertEqual(set(program_members), set(poster_members) | expected)
        self.assertEqual(len(expected), 447)
        self.assertEqual(len(set(program_members) - set(poster_members)), 62)
        self.assertEqual(len(program_members), 5117)
        program_report = seed.build(ENC, FEST, DAY, prior=poster_report, archive=a)
        program_projection = build(ENC, program_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(program_projection["counts"]["admittedReferences"], len(program_members))
        self.assertEqual(program_projection["counts"]["concertResearchEligibleReferences"], len(program_members))
        self.assertFalse(program_projection["publicationAllowed"])
        self.assertEqual(program_projection["approvalsProposed"], 0)
        for key in set(program_members) - set(poster_members):
            candidate = program_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])

        # Earlier programs and dated press releases are bounded by the immutable research inventory.
        earlier = [r for r in editions if r["slug"] == "brutal-assault"
                   and "2009" <= r["startDate"] < "2017"]
        self.assertEqual([r["startDate"][:4] for r in earlier], [str(y) for y in range(2009, 2017)])
        self.assertEqual([len(r["lineup"]) for r in earlier], [51, 60, 65, 44, 50, 65, 47, 73])
        for r in earlier:
            raw = raw_years[r["startDate"][:4]]
            self.assertEqual(r["corroboratingSource"], brutal.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw["lineup"]))
            self.assertFalse(r["performanceVerified"])
            if r["startDate"][:4] == "2012":
                self.assertEqual((raw["startDate"], raw["endDate"]), ("2012-08-09", "2012-08-11"))
                self.assertEqual((r["startDate"], r["endDate"]), ("2012-08-08", "2012-08-11"))
            else:
                self.assertEqual((r["startDate"], r["endDate"]), (raw["startDate"], raw["endDate"]))
            for altered in (dict(r, lineup=r["lineup"] + ["Injected artist"]),
                            dict(r, source="https://brutalassault.cz/unreviewed"),
                            dict(r, performanceVerified=True)):
                self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [altered]}, DAY), {})
        for idx, cancelled in ((4, ("Nachtmystium", "As I Lay Dying", "Emmure")),
                               (5, ("Gorguts", "Strife", "Arsonists Get All the Girls")),
                               (6, ("SikTh", "Trouble", "Antaeus")),
                               (7, ("Electric Wizard", "Terror"))):
            self.assertTrue(set(cancelled).isdisjoint(earlier[idx]["lineup"]))
        a = merge_archives(a, {"schema": "grossesondes.music.historical-editions.v1",
                               "publicationAllowed": False, "approvalsProposed": 0,
                               "editions": earlier})
        earlier_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in earlier for n in row["lineup"]}
        self.assertEqual(set(earlier_members), set(program_members) | expected)
        self.assertEqual(len(expected), 361)
        self.assertEqual(len(set(earlier_members) - set(program_members)), 36)
        self.assertEqual(len(earlier_members), 5153)
        earlier_report = seed.build(ENC, FEST, DAY, prior=program_report, archive=a)
        earlier_projection = build(ENC, earlier_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(earlier_projection["counts"]["admittedReferences"], len(earlier_members))
        self.assertEqual(earlier_projection["counts"]["concertResearchEligibleReferences"], len(earlier_members))
        self.assertFalse(earlier_projection["publicationAllowed"])
        self.assertEqual(earlier_projection["approvalsProposed"], 0)
        for key in set(earlier_members) - set(program_members):
            candidate = earlier_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])

        # Contemporary programs for 2002–2008: admission is exact, not blanket.
        oldest = [r for r in editions if r["slug"] == "brutal-assault"
                  and "2002" <= r["startDate"] < "2009"]
        self.assertEqual([r["startDate"][:4] for r in oldest], [str(y) for y in range(2002, 2009)])
        self.assertEqual([len(r["lineup"]) for r in oldest], [56, 58, 53, 33, 46, 33, 38])
        for r in oldest:
            raw = raw_years[r["startDate"][:4]]
            self.assertEqual(r["corroboratingSource"], brutal.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw["lineup"]))
            self.assertEqual((r["startDate"], r["endDate"]), (raw["startDate"], raw["endDate"]))
            self.assertFalse(r["performanceVerified"])
            for altered in (dict(r, lineup=r["lineup"] + ["Injected artist"]),
                            dict(r, source="https://brutalassault.cz/unreviewed"),
                            dict(r, performanceVerified=True)):
                self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [altered]}, DAY), {})
        self.assertTrue({"Carnival in Coal", "Cephalic Carnage", "Poison Idea"}.isdisjoint(oldest[5]["lineup"]))
        self.assertNotIn("~~Inner Fear", oldest[0]["lineup"])
        self.assertNotIn("Septic Flesh 2008 auf dem Brutal Assault 1349", oldest[6]["lineup"])
        a = merge_archives(a, {"schema": "grossesondes.music.historical-editions.v1",
                               "publicationAllowed": False, "approvalsProposed": 0,
                               "editions": oldest})
        oldest_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in oldest for n in row["lineup"]}
        self.assertEqual(set(oldest_members), set(earlier_members) | expected)
        self.assertEqual(len(expected), 246)
        self.assertEqual(len(set(oldest_members) - set(earlier_members)), 98)
        self.assertEqual(len(oldest_members), 5251)
        oldest_report = seed.build(ENC, FEST, DAY, prior=earlier_report, archive=a)
        oldest_projection = build(ENC, oldest_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(oldest_projection["counts"]["admittedReferences"], len(oldest_members))
        self.assertEqual(oldest_projection["counts"]["concertResearchEligibleReferences"], len(oldest_members))
        self.assertFalse(oldest_projection["publicationAllowed"])
        self.assertEqual(oldest_projection["approvalsProposed"], 0)
        for key in set(oldest_members) - set(earlier_members):
            candidate = oldest_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])

        # Further Wacken evidence may coexist with a previously pinned poster.
        extra_urls = (
            "https://www.metal.de/news/wacken-open-air-was-fuer-eine-running-order-15099/",
            "https://www.wacken.com/fileadmin/user_upload/news_import/WOA_2010-08-05.pdf",
            "https://united.wacken.com/pdf/Wacken_Open_Air_2023_ENG_smaller.pdf",
        )
        more = [r for r in editions if r["slug"] == "wacken-open-air"
                and r["source"] in extra_urls]
        self.assertEqual([r["source"] for r in more], list(extra_urls))
        self.assertEqual([len(r["lineup"]) for r in more], [58, 82, 75])
        wacken_rows = {r["startDate"]: r for r in
                       wacken.review_artifact(historical) + wacken.review_recent_artifact(
                           read("reviews/grossesondes-music-wacken-2022-2026-cc-by-sa.json"))}
        for r in more:
            raw_row = wacken_rows[r["startDate"]]
            self.assertEqual(r["endDate"], raw_row["endDate"])
            self.assertEqual(r["corroboratingSource"], wacken.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw_row["lineup"]))
            self.assertTrue(registry.exact_reviewed_edition(r))
            self.assertFalse(r["performanceVerified"])
        poster = next(r for r in posters if r["startDate"] == "2023-08-02")
        program = more[-1]
        self.assertTrue(registry.independent_review_rows([poster], program))
        self.assertFalse(registry.independent_review_rows([poster], poster))
        def supplement(rows):
            return {"schema": "grossesondes.music.historical-editions.v1",
                    "publicationAllowed": False, "approvalsProposed": 0, "editions": rows}
        single = {"schema": 2, "knownFestivals": [poster]}
        for altered in (poster, dict(program, lineup=program["lineup"]+["Injected artist"]),
                        dict(program, source="https://www.wacken.com/unreviewed"),
                        dict(program, performanceVerified=True)):
            with self.assertRaises(ValueError):
                merge_archives(single, supplement([altered]))
            with self.assertRaises(ValueError):
                list(seed.archive_observations({"schema": 2, "knownFestivals": [poster, altered]}, DAY))
        with self.assertRaises(ValueError):
            merge_archives({"schema": 2, "knownFestivals": [dict(poster, lineup=["Injected artist"])]},
                           supplement([program]))
        self.assertTrue({"Annihilator", "Overkill", "Testament", "Thin Lizzy"}.isdisjoint(more[0]["lineup"]))
        self.assertTrue({"Kataklysm", "Wacken Firefighters"}.isdisjoint(more[1]["lineup"]))
        self.assertTrue({"Anthrax", "Schandmaul", "Wacken Firefighters", "Kay Ray"}.isdisjoint(program["lineup"]))
        a = merge_archives(a, supplement(more))
        new_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in more for n in row["lineup"]}
        self.assertEqual(len(expected), 207)
        self.assertEqual(set(new_members), set(oldest_members) | expected)
        self.assertEqual(len(set(new_members)-set(oldest_members)), 54)
        self.assertEqual(len(new_members), 5305)
        new_report = seed.build(ENC, FEST, DAY, prior=oldest_report, archive=a)
        new_projection = build(ENC, new_report, active(), today=DAY,
                               revoked_events=set(), revoked_artists=set())
        self.assertEqual(new_projection["counts"]["admittedReferences"], len(new_members))
        self.assertEqual(new_projection["counts"]["concertResearchEligibleReferences"], len(new_members))
        self.assertFalse(new_projection["publicationAllowed"])
        self.assertEqual(new_projection["approvalsProposed"], 0)
        obs = new_report["festivalNames"][seed.stable_name_key("Iron Maiden")]["archiveObservations"]
        self.assertTrue({poster["source"], program["source"]} <=
                        {r["source"] for r in obs if r["startDate"] == "2023-08-02"})
        for key in set(new_members)-set(oldest_members):
            candidate = new_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])

        # Metal Battle finalists: historical participation in the international
        # competition, not authentication of their performance or metadata.
        battle_url = "https://www.metal-battle.com/line-up/?ba_view=list"
        battle = [r for r in editions if r["source"] == battle_url]
        self.assertEqual([r["startDate"][:4] for r in battle],
                         ["2004", "2007", "2010", "2011", "2012", "2013", "2014", "2015",
                          "2016", "2017", "2018", "2022", "2023", "2024", "2025", "2026"])
        self.assertEqual([len(r["lineup"]) for r in battle],
                         [11, 1, 19, 23, 27, 27, 27, 25, 28, 9, 26, 14, 29, 29, 27, 27])
        for r in battle:
            raw_row = wacken_rows[r["startDate"]]
            self.assertEqual(r["endDate"], raw_row["endDate"])
            self.assertEqual(r["corroboratingSource"], wacken.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw_row["lineup"]))
            self.assertTrue(registry.exact_reviewed_edition(r))
            self.assertFalse(r["performanceVerified"])
            for altered in (dict(r, lineup=r["lineup"] + ["Injected artist"]),
                            dict(r, source=battle_url + "&unreviewed=true"),
                            dict(r, performanceVerified=True)):
                self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [altered]}, DAY), {})
        a = merge_archives(a, supplement(battle))
        battle_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for row in battle for n in row["lineup"]}
        self.assertEqual(len(expected), 349)
        self.assertEqual(set(battle_members), set(new_members) | expected)
        self.assertEqual(len(set(battle_members) - set(new_members)), 263)
        self.assertEqual(len(battle_members), 5568)
        battle_report = seed.build(ENC, FEST, DAY, prior=new_report, archive=a)
        battle_projection = build(ENC, battle_report, active(), today=DAY,
                                  revoked_events=set(), revoked_artists=set())
        self.assertEqual(battle_projection["counts"]["admittedReferences"], len(battle_members))
        self.assertEqual(battle_projection["counts"]["concertResearchEligibleReferences"], len(battle_members))
        self.assertFalse(battle_projection["publicationAllowed"])
        self.assertEqual(battle_projection["approvalsProposed"], 0)
        for key in set(battle_members) - set(new_members):
            candidate = battle_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])

        # Wacken 2026: 14 independent official sources corroborated against the
        # fixed research artifact and the retrospective July 29–August 1 roster.
        recent = [r for r in editions if r["slug"] == "wacken-open-air"
                  and r["startDate"] == "2026-07-29" and r["source"] != battle_url]
        self.assertEqual(len(recent), 14)
        self.assertEqual([len(r["lineup"]) for r in recent], [3, 8, 15, 3, 2, 2, 4, 1, 1, 1, 1, 1, 1, 1])
        raw_row = wacken_rows["2026-07-29"]
        for r in recent:
            self.assertEqual(r["endDate"], "2026-08-01")
            self.assertEqual(r["corroboratingSource"], wacken.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw_row["lineup"]))
            self.assertTrue(registry.exact_reviewed_edition(r))
            self.assertFalse(r["performanceVerified"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [dict(r, lineup=r["lineup"] + ["Injected artist"])]}, DAY), {})
        names = {n for r in recent for n in r["lineup"]}
        self.assertEqual(len(names), 44)
        self.assertTrue({"Pentastone", "Mawiza", "Cevret", "Mambo Kurt", "Electric Bassboy",
                         "Jazz Sabbath", "Nita Strauss", "Of Mice & Men"}.isdisjoint(names))
        a = merge_archives(a, supplement(recent))
        final_members = editorial.membership(a, DAY)
        expected = {seed.stable_name_key(n) for n in names}
        self.assertEqual(set(final_members), set(battle_members) | expected)
        self.assertEqual(len(set(final_members)-set(battle_members)), 44)
        self.assertEqual(len(final_members), 5612)
        profile_ids = {seed.stable_name_key(n) for n in ("Diabolisches Werk", "Give Me Rain", "The Hebridean Sheep")}
        full_profiles = read("reviews/grossesondes-music-manual-editorial-profiles.json")
        a["manualEditorialProfiles"]["profiles"].update({k: full_profiles["profiles"][k] for k in profile_ids})
        final_report = seed.build(ENC, FEST, DAY, prior=battle_report, archive=a)
        final_projection = build(ENC, final_report, active(), today=DAY, revoked_events=set(), revoked_artists=set())
        self.assertEqual(final_projection["counts"]["admittedReferences"], len(final_members))
        self.assertEqual(final_projection["counts"]["concertResearchEligibleReferences"], len(final_members))
        self.assertFalse(final_projection["publicationAllowed"])
        self.assertEqual(final_projection["approvalsProposed"], 0)
        for key in expected:
            candidate = final_report["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])
        refreshed = seed.build(ENC, FEST, DAY, prior=final_report, archive=a)
        for key in profile_ids:
            self.assertEqual(final_report["festivalNames"][key]["manualProfile"], full_profiles["profiles"][key])
            self.assertEqual(refreshed["festivalNames"][key]["manualProfile"], full_profiles["profiles"][key])

        # Wacken 2025: independent, dated official announcements corroborated
        # by the retrospective July 30–August 2 roster. Never admit pre-days
        # or both historical spellings of a single band.
        urls2025 = (
            "of-lutes-bagpipes-and-old-folklore-the-program-of-the-wackinger-stage-2025/",
            "welcome-to-the-jungle-a-trip-to-the-wacken-church-and-so-much-more/",
            "from-the-wasteland-at-full-speed-into-the-middle-ages-a-fiery-side-program/",
            "the-woa-x-mas-calendar-2024-the-bands-of-the-2nd-of-advent/",
            "the-1st-of-advent-brings-you-the-first-10-bands-of-the-woa-x-mas-calendar-2024/",
            "wacken-open-air-2025-all-info-regarding-the-pre-sale/",
            "the-finale-of-the-woa-x-mas-calendar-2024-on-christmas-eve/",
        )
        sources2025 = ["https://www.wacken.com/en/news-details/" + u for u in urls2025]
        more2025 = [r for r in editions if r["source"] in sources2025]
        self.assertEqual([r["source"] for r in more2025], sources2025)
        self.assertEqual([len(r["lineup"]) for r in more2025], [6, 4, 1, 3, 1, 1, 1])
        raw2025 = wacken_rows["2025-07-30"]
        for r in more2025:
            self.assertEqual((r["startDate"], r["endDate"]), ("2025-07-30", "2025-08-02"))
            self.assertEqual(r["corroboratingSource"], wacken.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw2025["lineup"]))
            self.assertTrue(registry.exact_reviewed_edition(r))
            self.assertFalse(r["performanceVerified"])
            for altered in (dict(r, lineup=r["lineup"]+["Injected artist"]),
                            dict(r, performanceVerified=True),
                            dict(r, source=r["source"]+"unreviewed")):
                self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [altered]}, DAY), {})
        names2025 = {n for r in more2025 for n in r["lineup"]}
        self.assertEqual(len(names2025), 17)
        self.assertTrue({"Bai Bang", "Extinct", "Livløs", "BAP", "Feelgood Mclouds",
                         "Britta Görtz", "Tarja & Marco Hietala", "Tabernis"}.isdisjoint(names2025))
        a = merge_archives(a, supplement(more2025))
        members2025 = editorial.membership(a, DAY)
        expected2025 = {seed.stable_name_key(n) for n in names2025}
        self.assertEqual(set(members2025), set(final_members) | expected2025)
        self.assertEqual(len(set(members2025) - set(final_members)), 17)
        self.assertEqual(len(members2025), 5629)
        profile_ids2025 = {seed.stable_name_key(n) for n in
                          ("Helsott", "Istapp", "Charles the Goat", "Lake Malice", "Lakeview")}
        a["manualEditorialProfiles"]["profiles"].update(
            {k: full_profiles["profiles"][k] for k in profile_ids2025})
        report2025 = seed.build(ENC, FEST, DAY, prior=final_report, archive=a)
        projection2025 = build(ENC, report2025, active(), today=DAY,
                               revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection2025["counts"]["admittedReferences"], len(members2025))
        self.assertEqual(projection2025["counts"]["concertResearchEligibleReferences"], len(members2025))
        self.assertFalse(projection2025["publicationAllowed"])
        self.assertEqual(projection2025["approvalsProposed"], 0)
        refreshed2025 = seed.build(ENC, FEST, DAY, prior=report2025, archive=a)
        for key in expected2025:
            candidate = refreshed2025["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])
        for key in profile_ids2025 | profile_ids:
            self.assertEqual(refreshed2025["festivalNames"][key]["manualProfile"], full_profiles["profiles"][key])

        # The 2018 pre-day belongs to the retrospective site but not the
        # reviewed edition dates. 2024 solo and tribute acts are retained under
        # their own archive labels, never their original bands' identity.
        review_sources = (
            "https://rot.brainscorch.net/?c=RunningOrder&f=66&t=default",
            "https://www.wacken.com/en/news-details/running-order-update-new-acts-for-woa-2018/",
            "https://www.wacken.com/en/news-details/heavy-easter-new-bands-for-woa-2024/",
            "https://www.wacken.com/en/news-details/something-sweet-for-you-sweeties-on-valentines-day-were-announcing-the-next-acts-for-2024/",
        )
        more2018_2024 = [r for r in editions if r["source"] in review_sources]
        self.assertEqual([r["source"] for r in more2018_2024], list(review_sources))
        self.assertEqual([len(r["lineup"]) for r in more2018_2024], [12, 2, 3, 1])
        for r in more2018_2024:
            raw = wacken_rows[r["startDate"]]
            self.assertEqual(r["endDate"], raw["endDate"])
            self.assertEqual(r["corroboratingSource"], wacken.SOURCE)
            self.assertTrue(set(r["lineup"]) <= set(raw["lineup"]))
            self.assertTrue(registry.exact_reviewed_edition(r))
            self.assertFalse(r["performanceVerified"])
            self.assertEqual(editorial.membership({"schema": 2, "knownFestivals": [
                dict(r, lineup=r["lineup"]+["Injected artist"])]}, DAY), {})
        self.assertEqual(more2018_2024[0]["startDate"], "2018-08-02")
        names18_24 = {n for r in more2018_2024 for n in r["lineup"]}
        self.assertEqual(len(names18_24), 18)
        self.assertTrue({"Nazareth", "Stiff Little Fingers", "Rezet", "Mambo Kurt",
                         "Alligatoah", "Growling Creatures", "Die Happy"}.isdisjoint(names18_24))
        a = merge_archives(a, supplement(more2018_2024))
        members18_24 = editorial.membership(a, DAY)
        expected18_24 = {seed.stable_name_key(n) for n in names18_24}
        self.assertEqual(set(members18_24), set(members2025) | expected18_24)
        self.assertEqual(len(set(members18_24)-set(members2025)), 18)
        self.assertEqual(len(members18_24), 5647)
        profile_ids18_24 = {seed.stable_name_key(n) for n in ("The Privateer", "Ingrimm", "Metaklapa")}
        a["manualEditorialProfiles"]["profiles"].update(
            {k: full_profiles["profiles"][k] for k in profile_ids18_24})
        report18_24 = seed.build(ENC, FEST, DAY, prior=report2025, archive=a)
        projection18_24 = build(ENC, report18_24, active(), today=DAY,
                               revoked_events=set(), revoked_artists=set())
        self.assertEqual(projection18_24["counts"]["admittedReferences"], len(members18_24))
        self.assertEqual(projection18_24["counts"]["concertResearchEligibleReferences"], len(members18_24))
        self.assertFalse(projection18_24["publicationAllowed"])
        self.assertEqual(projection18_24["approvalsProposed"], 0)
        refreshed18_24 = seed.build(ENC, FEST, DAY, prior=report18_24, archive=a)
        for key in expected18_24:
            candidate = refreshed18_24["festivalNames"][key]
            self.assertTrue(candidate["futureConcertResearchEnabled"])
            for flag in ("identityAuthenticated", "genreAuthenticated", "concertVerified", "publicationAllowed"):
                self.assertFalse(candidate[flag])
        for key in profile_ids18_24 | profile_ids2025 | profile_ids:
            self.assertEqual(refreshed18_24["festivalNames"][key]["manualProfile"], full_profiles["profiles"][key])
