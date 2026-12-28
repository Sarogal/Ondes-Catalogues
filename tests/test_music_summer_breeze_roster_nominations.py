"""Programme nominations never bypass identity, freshness or review budgets."""
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

from scripts import music_summer_breeze_roster_nominations as nominate
from scripts import music_booking_roster_nominations as booking
from scripts import music_summer_breeze_private_research as memory
from scripts import music_summer_breeze_preview as reader
from test_music_summer_breeze_preview import TODAY as DAY, page
import test_music_wikidata_remote_lease as fixtures


class Index:
    def lookup(self, name):
        return {"status":{"Band 2":"accepted_identity_candidate",
                          "Band 3":"known_not_accepted",
                          "Band 4":"ambiguous"}.get(name,"unknown")}


def state(document=None, *, day=DAY, prior=None):
    return memory.observe(prior if prior is not None else memory.empty(),
                          source=reader.SOURCE,edition=reader.EDITION,
                          observed_on=day,today=day,
                          document=page() if document is None else document)


class SummerBreezeNominationTests(TestCase):
    def test_unknown_only_and_latest_source_inventory(self):
        first = state()
        names = nominate.names(first,today=DAY,name_index=Index())
        self.assertEqual(len(names),88)
        for label in ("Band 2","Band 3","Band 4"):
            self.assertNotIn(label,names)
        self.assertIn("Band 5",names)
        day = DAY+timedelta(days=1)
        second = state(page().replace(b"Band 5</a>",b"New Artist</a>"),day=day,prior=first)
        names = nominate.names(second,today=day,name_index=Index())
        self.assertIn("New Artist",names)
        self.assertNotIn("Band 5",names)
        self.assertEqual(nominate.names(second,today=day+timedelta(days=31),name_index=Index()),[])

    def test_same_day_disagreement_is_held(self):
        first = state()
        second = state(page().replace(b"Band 5</a>",b"New Artist</a>"),prior=first)
        self.assertEqual(nominate.names(second,today=DAY,name_index=Index()),[])

    def test_multiple_days_same_profile_once_but_different_profiles_withheld(self):
        # Band 5 occurs again on a different day with the same profile.
        twice = page().replace(b"artist-8/\">Band 8", b"artist-5/\">Band 5")
        labels = nominate.names(state(twice),today=DAY,name_index=Index())
        self.assertEqual(labels.count("Band 5"),1)
        self.assertNotIn("Band 8",labels)
        conflicted = page().replace(b"Band 8</a>",b"Band 5</a>")
        self.assertNotIn("Band 5",nominate.names(state(conflicted),today=DAY,name_index=Index()))

    def test_three_sources_shared_budget_and_collision(self):
        labels = booking.combined_labels(["Shared","Accént","Agency"],
                                         ["Shared","Accent","Wacken"],
                                         ["Shared","Summer"])
        self.assertEqual(labels,["Agency","Shared","Summer","Wacken"])
        from automation.concerts import open_world_wikidata as directory
        registry = {"schema":"grossesondes.concert.intake.v1","items":{}}
        with patch.object(directory,"research",return_value={"status":"not_found"}) as research:
            out=directory.build(registry,DAY,booking_names=["Agency"],
                                wacken_names=["Wacken"],summer_breeze_names=["Summer"],
                                request=lambda _:None)
        self.assertEqual(out["namesChecked"],2)
        self.assertEqual(research.call_count,2)
        self.assertEqual(out["approvalsProposed"],0)
        self.assertFalse(out["publicationAllowed"])

    def test_pinned_committed_memory_and_no_local_mutation(self):
        f = fixtures.RemoteLeaseTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        path = f.repo / nominate.storage.TARGET
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(nominate.storage.git_store.encode(state()))
        f.git(f.repo,"add","-A")
        f.git(f.repo,"commit","-m","fixture Summer Breeze observation")
        f.git(f.repo,"push","origin","main")
        base = nominate.storage.git_store.git(f.repo,"rev-parse","HEAD").decode().strip()
        with patch.object(booking,"committed_index",return_value=Index()) as authority:
            labels = nominate.committed_names("public","pinned",f.repo,base,today=DAY,archive=None)
        authority.assert_called_once_with("public","pinned",f.repo,base,today=DAY,archive=None)
        self.assertIn("Band 5",labels)
        self.assertNotIn("Band 2",labels)
        self.assertEqual(f.git(f.repo,"status","--porcelain").strip(),b"")
