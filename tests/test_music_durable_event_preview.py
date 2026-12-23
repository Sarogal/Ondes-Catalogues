"""Complete structured identity + durable scope with real committed Git fixtures."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import music_durable_event_preview as shadow
from scripts import music_private_single_source_registry as single
from test_music_publisher_authenticated_snapshot import PublisherAuthenticatedSnapshotTests
from test_music_publisher_registry_git import CAT
from test_concerts_dynamic_existing_venue import BASE, EVENT, VENUE_ID, TODAY, page


class DurableEventPreviewTests(unittest.TestCase):
    def setUp(self):
        self.f = PublisherAuthenticatedSnapshotTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.venue = next(v for v in BASE["venues"] if v["id"] == VENUE_ID)
        current = copy.deepcopy(CAT)
        current["venues"] = [self.venue]
        # Synthetic registry fixture uses ID "a", below production minimum.
        current["artists"][0].update(id="fixture-durable-band",name="Fixture Durable Band")
        current["events"][0]["artistIds"] = ["fixture-durable-band"]
        current["events"][0]["title"] = "Fixture Durable Band"
        current["events"][0]["id"] = "old-example-band"
        current["events"][0]["date"] = "2026-01-01"
        current["events"][0]["venueId"] = VENUE_ID
        self.f.pub.put(shadow.storage.storage.CATALOGUE_PATH,current)
        self.f.public_base = self.f.pub.commit()
        self.f.priv.put(shadow.storage.memories.SINGLE_TARGET,single.empty())
        self.f.private_base = self.f.priv.commit()
        self.snapshot = self.f.load()
        self.candidate = {"eventDetailUrl":EVENT,"sourcePage":EVENT,"sourceUrl":EVENT,
                          "date":"2027-03-05","venue":self.venue["name"],
                          "city":self.venue["city"],"leadArtist":"Fixture Durable Band",
                          "reviewBucket":"genre_unknown","publicationAllowed":False,
                          "reviewRequired":True,"possibleExistingConcert":False}
        self.row = (EVENT,self.candidate["date"],VENUE_ID,self.candidate)

    def verify(self, body, *, today=TODAY):
        # Both modules must independently read the same official source
        # manifest. The ordinary Publisher imports its own adapter instance.
        with tempfile.TemporaryDirectory() as directory:
            sources=Path(directory)/"sources.json"
            sources.write_text(json.dumps({
                "schema":"grossesondes.concert.sourcelist.v1",
                "venues":[{"kind":"official_venue_agenda_candidate",
                           "name":self.venue["name"],"city":self.venue["city"],
                           "url":"https://nouveau-domaine-independant.fr/"}]}),encoding="utf-8")
            with patch.object(shadow.proposals.official_source,"SOURCES",sources), \
                 patch.object(shadow.verified.official_source,"SOURCES",sources):
                return shadow.check(self.row,self.snapshot,today,fetch=lambda *_:body)

    def test_historical_admission_reaches_event_rehearsal(self):
        self.assertEqual(self.verify(page(EVENT,names=["Fixture Durable Band"],genres=False)),
                         "durable_exact_name")
        self.assertEqual(self.f.pub.git("status","--porcelain"),"")
        self.assertEqual(self.f.priv.git("status","--porcelain"),"")

    def test_wrong_date_place_country_cancellation_and_genre_are_refused(self):
        for opts in ({"date":"2027-03-06"},{"venue_name":"Other Venue"},
                     {"country":"BE"},{"status":"EventCancelled"},{"genres":True},
                     {"names":["Other Artist"]}):
            values = {"names":["Fixture Durable Band"],"genres":False,**opts}
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                self.verify(page(EVENT,**values))

    def test_generic_event_with_own_genre_reaches_full_ordinary_replay(self):
        self.assertEqual(self.verify(page(EVENT,names=["Fixture Durable Band"],
                                          genres=True,music=False)), "ordinary_genre")
        self.assertEqual(self.f.pub.git("status","--porcelain"),"")
        self.assertEqual(self.f.priv.git("status","--porcelain"),"")

    def test_generic_event_with_original_typed_bill_can_measure_durable_scope(self):
        body=page(EVENT,names=["Fixture Durable Band"],genres=False,music=False)
        self.assertEqual(self.verify(body),"durable_generic_scope")
        self.assertEqual(self.f.pub.git("status","--porcelain"),"")
        self.assertEqual(self.f.priv.git("status","--porcelain"),"")
        with self.assertRaises(ValueError):
            self.verify(body.replace('"MusicGroup"','"Thing"'))
        with self.assertRaises(ValueError):
            self.verify(body.replace('"performer":','"genre":["Jazz"], "performer":'))

    def test_generic_event_cannot_bypass_event_identity(self):
        for opts in ({"date":"2027-03-06"},
                     {"country":"BE"},{"status":"EventCancelled"},
                     {"names":["Other Artist"]}):
            for genres in (True,False):
                values={"names":["Fixture Durable Band"],"genres":genres,
                        "music":False,**opts}
                with self.subTest(opts=opts,genres=genres),self.assertRaises(ValueError):
                    self.verify(page(EVENT,**values))

    def test_unowned_source_not_fetched(self):
        with patch.object(shadow.proposals.official_source,"official_origin",return_value=None), \
             patch.object(shadow.proposals,"_site",return_value=self.venue):
            with self.assertRaises(ValueError):
                shadow.check(self.row,self.snapshot,TODAY,
                             fetch=lambda *_:self.fail("unexpected fetch"))


    def test_openagenda_authenticated_names_are_not_typed_scope(self):
        import test_concerts_openagenda_export_publisher as oa_fixture
        candidate = oa_fixture.registry()["items"]["from-openagenda"]["candidate"]
        candidate["leadArtist"] = candidate["name"] = "Fixture Durable Band"
        candidate["reviewBucket"] = "genre_unknown"
        row = (oa_fixture.URL, oa_fixture.DAY, VENUE_ID, candidate)
        def run(**changes):
            raw = oa_fixture.official_export(title={"fr":"Fixture Durable Band"}, **changes)
            def fetch(url, cache):
                self.assertEqual(url, oa_fixture.EXPORT)
                return raw
            return shadow.check(row,self.snapshot,TODAY,fetch=fetch)
        self.assertEqual(run(keywords={}),"openagenda_name_match_only")
        self.assertEqual(run(keywords={"fr":["punk"]}),"ordinary_genre")
        # Even a contradictory explicit genre is not silently overridden.
        self.assertEqual(run(keywords={"fr":["Jazz"]}),"openagenda_name_match_only")
        for changes in ({"uid":9999},{"status":2},{"firstDate":"2027-03-06"}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                run(**changes)
        self.assertEqual(self.f.pub.git("status","--porcelain"),"")
        self.assertEqual(self.f.priv.git("status","--porcelain"),"")

    def test_archive_without_profile_reaches_read_only_rehearsal(self):
        name = "Akercocke"
        path = shadow.storage.storage.LICENSED_HELLFEST_PATH
        self.f.pub.put(shadow.storage.storage.FESTIVAL_HISTORY_PATH,
                       {"schema": 2, "knownFestivals": []})
        self.f.pub.put(path, json.loads(
            (Path(__file__).resolve().parents[1] / path).read_text()))
        self.f.public_base = self.f.pub.commit()
        self.snapshot = self.f.load()
        self.candidate["leadArtist"] = name
        body = page(EVENT, names=[name, "Unknown Opener"], genres=False)
        self.assertEqual(self.verify(body), "archive_name_match_only")
        self.assertEqual(self.verify(page(EVENT, names=[name], genres=False,
                                          music=False)), "archive_name_match_only")
        raw = {"@type": "MusicEvent", "url": EVENT,
               "performer": [{"@type": "MusicGroup", "name": name}]}
        report = self.snapshot.durable_scope_for_bill(
            raw, official_url=EVENT, proposed_event_id="synthetic", today=TODAY)
        self.assertEqual(report["coveredPerformers"], 0)
        self.assertEqual(len(report["archiveNameCandidates"]), 1)
        self.assertFalse(report["eventPublicationAllowed"])
        for bad in (body.replace('2027-03-05', '2027-03-06'),
                    body.replace('"addressCountry": "FR"', '"addressCountry": "BE"'),
                    body.replace('"eventStatus": ""', '"eventStatus": "EventCancelled"'),
                    body.replace('"performer":', '"genre": "Jazz", "performer":'),
                    body.replace('"name": "'+name+'"', '"name": "'+name+
                                 '", "sameAs": "https://www.wikidata.org/wiki/Q8"')):
            with self.assertRaises(ValueError):
                self.verify(bad)
        self.assertEqual(self.f.pub.git("status","--porcelain"),"")
        self.assertEqual(self.f.priv.git("status","--porcelain"),"")
        # A competing catalogue name is a collision, not a second admission.
        current = copy.deepcopy(self.snapshot._catalogue)
        current["artists"].append({"id": "different-akercocke", "name": name,
                                   "aliases": []})
        self.f.pub.put(shadow.storage.storage.CATALOGUE_PATH, current)
        self.f.public_base = self.f.pub.commit()
        self.snapshot = self.f.load()
        with self.assertRaises(ValueError):
            self.verify(body)
        current["artists"].pop()
        self.f.pub.put(shadow.storage.storage.CATALOGUE_PATH, current)
        (self.f.pub.root / path).unlink()
        self.f.public_base = self.f.pub.commit()
        self.snapshot = self.f.load()
        with self.assertRaises(ValueError):
            self.verify(body)

    def test_manual_admission_reaches_rehearsal_without_becoming_identity_proof(self):
        import datetime as dt
        storage = shadow.storage.storage
        path = storage.MANUAL_EDITORIAL_ADMISSIONS_PATH
        self.f.pub.put(storage.FESTIVAL_HISTORY_PATH, {"schema": 2, "knownFestivals": []})
        self.f.pub.put(path, json.loads((Path(__file__).resolve().parents[1] / path).read_text()))
        self.f.public_base = self.f.pub.commit()
        self.snapshot = self.f.load()
        today = dt.date(2026, 12, 20)
        for name in ("UDDU", "ParaVerse", "CVLWR", "Minnesänger"):
            self.candidate["leadArtist"] = name
            body = page(EVENT, names=[name, "Unknown Opener"], genres=False)
            self.assertEqual(self.verify(body, today=today), "editorial_name_match_only")
            raw = {"@type": "MusicEvent", "url": EVENT,
                   "performer": [{"@type": "MusicGroup", "name": name}]}
            report = self.snapshot.durable_scope_for_bill(
                raw, official_url=EVENT, proposed_event_id="synthetic", today=today)
            self.assertEqual(report["coveredPerformers"], 0)
            self.assertEqual(len(report["editorialNameCandidates"]), 1)
            self.assertEqual(report["archiveNameCandidates"], [])
            self.assertFalse(report["eventPublicationAllowed"])
        self.candidate["leadArtist"] = "Minnesänger"
        body = page(EVENT, names=["Minnesänger"], genres=False)
        # A reviewed solo performer is also a lead, but not a proven identity.
        self.assertEqual(self.verify(body.replace('"MusicGroup"', '"Person"'), today=today),
                         "editorial_name_match_only")
        self.candidate["leadArtist"] = "UDDU"
        body = page(EVENT, names=["UDDU"], genres=False)
        for bad in (body.replace("2027-03-05", "2027-03-06"),
                    body.replace('"addressCountry": "FR"', '"addressCountry": "BE"'),
                    body.replace('"eventStatus": ""', '"eventStatus": "EventCancelled"'),
                    body.replace('"performer":', '"genre": "Jazz", "performer":'),
                    body.replace('"name": "UDDU"', '"name": "UDDU", "sameAs": "https://www.wikidata.org/wiki/Q8"')):
            with self.assertRaises(ValueError):
                self.verify(bad, today=today)
        self.candidate["leadArtist"] = "Civil War"
        with self.assertRaises(ValueError):
            self.verify(page(EVENT, names=["Civil War"], genres=False), today=today)
        self.assertEqual(self.f.pub.git("status", "--porcelain"), "")
        self.assertEqual(self.f.priv.git("status", "--porcelain"), "")
        (self.f.pub.root / path).unlink()
        self.f.public_base = self.f.pub.commit()
        self.snapshot = self.f.load()
        self.candidate["leadArtist"] = "UDDU"
        with self.assertRaises(ValueError):
            self.verify(body, today=today)
