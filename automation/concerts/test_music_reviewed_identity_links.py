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
        for label, aid, fid, eid, start, end, source, urls, reason in links.HELLFEST:
            key = links.name_key(label)
            index = {"nameBuckets": {key: [{"source": "concert", "reference": aid},
                                           {"source": "festival_name", "reference": fid}]}}
            artist = {"name": label, "editorialEligibility": {"publishedSoloEventIds": [eid]}}
            obs = {"slug": "hellfest", "source": source, "startDate": start, "endDate": end}
            archive = {"universeMembership": {"festivals": ["hellfest"]},
                       "archiveObservations": [obs]}

            def read(revoked=()):
                return links.resolve(index, {aid: artist}, {fid: archive}, revoked,
                                     dt.date(2026, 12, 19))

            self.assertEqual(read()["reviewedLinks"][key]["sources"], [source, *urls])
            self.assertIn(key, read({eid})["unresolvedNames"])
            obs["source"] = "other"
            self.assertIn(key, read()["unresolvedNames"])
            obs.update(source=source, startDate="2001-01-01")
            self.assertIn(key, read()["unresolvedNames"])
