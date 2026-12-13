"""Offline inventory uses actual admission fixtures, not network or live state."""
import copy
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import music_visual_encyclopedia as visual
from scripts import music_visual_inventory as inventory
from scripts import music_private_single_source_registry as single
import test_music_visual_encyclopedia as fixtures
from test_music_publisher_directory_scope import reciprocal_state

TODAY=fixtures.TODAY
NAME="Fixture logo.svg"


class VisualInventoryTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.MusicVisualEncyclopediaTests()
        self.case.setUp()
        self.key=self.case.key

    def preview(self,state,entities,today=TODAY):
        args=dict(current=self.case.current,history=self.case.history,
                  single_state=self.case.ss,international_state=self.case.rs,
                  genre_attested=fixtures.genre,today=today)
        before=copy.deepcopy((state,entities,args))
        with patch("socket.create_connection",side_effect=AssertionError):
            result,r=inventory.preview(state,entities,**args)
        self.assertEqual((state,entities,args),before)
        self.assertEqual((r["networkRequests"],r["imageDownloads"],r["registryWrites"]),(0,0,0))
        self.assertFalse(r["publicationAllowed"])
        self.assertNotIn(NAME,repr(r))
        return result,r

    def test_denominator_and_unknown_not_missing(self):
        _,r=self.preview(visual.empty(),{})
        self.assertEqual(r["coverageAfter"]["eligibleQidRecords"],1)
        self.assertEqual(r["coverageAfter"]["unobserved"],1)
        self.assertEqual(r["coverageAfter"]["freshWithoutDeclaredLogo"],0)
        self.assertEqual(r["coverageAfter"]["acceptedMusicalRecords"],2)
        _,r=self.preview(visual.empty(),{self.key:fixtures.entity()})
        self.assertEqual(r["coverageAfter"]["freshWithoutDeclaredLogo"],1)
        self.assertEqual(r["coverageAfter"]["unobserved"],0)

    def test_variants_repeat_and_withdrawal(self):
        state,r=self.preview(visual.empty(),{self.key:fixtures.entity(
            fixtures.claim(NAME),fixtures.claim("Fixture alternate.png"))})
        self.assertEqual(r["newLogoAssociations"],2)
        self.assertEqual(r["coverageAfter"]["freshWithCandidates"],1)
        self.assertEqual(r["coverageAfter"]["distinctCandidateFiles"],2)
        unchanged,r=self.preview(state,{self.key:fixtures.entity(
            fixtures.claim(NAME),fixtures.claim("Fixture alternate.png"))})
        self.assertEqual(unchanged,state)
        self.assertEqual(r["unchanged"],1)
        _,r=self.preview(state,{self.key:fixtures.entity(fixtures.claim(NAME),revision=101)})
        self.assertEqual(r["withdrawnLogoAssociations"],1)
        self.assertEqual(r["coverageAfter"]["withdrawnCandidateAssociations"],1)

    def test_unknown_claim_and_bad_response_keep_prior(self):
        state,_=self.preview(visual.empty(),{self.key:fixtures.entity(fixtures.claim(NAME))})
        unknown={"rank":"normal","mainsnak":{"property":"P154",
                 "datatype":"commonsMedia","snaktype":"somevalue"}}
        for raw in (fixtures.entity(unknown,revision=101),{"id":fixtures.Q},
                    fixtures.entity(fixtures.claim("../bad.svg"),revision=101)):
            result,r=self.preview(state,{self.key:raw})
            self.assertEqual(result,state)
            self.assertEqual(r["heldEntity"],1)
            self.assertEqual(r["coverageAfter"]["freshWithCandidates"],1)

    def test_stale_revoked_and_ambiguous_never_inflate_coverage(self):
        state,_=self.preview(visual.empty(),{self.key:fixtures.entity(fixtures.claim(NAME))})
        _,r=self.preview(state,{},today=TODAY+dt.timedelta(days=inventory.FRESH_DAYS))
        self.assertEqual(r["coverageAfter"]["stale"],1)
        self.assertEqual(r["coverageAfter"]["activeCandidateAssociations"],0)
        self.case.rs=reciprocal_state()
        _,r=self.preview(state,{self.key:fixtures.entity(fixtures.claim(NAME))})
        self.assertEqual(r["heldIdentity"],1)
        self.assertEqual(r["coverageAfter"]["eligibleQidRecords"],0)
        self.assertEqual(r["coverageAfter"]["inactiveObservedRecords"],1)
        self.case.ss=single.revoke(self.case.ss,source="wikidata",identifier=fixtures.Q)
        _,r=self.preview(state,{self.key:fixtures.entity(fixtures.claim(NAME))})
        self.assertEqual(r["heldIdentity"],1)

    def test_batch_bound_and_unbound_identity(self):
        _,r=self.preview(visual.empty(),{"catalogue:local":fixtures.entity()})
        self.assertEqual(r["heldIdentity"],1)
        self.assertEqual(r["observed"],0)
        with self.assertRaises(ValueError):
            self.preview(visual.empty(),{"wikidata:Q"+str(i+1):{}
                        for i in range(inventory.MAX_BATCH+1)})
