"""Explicit synthetic silhouette fixtures, never real logos or email images."""
import copy
import unittest

from scripts import ondes_mail_logo_reference as logo
from test_ondes_mail_festival_confirmation import CAT
import test_ondes_mail_referral_consumer as fixtures
from test_music_publisher_directory_scope import wd_state

KEY=b"l"*32
MASK=("0000000000","0111000010","0101000110","0111100100",
      "0100110000","0110010100","0011110000","0100001010",
      "0110011110","0000000000")
CLAIM={"title":"Fixture Metal Night","edition":3,"date":"2027-05-22","city":"St Exemple"}


def scaled(mask,n=2):
    return tuple("".join(c*n for c in row) for row in mask for _ in range(n))


def region(mask=MASK,x=0,y=0):
    return {"box":(x,y,len(mask[0]),len(mask)),"mask":mask}


class LogoReferenceTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.ConsumerTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.snapshots=self.case.go
        self.festivals=copy.deepcopy(CAT)
        self.festivals["festivals"][0]["lineup"]=["Local Band"]
        self.snapshots["festivals"]=self.festivals
        self.manifest={"schema":logo.SCHEMA,"profile":logo.PROFILE,
                       "app":"grossesondes","references":[{
                           "referenceId":"fixture-local-logo","name":"Local Band",
                           "identityKey":"catalogue:local","digest":logo.silhouette(MASK),
                           "reviewedOn":"2026-12-01"}]}

    def review(self,*regions,tag=None):
        before=copy.deepcopy(self.festivals)
        r=logo.review("grossesondes",regions,self.manifest,
                      logo.seal(self.manifest,KEY) if tag is None else tag,KEY,
                      claim=CLAIM,festivals=self.festivals,
                      snapshots=self.snapshots,today=fixtures.TODAY)
        self.assertEqual(self.festivals,before)
        self.assertFalse(r["publicationAllowed"])
        self.assertFalse(r["visualRecognitionCertified"])
        self.assertNotIn("Local Band",repr(r))
        self.assertEqual(r["productionWrites"],0)
        return r

    def test_exact_translation_and_integral_scale_only(self):
        padded=("0"*(len(MASK[0])+2),)+tuple("0"+row+"0" for row in MASK)+("0"*(len(MASK[0])+2),)
        self.assertEqual(logo.silhouette(MASK),logo.silhouette(padded))
        self.assertEqual(logo.silhouette(MASK),logo.silhouette(scaled(MASK)))
        r=self.review(region(),region(scaled(MASK),x=20))
        self.assertEqual((r["status"],r["exactSilhouetteHints"],
                          r["distinctExistingIdentityHints"],r["duplicateIdentityRegions"]),
                         ("simulated",2,1,1),r)

    def test_changed_shape_and_solid_masks(self):
        changed=MASK[:4]+("0101110000",)+MASK[5:]
        self.assertNotEqual(logo.silhouette(MASK),logo.silhouette(changed))
        self.assertEqual(self.review(region(changed))["unknownRegions"],1)
        self.assertEqual(self.review(region(("11111111",)*8))["status"],"held")

    def test_same_silhouette_different_identity_is_ambiguous(self):
        self.manifest["references"].append({**self.manifest["references"][0],
                   "referenceId":"fixture-other","name":"Example Band",
                   "identityKey":"wikidata:Q123"})
        self.snapshots["single_state"]=wd_state()
        r=self.review(region())
        self.assertEqual((r["ambiguousRegions"],r["exactSilhouetteHints"]),(1,0))

    def test_revocation_and_outside_lineup_never_grant_hint(self):
        self.festivals["festivals"][0]["lineup"]=["Fixture Alpha"]
        self.assertEqual(self.review(region())["outsideLineupRegions"],1)
        self.festivals["festivals"][0]["lineup"]=["Local Band"]
        self.snapshots["current"]["retiredArtistIds"]=["local"]
        r=self.review(region())
        self.assertEqual((r["revokedOrUnacceptedRegions"],r["exactSilhouetteHints"]),(1,0))

    def test_tampered_reference_overlapping_regions_and_ambiguous_event(self):
        tag=logo.seal(self.manifest,KEY)
        self.manifest["references"][0]["reviewedOn"]="2026-12-02"
        self.assertEqual(self.review(region(),tag=tag)["status"],"held")
        self.assertEqual(self.review(region(),region(x=2))["status"],"held")
        self.festivals["festivals"].append(copy.deepcopy(self.festivals["festivals"][0]))
        self.assertEqual(self.review(region())["status"],"held")
