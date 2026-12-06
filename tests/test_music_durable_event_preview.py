"""Complete structured identity + durable scope with real committed Git fixtures."""
import copy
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
        self.f.pub.put(shadow.storage.storage.CATALOGUE_PATH,current)
        self.f.public_base = self.f.pub.commit()
        self.f.priv.put(shadow.storage.memories.SINGLE_TARGET,single.empty())
        self.f.private_base = self.f.priv.commit()
        self.snapshot = self.f.load()
        self.candidate = {"eventDetailUrl":EVENT,"sourcePage":EVENT,"sourceUrl":EVENT,
                          "date":"2027-03-05","venue":self.venue["name"],
                          "city":self.venue["city"],"leadArtist":"Example Band",
                          "reviewBucket":"genre_unknown","publicationAllowed":False,
                          "reviewRequired":True,"possibleExistingConcert":False}
        self.row = (EVENT,self.candidate["date"],VENUE_ID,self.candidate)

    def verify(self, body):
        with patch.object(shadow.proposals.official_source,"official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"):
            return shadow.check(self.row,self.snapshot,TODAY,fetch=lambda *_:body)

    def test_historical_admission_reaches_event_rehearsal(self):
        self.assertEqual(self.verify(page(EVENT,names=["Example Band"],genres=False)),
                         "durable_exact_name")
        self.assertEqual(self.f.pub.git("status","--porcelain"),"")
        self.assertEqual(self.f.priv.git("status","--porcelain"),"")

    def test_wrong_date_place_country_cancellation_and_genre_are_refused(self):
        for opts in ({"date":"2027-03-06"},{"venue_name":"Other Venue"},
                     {"country":"BE"},{"status":"EventCancelled"},{"genres":True},
                     {"names":["Other Artist"]},{"music":False}):
            values = {"names":["Example Band"],"genres":False,**opts}
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                self.verify(page(EVENT,**values))

    def test_unowned_source_not_fetched(self):
        with patch.object(shadow.proposals.official_source,"official_origin",return_value=None), \
             patch.object(shadow.proposals,"_site",return_value=self.venue):
            with self.assertRaises(ValueError):
                shadow.check(self.row,self.snapshot,TODAY,
                             fetch=lambda *_:self.fail("unexpected fetch"))
