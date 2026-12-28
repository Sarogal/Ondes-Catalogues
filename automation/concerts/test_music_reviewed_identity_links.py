import copy
import datetime as dt
import unittest

import music_reviewed_identity_links as links


class ReviewedLinksTests(unittest.TestCase):
    def test_scoped_review(self):
        for label, aid, fid, eid, country, genre, _, _ in links.REVIEWS:
            key = links.name_key(label)
            rows = [{"source": "concert", "reference": aid},
                    {"source": "festival_name", "reference": fid}]
            index = {"nameBuckets": {key: rows}}
            artist = {"name": label, "editorialEligibility": {"publishedSoloEventIds": [eid]}}
            fact = {"festivalSlug": "motocultor-festival", "editionYear": 2025,
                    "artistName": label, "countryLabel": country, "genreLabel": genre,
                    "sourceUrl": links.FESTIVAL.replace("/en_en/", "/")}
            archive = {"festivalArtistEvidence": [fact],
                       "universeMembership": {"festivals": ["motocultor-festival"]},
                       "archiveObservations": [{"slug": "motocultor-festival", "source": "archive",
                           "startDate": "2025-08-14", "endDate": "2025-08-17"}]}

            def read(revoked=(), day=19):
                return links.resolve(index, {aid: artist}, {fid: archive}, revoked,
                                     dt.date(2026, 12, day))

            self.assertEqual(read()["reviewedLinks"][key]["identityKey"], "catalogue:" + aid)
            self.assertFalse(read()["eventPublicationAllowed"])
            self.assertEqual(len(rows), 2)
            self.assertFalse(read({eid})["reviewedLinks"])
            self.assertFalse(read(day=18)["reviewedLinks"])
            rows.append({"source": "international", "reference": "Q1"})
            self.assertIn(key, read()["unresolvedNames"])
            rows.pop()
            fact["countryLabel"] = "other"
            self.assertFalse(read()["reviewedLinks"])
            fact["countryLabel"] = country
            artist["name"] = "Other"
            self.assertFalse(read()["reviewedLinks"])

    def test_hellfest_review_is_bound_to_the_exact_edition_and_source(self):
        for reviewed_at, review in links.dated_hellfest_reviews():
            label, aid, fid, eid, start, end, source, urls, reason = review
            day = dt.date.fromisoformat(reviewed_at)
            key = links.name_key(label)
            index = {"nameBuckets": {key: [{"source": "concert", "reference": aid},
                                           {"source": "festival_name", "reference": fid}]}}
            artist = {"name": label, "editorialEligibility": {"publishedSoloEventIds": [eid]}}
            obs = {"slug": "hellfest", "source": source, "startDate": start, "endDate": end}
            archive = {"universeMembership": {"festivals": ["hellfest"]},
                       "archiveObservations": [obs]}

            def read(revoked=(), observed=day):
                return links.resolve(index, {aid: artist}, {fid: archive}, revoked, observed)

            self.assertEqual(read()["reviewedLinks"][key]["sources"], [source, *urls])
            self.assertEqual(read()["reviewedLinks"][key]["reviewedAt"], reviewed_at)
            self.assertFalse(read(observed=day - dt.timedelta(days=1))["reviewedLinks"])
            index["nameBuckets"][key].append({"source": "international", "reference": "Q1"})
            self.assertFalse(read()["reviewedLinks"])
            index["nameBuckets"][key].pop()
            fact = {"festivalSlug": "hellfest", "editionYear": int(start[:4]),
                    "artistName": label, "genreLabel": "Festival style",
                    "sourceUrl": "https://hellfest.fr/artists/example",
                    "observedOn": "2026-12-19"}
            archive["festivalArtistEvidence"] = [dict(fact, editionYear=2000), fact]
            shared = links.shared_festival_metadata(read(), {fid: archive}, day)
            self.assertEqual(shared["catalogue:" + aid]["observations"], [fact])
            self.assertFalse(links.shared_festival_metadata(read({eid}), {fid: archive}, day))
            self.assertIn(key, read({eid})["unresolvedNames"])
            obs["source"] = "other"
            self.assertIn(key, read()["unresolvedNames"])
            obs.update(source=source, startDate="2001-01-01")
            self.assertIn(key, read()["unresolvedNames"])


class SharedFestivalMetadataTests(unittest.TestCase):
    def test_authority_shares_only_reviewed_edition_and_keeps_source_facts(self):
        import music_admission_authority as authority
        day = dt.date(2026, 12, 28)
        for label, aid, fid, eid, country, genre, _, _ in links.REVIEWS:
            source = links.FESTIVAL.replace("/en_en/", "/")
            fact = {"festivalSlug": "motocultor-festival", "editionYear": 2025,
                    "artistName": label, "countryLabel": country, "genreLabel": genre,
                    "sourceUrl": source, "observedOn": day.isoformat(),
                    "logoUrls": ["https://example.org/logo.png"]}
            archive = {"festivalNameId": fid, "observedNames": [label],
                       "publicationAllowed": False, "archived": True,
                       "manualProfile": {"facts": {"genres": {"value": ["Reviewed style"]}}},
                       "festivalArtistEvidence": [fact, dict(fact, editionYear=2024),
                         dict(fact, observedOn="2027-01-01"),
                         dict(fact, sourceUrl="https://invalid.example/festival")],
                       "universeMembership": {"status": "included",
                            "basis": "validated_festival_archives",
                            "festivals": ["motocultor-festival"]},
                       "archiveObservations": [{"slug": "motocultor-festival", "source": "archive",
                           "startDate": "2025-08-14", "endDate": "2025-08-17"}]}
            artist = {"artistId": aid, "name": label, "aliases": [],
                      "publicationAllowed": False, "status": "catalogue_identity",
                      "editorialEligibility": {"status": "accepted",
                          "scope": "artist_music_only", "eventPublicationAllowed": False,
                          "basis": ["confirmed_published_solo_bill"],
                          "publishedSoloEventIds": [eid]}}
            local = {"schema": "grossesondes.concert.artist-encyclopedia.v1",
                     "publicationAllowed": False, "approvalsProposed": 0,
                     "artists": {aid: artist}}
            research = {"schema": "grossesondes.music.festival-wikidata-research.v1",
                        "publicationAllowed": False, "approvalsProposed": 0,
                        "festivalNames": {fid: archive}}
            active = {"schema": "grossesondes.music.international-admissions.v1",
                      "eventPublicationAllowed": False, "artists": {},
                      "revokedWikidataIds": [], "revokedMusicBrainzIds": []}
            before = copy.deepcopy((local, research, active))

            def build(revoked_events=(), revoked_artists=()):
                return authority.build(local, research, active, today=day,
                    revoked_events=set(revoked_events), revoked_artists=set(revoked_artists))

            result = build()
            shared = result["sharedFestivalMetadata"]["catalogue:" + aid]
            expected = {k: v for k, v in fact.items() if k != "logoUrls"}
            self.assertEqual(shared["observations"], [expected])
            self.assertFalse(shared["eventPublicationAllowed"])
            self.assertFalse(result["publicationAllowed"])
            self.assertEqual(result["counts"]["admittedReferences"], 2)
            self.assertEqual(result["counts"]["referencesWithResearchableName"], 2)
            self.assertEqual(result["counts"]["referencesWithoutResearchableName"], 0)
            self.assertEqual(result["counts"]["referencesWithGenre"], 1)
            self.assertEqual(result["counts"]["referencesWithCountry"], 1)
            self.assertEqual(result["counts"]["reviewedIdentitiesWithSharedFestivalMetadata"], 1)
            self.assertEqual((local, research, active), before)
            self.assertFalse(build(revoked_events=[eid])["sharedFestivalMetadata"])
            self.assertFalse(build(revoked_artists=[aid])["sharedFestivalMetadata"])
            local["artists"]["homonym"] = dict(artist, artistId="homonym")
            held = build()
            self.assertFalse(held["sharedFestivalMetadata"])
            self.assertEqual(held["counts"]["referencesWithResearchableName"], 0)
            self.assertEqual(held["counts"]["referencesWithoutResearchableName"], 3)
            # One clean alias restores research reachability only for that
            # reference, without resolving the original three-way homonym.
            local["artists"][aid]["aliases"] = ["Distinct Alias"]
            partial = build()
            self.assertEqual(partial["counts"]["referencesWithResearchableName"], 1)
            self.assertEqual(partial["counts"]["referencesWithoutResearchableName"], 2)
            self.assertEqual(partial["counts"]["unresolvedNameCount"], 1)
            self.assertEqual(partial["researchNameCoverageBySource"]["concert"], {
                "admittedReferences": 2, "referencesWithResearchableName": 1,
                "referencesWithoutResearchableName": 1})
            self.assertEqual(partial["researchNameCoverageBySource"]["festival_name"], {
                "admittedReferences": 1, "referencesWithResearchableName": 0,
                "referencesWithoutResearchableName": 1})


class InternationalExtensionTests(unittest.TestCase):
    def test_pleymo_three_reference_identity_and_reductions(self):
        import music_admission_authority as authority
        day = dt.date(2026, 12, 28)
        base = next(r for r in links.HELLFEST if r[1] == "pleymo")
        label, aid, fid, eid, start, end, source, _, _ = base
        _, qid, mbid, _ = links.INTERNATIONAL_EXTENSIONS[aid]
        artist = {"artistId": aid, "name": label, "aliases": [],
                  "publicationAllowed": False, "status": "catalogue_identity",
                  "editorialEligibility": {"status": "accepted",
                       "scope": "artist_music_only", "eventPublicationAllowed": False,
                       "basis": ["confirmed_published_solo_bill"],
                       "publishedSoloEventIds": [eid]}}
        archive = {"festivalNameId": fid, "observedNames": [label],
                   "publicationAllowed": False, "archived": True,
                   "universeMembership": {"status": "included",
                        "basis": "validated_festival_archives", "festivals": ["hellfest"]},
                   "archiveObservations": [{"slug": "hellfest", "source": source,
                                             "startDate": start, "endDate": end}]}
        local = {"schema": "grossesondes.concert.artist-encyclopedia.v1",
                 "publicationAllowed": False, "approvalsProposed": 0,
                 "artists": {aid: artist}}
        research = {"schema": "grossesondes.music.festival-wikidata-research.v1",
                    "publicationAllowed": False, "approvalsProposed": 0,
                    "festivalNames": {fid: archive}}
        external = {"wikidataId": qid, "musicbrainzId": mbid, "name": label,
                    "artistType": "Group", "status": "accepted", "admittedAt": "2026-12-23",
                    "scope": "artist_music_only", "eventPublicationAllowed": False,
                    "genreQids": ["Q263734"]}
        active = {"schema": "grossesondes.music.international-admissions.v1",
                  "eventPublicationAllowed": False, "artists": {qid: external},
                  "revokedWikidataIds": [], "revokedMusicBrainzIds": []}
        before = copy.deepcopy((local, research, active))

        def build(today=day, revoked=()):
            return authority.build(local, research, active, today=today,
                revoked_events=set(revoked), revoked_artists=set())

        result = build()
        link = result["identityReview"]["reviewedLinks"]["pleymo"]
        self.assertEqual(len(link["references"]), 3)
        self.assertEqual(link["internationalIdentity"], {"wikidataId": qid, "musicbrainzId": mbid})
        self.assertEqual(link["basePairReviewedAt"], "2026-12-19")
        self.assertEqual(link["reviewedAt"], day.isoformat())
        self.assertEqual(result["counts"]["uniqueAdmittedArtists"], 1)
        self.assertEqual(result["counts"]["reviewedReferenceReductions"], 2)
        self.assertEqual(result["counts"]["reviewedIdentityGroups"], 1)
        self.assertEqual(result["counts"]["reviewedEquivalentPairs"], 0)
        self.assertEqual(result["counts"]["referencesWithResearchableName"], 3)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["identityReview"]["eventPublicationAllowed"])
        self.assertEqual((local, research, active), before)
        self.assertFalse(build(today=day-dt.timedelta(days=1))["identityReview"]["reviewedLinks"])
        self.assertFalse(build(revoked=[eid])["identityReview"]["reviewedLinks"])
        for field, value in (("musicbrainzId", "other"), ("artistType", "Person"),
                             ("admittedAt", "2027-01-01")):
            original = external[field]
            external[field] = value
            blocked = build()
            self.assertFalse(blocked["identityReview"]["reviewedLinks"])
            self.assertIsNone(blocked["counts"]["uniqueAdmittedArtists"])
            external[field] = original
        # A fourth reference blocks the entire group, never partial approval.
        local["artists"]["homonym"] = dict(artist, artistId="homonym")
        self.assertFalse(build()["identityReview"]["reviewedLinks"])
        del local["artists"]["homonym"]
        # Revocation of the external reference leaves only the unchanged
        # earlier local/archive review, without transferring external facts.
        active["revokedMusicBrainzIds"] = [mbid]
        pair = build()
        self.assertEqual(len(pair["identityReview"]["reviewedLinks"]["pleymo"]["references"]), 2)
        self.assertNotIn("internationalIdentity", pair["identityReview"]["reviewedLinks"]["pleymo"])
        self.assertEqual(pair["counts"]["uniqueAdmittedArtists"], 1)
        self.assertEqual(pair["counts"]["reviewedReferenceReductions"], 1)
