"""Actual read-only music index with synthetic poster geometry and snapshots."""
import copy
import unittest
from unittest.mock import patch

from scripts import ondes_mail_festival_poster_confirmation as poster
from scripts import ondes_mail_poster_artist_review as artist
from tests.test_ondes_mail_festival_poster_confirmation import grid
from test_ondes_mail_festival_confirmation import mail,GO,CAT
from test_ondes_mail_go_bridge import TODAY
import test_ondes_mail_referral_consumer as fixtures
from test_music_publisher_directory_scope import wd_state,reciprocal_state


class PosterArtistReviewTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.snapshots=self.case.go
        self.catalogue=copy.deepcopy(CAT)
        self.catalogue["festivals"][0]["lineup"]=["Local Band","Fixture Alpha"]
        self.snapshots["festivals"]=self.catalogue

    def preview(self,*lines,prefix=True):
        if prefix:
            lines=("22/05/2027","SAINT EXEMPLE (38160)",*lines)
        before=copy.deepcopy(self.catalogue)
        with patch.object(poster.documents,"isolated_text",return_value=grid(*lines)) as read:
            r=poster.preview(mail(),GO,self.catalogue,
                             artist_snapshots=self.snapshots,today=TODAY)
        read.assert_called_once()
        self.assertEqual(self.catalogue,before)
        self.assertFalse(r["publicationAllowed"])
        self.assertFalse(r["lineupInferred"])
        self.assertNotIn("Local Band",repr(r))
        return r

    def test_existing_exact_and_missing_are_distinct(self):
        r=self.preview("LOCAL BAND","Local Band","Fixture Alp","Unknown Support")
        a=r["artistReview"]
        self.assertEqual(a["status"],"simulated",a)
        self.assertEqual((a["existingLineupSize"],a["exactExistingNamesRead"],
                          a["existingNamesUnread"]),(2,1,1))
        self.assertEqual((a["acceptedExistingHints"],a["explicitOtherNamesRead"]),(1,0))
        self.assertFalse(a["lineupCompletenessVerified"])

    def test_explicit_addition_and_unknown_remain_hints(self):
        self.snapshots["single_state"]=wd_state()
        a=self.preview("Local Band","Artistes : Example Band ; Unknown Support")["artistReview"]
        self.assertEqual(a["status"],"simulated",a)
        self.assertEqual((a["explicitOtherNamesRead"],a["acceptedAdditionHints"]),(2,1))
        self.assertEqual(a["artistStatuses"]["unknown"],1)
        self.assertFalse(a["lineupReplacementAllowed"])

    def test_homonym_and_revocation_not_overridden(self):
        self.snapshots["single_state"]=wd_state()
        self.snapshots["international_state"]=reciprocal_state()
        self.snapshots["current"]["retiredArtistIds"]=["local"]
        a=self.preview("Local Band","Artiste : Example Band")["artistReview"]
        self.assertEqual((a["acceptedExistingHints"],a["acceptedAdditionHints"]),(0,0))
        self.assertEqual(a["artistStatuses"]["ambiguous"],1)
        self.assertEqual(a["artistStatuses"]["known_not_accepted"],1)

    def test_no_artist_review_without_date_city_and_unique_edition(self):
        self.assertIsNone(self.preview("Local Band",prefix=False)["artistReview"])
        self.assertIsNone(self.preview("23/05/2027","Local Band")["artistReview"])
        self.catalogue["festivals"].append(copy.deepcopy(self.catalogue["festivals"][0]))
        self.assertIsNone(self.preview("Local Band")["artistReview"])

    def test_low_confidence_and_snapshot_mismatch_fail_closed(self):
        data=grid("Local Band")
        data["words"][0]["confidence"]=80
        a=artist.review(data,self.catalogue["festivals"][0],self.catalogue,self.snapshots,TODAY)
        self.assertEqual(a["exactExistingNamesRead"],0)
        self.snapshots["festivals"]={"festivals":[]}
        a=artist.review(grid("Local Band"),self.catalogue["festivals"][0],
                        self.catalogue,self.snapshots,TODAY)
        self.assertEqual(a["status"],"held")
