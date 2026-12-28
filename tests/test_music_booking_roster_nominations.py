"""Fresh unambiguous agency nominations; not evidence of admission."""
from datetime import timedelta
import unittest

from scripts import music_booking_roster_nominations as nominate
from scripts import music_booking_roster_memory as memory
from scripts import music_booking_roster_html as reader
from scripts import music_booking_roster_discovery as discovery
from test_music_booking_roster_html import DAY, page, card, Index


class Authority:
    def lookup(self, name):
        status = {"Existing":"accepted_identity_candidate",
                  "Rejected":"known_not_accepted","Ambiguous":"ambiguous"}.get(name,"unknown")
        return {"status":status,"identityKey":"fixture" if status=="accepted_identity_candidate" else None,
                "requiresIndependentEventIdentity":True,"eventPublicationAllowed":False}


def state(html, day=DAY, prior=None):
    report = reader.preview_html(html,source_url=discovery.ROSTER_URL,
                                 observed_on=day,today=day,name_index=Index())
    return memory.observe(prior if prior is not None else memory.empty(),report,today=day)


class BookingNominationTests(unittest.TestCase):
    def test_existing_rejected_homonym_and_folded_collision_withheld(self):
        html = page(card(name="Existing",slug="existing")+card(name="Rejected",slug="rejected")
                    +card(name="Ambiguous",slug="ambiguous")+card(name="New",slug="new")
                    +card(name="Collision",slug="a")+card(name="Collisión",slug="b"))
        self.assertEqual(nominate.names(state(html),today=DAY,name_index=Authority()),["New"])

    def test_only_latest_fresh_and_unambiguous_inventory(self):
        first = state(page(card(name="Old",slug="old")))
        day = DAY+timedelta(days=1)
        second = state(page(card(name="New",slug="new")),day,first)
        self.assertEqual(nominate.names(second,today=day,name_index=Authority()),["New"])
        self.assertEqual(nominate.names(second,today=day+timedelta(days=31),name_index=Authority()),[])
        conflicting = state(page(card(name="Other",slug="other")),day,second)
        self.assertEqual(nominate.names(conflicting,today=day,name_index=Authority()),[])
        self.assertEqual(len(conflicting["snapshots"]),3)

    def test_directory_tasks_never_replace_existing_or_merge_homonyms(self):
        existing={"old":(1,0,"Old"),"accent":(2,0,"Accent")}
        rows=nominate.directory_tasks(["Old","Accént","New","Collision","Collisión"],existing,
                                      exact=str.casefold)
        self.assertEqual(rows,{"new":(4,0,"New")})

    def test_booking_share_never_expands_directory_budget(self):
        ordinary=[(0,0,i,"ordinary"+str(i),"Name") for i in range(24)]
        new=[(0,4,i,"booking"+str(i),"Artist") for i in range(10)]
        tasks={r[3]:None for r in new}
        a,b=nominate.split_queue(new+ordinary,tasks)
        result=nominate.insert_queue(a,b,limit=24)[:24]
        self.assertEqual(result[0],ordinary[0])
        self.assertEqual(sum(r in new for r in result),2)
        self.assertEqual(nominate.insert_queue(a,b,limit=1),ordinary)
        self.assertEqual(len(nominate.insert_queue([],b,limit=24)),2)

    def test_fresh_roster_wakes_idle_directory_without_rechecking_recent_names(self):
        prior = {"entries": {}}
        self.assertTrue(nominate.directory_due(["New"], prior, today=DAY))
        prior["entries"]["new"] = {"status": "hypothesis", "checkedAt": DAY.isoformat(),
                                   "directoryReviewHints": None}
        self.assertFalse(nominate.directory_due(["New"], prior, today=DAY))
        self.assertTrue(nominate.directory_due(["New"], prior, today=DAY+timedelta(days=30)))
        prior["entries"]["new"].pop("directoryReviewHints")
        self.assertTrue(nominate.directory_due(["New"], prior, today=DAY))
        self.assertFalse(nominate.directory_due(["Collision", "Collisión"], prior, today=DAY))
