"""Exact official event replay using a committed CC0 artist admission."""
import copy
import json
import unittest
from unittest.mock import patch

from scripts import concert_dynamic_existing_venue as dynamic
from scripts import music_private_single_source_registry as single
from test_music_publisher_authenticated_snapshot import PublisherAuthenticatedSnapshotTests, URL
from test_music_publisher_directory_scope import DAY, WD_URL
from test_music_international_admission_contract import WD, Q
from test_concerts_dynamic_existing_venue import signed_approval, page, BASE, VENUE_ID, EVENT, TODAY


class EncyclopediaEventReplayTests(unittest.TestCase):
    def setUp(self):
        self.f = PublisherAuthenticatedSnapshotTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        raw = copy.deepcopy(WD)
        raw["claims"].pop("P434")
        raw["labels"]["en"]["value"] = "New Band"
        state = single.admit_wikidata(single.empty(),raw,expected_qid=Q,
                     expected_name="New Band",today=DAY,genre_attested=self.genre)
        self.f.priv.put("automation/concerts/intake/music-single-source-admissions.json",state)
        self.f.private_base = self.f.priv.commit()
        self.snapshot = self.f.load()
        self.venues = {v["id"]:v for v in BASE["venues"]}
        self.artists = {a["id"]:a for a in BASE["artists"]}
        self.signed = signed_approval()
        self.signed["event"].update(title="New Band",artistIds=["new-band"],
                        genres=["heavy metal"],id="go-c-20270305-new-band")
        self.signed["newArtists"] = [{"id":"new-band","name":"New Band"}]
        proof = self.signed["officialEvidence"][0]
        proof.clear()
        proof.update(url=EVENT,proofType=dynamic.OFFICIAL_SOURCE_PROFILE,
                     checkedAt=TODAY.isoformat(),checkedFields=list(dynamic.CHECKED),
                     officialArtistNames=["New Band"],officialGenreLabels=[],
                     officialVenueSourceUrl="https://nouveau-domaine-independant.fr/",
                     encyclopediaGenreSource=dynamic.ENCYCLOPEDIA_GENRE_SOURCE)
        self.body = page(EVENT,names=["New Band"],genres=False).replace(
              json.dumps({"@type":"MusicGroup","name":"New Band"}),
              json.dumps({"@type":"MusicGroup","name":"New Band","sameAs":WD_URL}))

    @staticmethod
    def genre(labels):
        from scripts.concerts_cloud_sync import generic_publisher_genre_attested
        return generic_publisher_genre_attested(labels)

    def verify(self, body=None, signed=None, snapshot=True):
        with patch.object(dynamic.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            return dynamic.validate(signed or self.signed,self.venues,self.artists,TODAY,
                        fetch=lambda url,cache: self.body if body is None else body,
                        music_snapshot=self.snapshot if snapshot else None)

    def test_exact_official_event_with_missing_genre(self):
        self.assertTrue(self.verify())
        with self.assertRaises(ValueError):
            self.verify(snapshot=False)

    def test_event_guards_and_identity_unchanged(self):
        for body in (self.body.replace("2027-03-05","2027-03-06"),
                     self.body.replace("Le Bikini","Other Venue"),
                     self.body.replace('"addressCountry": "FR"','"addressCountry": "BE"'),
                     self.body.replace('"eventStatus": ""','"eventStatus": "EventCancelled"'),
                     self.body.replace(WD_URL,"https://www.wikidata.org/wiki/Q8"),
                     self.body.replace('"@type": "MusicEvent"','"@type": "Event"')):
            with self.subTest(body=body[:140]), self.assertRaises(ValueError):
                self.verify(body=body)

    def test_no_invented_or_conflicting_genre(self):
        bad = copy.deepcopy(self.signed)
        bad["event"]["genres"] = ["Black Metal"]
        with self.assertRaises(ValueError):
            self.verify(signed=bad)
        with self.assertRaises(ValueError):
            self.verify(body=self.body.replace('"performer":','"genre": "Jazz", "performer":'))
        with self.assertRaises(ValueError):
            self.verify(body=self.body.replace('"sameAs":','"genre": "Jazz", "sameAs":'))

    def test_source_profile_cannot_be_forged_or_used_without_trusted_snapshot(self):
        bad = copy.deepcopy(self.signed)
        bad["officialEvidence"][0]["encyclopediaGenreSource"] = "musicbrainz"
        with self.assertRaises(ValueError):
            self.verify(signed=bad)
        bad = copy.deepcopy(self.signed)
        bad["officialEvidence"][0].pop("encyclopediaGenreSource")
        with self.assertRaises(ValueError):
            self.verify(signed=bad)
        with patch.object(dynamic.official_source,"official_origin",return_value=None):
            with self.assertRaises(ValueError):
                dynamic.validate(self.signed,self.venues,self.artists,TODAY,
                                fetch=lambda *_: self.body,music_snapshot=self.snapshot)

    def test_archive_replay_keeps_full_bill_and_empty_genres(self):
        from scripts import music_archive_performer_scope as archive
        names = ["Archive Band", "Unknown One", "Unknown Two"]
        site = "https://archive-band.example.org/"
        key = archive.editorial.stable_name_key(names[0])
        profiles = {key: {"facts": {"officialWebsite": {"value": site}}}}
        ids = [name.lower().replace(" ", "-") for name in names]
        self.signed["event"].update(title=" + ".join(names), artistIds=ids,
                                     genres=[], id="go-c-20270305-archive-band")
        self.signed["newArtists"] = [{"id": i, "name": n} for i,n in zip(ids,names)]
        self.signed["officialEvidence"][0].update(
            officialArtistNames=names, checkedFields=list(dynamic.ARCHIVE_CHECKED),
            encyclopediaGenreSource=dynamic.ARCHIVE_SOURCE)
        person = {"@type": "MusicGroup", "name": names[0]}
        self.body = page(EVENT, names=names, genres=False).replace(
            json.dumps(person), json.dumps(dict(person, url=site)))
        with patch.object(archive, "current_profiles", return_value=profiles):
            self.assertTrue(self.verify())
            for body in (self.body.replace(site, "https://another.example.org/"),
                         self.body.replace("2027-03-05", "2027-03-06"),
                         self.body.replace('"addressCountry": "FR"', '"addressCountry": "BE"'),
                         self.body.replace('"eventStatus": ""', '"eventStatus": "EventCancelled"'),
                         self.body.replace('"performer":', '"genre": "Jazz", "performer":'),
                         self.body.replace("Unknown Two", "Other")):
                with self.assertRaises(ValueError):
                    self.verify(body=body)
            profiles.clear()
            with self.assertRaises(ValueError):
                self.verify()

    def test_archive_membership_without_genres_or_directory_ids(self):
        from scripts import music_archive_performer_scope as archive
        name, site = "Festival Band", "https://festival-band.example.org/"
        key = archive.editorial.stable_name_key(name)
        doc = {"schema": archive.editorial.SCHEMA, "profiles": {key: {
            "archiveName": name, "facts": {"officialWebsite": {
                "value": site, "sources": [site], "reviewedAt": TODAY.isoformat()}}}}}
        person = {"@type": "MusicGroup", "name": name, "url": site}
        raw = {"@type": "MusicEvent", "url": EVENT, "performer": person}
        for slug in ("hellfest", "motocultor-festival", "wacken-open-air"):
            # Simulate the output of a reviewed archive reader. This does
            # not enable unreviewed sources in production.
            with patch.object(archive.editorial, "licensed_archive_observations",
                              return_value=[(name, {"slug": slug})]):
                members = archive.editorial.membership({}, TODAY)
            profiles = archive.editorial.manual_profiles(
                {"manualEditorialProfiles": doc}, members, TODAY)
            self.assertEqual(archive.matched(raw, EVENT, profiles, set()), key)
            self.assertIsNone(archive.matched(raw, EVENT, profiles, {archive.scope.folded(name)}))
        person.pop("url")
        self.assertIsNone(archive.matched(raw, EVENT, profiles, set()))
