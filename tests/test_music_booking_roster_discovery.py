"""Offline booking roster pilot: scope, identity collisions, no admission."""
import copy
import datetime as dt
import unittest

from scripts import music_booking_roster_discovery as roster

DAY = dt.date(2026,12,23)
BASE = "https://www.necrofuryagency.com/bands/"


def row(name="Example Band", slug="example"):
    return {"name":name,"profileUrl":BASE+slug+".html"}


class Index:
    def __init__(self, values=None):
        self.values = values or {}
        self.calls = []

    def lookup(self,name):
        self.calls.append(name)
        state,key = self.values.get(name,("unknown",None))
        return {"status":state,"identityKey":key,"requiresIndependentEventIdentity":True,
                "eventPublicationAllowed":False}


class BookingRosterTests(unittest.TestCase):
    def plan(self,rows,index=None,**changes):
        args = dict(source_url=roster.ROSTER_URL,observed_on=DAY,today=DAY,
                    name_index=index or Index())
        args.update(changes)
        return roster.build_plan(rows,**args)

    def test_duplicates_and_existing_admission_are_only_hints(self):
        rows = [row("Known","known"),row("Unknown","unknown"),row("Known","known")]
        before = copy.deepcopy(rows)
        index = Index({"Known":("accepted_identity_candidate","archive:one")})
        out = self.plan(rows,index)
        self.assertEqual(rows,before)
        self.assertEqual(out["observationsReceived"],3)
        self.assertEqual(out["distinctProfileUrls"],2)
        self.assertEqual(out["duplicateObservations"],1)
        self.assertEqual(out["counts"],{"qualification_candidate":1,
                                        "existing_admission_candidate":1,"identity_review":0})
        self.assertEqual(out["candidates"][0]["identityHint"],"archive:one")
        self.assertTrue(all(c["requiresIndependentArtistIdentity"] for c in out["candidates"]))
        self.assertEqual(out["admissionsAdded"],0)
        self.assertFalse(out["publicationAllowed"])
        self.assertFalse(out["eventPublicationAllowed"])

    def test_homonyms_never_select_a_name_hint(self):
        rows = [row("Example Band","one"),row("EXAMPLE BAND","two")]
        index = Index({"Example Band":("accepted_identity_candidate","archive:one")})
        out = self.plan(rows,index)
        self.assertEqual(index.calls,[])
        self.assertEqual(out["counts"]["identity_review"],2)
        self.assertTrue(all(c["identityHint"] is None for c in out["candidates"]))
        out = self.plan([row("Example Band")],Index({"Example Band":("ambiguous",None)}))
        self.assertEqual(out["counts"]["identity_review"],1)

    def test_generalist_unreviewed_origin_and_bad_inputs_rejected(self):
        for url in ("https://producer.example/roster",roster.ROSTER_URL+"?x=1"):
            with self.assertRaises(ValueError):
                self.plan([row()],source_url=url)
        for url in ("https://www.necrofuryagency.com.evil/bands/example.html",
                    BASE+"example.html?redirect=1",BASE+"../example.html",
                    "https://www.necrofuryagency.com/fr/bands/example.html",
                    BASE+"example.html#other"):
            with self.assertRaises(ValueError):
                self.plan([dict(row(),profileUrl=url)])
        for rows in ([],[row()]*101,[row(),row("Different")],
                     [dict(row(),admitted=True)],[row(" ")], [row("！！！")]):
            with self.assertRaises(ValueError):
                self.plan(rows)
        with self.assertRaises(ValueError):
            self.plan([row()],observed_on=DAY+dt.timedelta(days=1))

    def test_known_not_accepted_is_qualification_candidate_not_membership(self):
        out = self.plan([row()],Index({"Example Band":("known_not_accepted",None)}))
        self.assertEqual(out["counts"]["qualification_candidate"],1)
        self.assertEqual(out["admissionsAdded"],0)


if __name__ == "__main__":
    unittest.main()
