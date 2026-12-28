"""Static edition research is fresh, collision-safe, and never an admission."""
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

from scripts import music_wacken_roster_nominations as nominate
from scripts import music_booking_roster_nominations as booking
from scripts import music_wacken_private_research as memory
from scripts import music_wacken_ticket_preview as reader
from scripts import music_wacken_lineup_preview as rolling
from test_music_wacken_ticket_preview import DAY, page
import test_music_wikidata_remote_lease as fixtures


class Index:
    def lookup(self, name):
        return {"status": {"Band 0":"accepted_identity_candidate",
                           "Band 1":"known_not_accepted",
                           "Band 2":"ambiguous"}.get(name,"unknown")}


def state(document=None, *, day=DAY, prior=None):
    return memory.observe(prior if prior is not None else memory.empty(),
                          source=reader.SOURCE, edition=reader.EDITION,
                          observed_on=day, today=day,
                          document=page() if document is None else document)


class WackenNominationTests(TestCase):
    def test_unknown_only_and_latest_source_inventory(self):
        first = state()
        names = nominate.names(first,today=DAY,name_index=Index())
        self.assertEqual(len(names),92)
        self.assertNotIn("Band 0",names)
        self.assertNotIn("Band 1",names)
        self.assertNotIn("Band 2",names)
        self.assertIn("Band 3",names)
        day = DAY+timedelta(days=1)
        second = state(page().replace(b"Band 3",b"New Artist"),day=day,prior=first)
        names = nominate.names(second,today=day,name_index=Index())
        self.assertIn("New Artist",names)
        self.assertNotIn("Band 3",names)
        self.assertEqual(nominate.names(second,today=day+timedelta(days=31),name_index=Index()),[])

    def test_same_day_disagreement_and_rolling_memory_held(self):
        first = state()
        second = state(page().replace(b"Band 3",b"New Artist"),prior=first)
        self.assertEqual(nominate.names(second,today=DAY,name_index=Index()),[])
        roll = memory.observe(memory.empty(),source=rolling.SOURCE,edition=2027,
                              observed_on=DAY,today=DAY,
                              document=b'<a href="#/bandfilter/one#artistdetail"><h5 class="card-title text-center">One</h5></a>')
        self.assertEqual(nominate.names(roll,today=DAY,name_index=Index()),[])

    def test_combined_budget_and_collisions(self):
        labels = booking.combined_labels(["Shared","Accént","Old","Old"],
                                         ["Shared","Accent","Wacken","Old"])
        self.assertEqual(labels,["Shared","Wacken"])
        ordinary = [(0,0,i,str(i),"Other") for i in range(24)]
        nominated = [(4,0,i,str(i+100),label) for i,label in enumerate(labels)]
        self.assertEqual(len(booking.insert_queue(ordinary,nominated,limit=24)[:24]),24)
        self.assertEqual(booking.insert_queue([],nominated,limit=24),nominated)

    def test_committed_snapshot_reaches_pinned_authority(self):
        f = fixtures.RemoteLeaseTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        path = f.repo / nominate.storage.TARGET
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(nominate.storage.git_store.encode(state()))
        f.git(f.repo,"add","-A")
        f.git(f.repo,"commit","-m","fixture Wacken observation")
        f.git(f.repo,"push","origin","main")
        base = nominate.storage.git_store.git(f.repo,"rev-parse","HEAD").decode().strip()
        with patch.object(booking,"committed_index",return_value=Index()) as authority:
            labels = nominate.committed_names("public","pinned",f.repo,base,today=DAY,archive=None)
        authority.assert_called_once_with("public","pinned",f.repo,base,today=DAY,archive=None)
        self.assertIn("Band 3",labels)
        self.assertNotIn("Band 0",labels)
        self.assertEqual(f.git(f.repo,"status","--porcelain").strip(),b"")

    def test_actual_directory_shared_budget_without_admission(self):
        from automation.concerts import open_world_wikidata as directory
        registry = {"schema":"grossesondes.concert.intake.v1","items":{}}
        with patch.object(directory,"research",return_value={"status":"not_found"}) as research:
            out = directory.build(registry,DAY,booking_names=["Agency"],
                                  wacken_names=["Wacken"],request=lambda _:None)
        self.assertEqual(out["namesChecked"],2)
        self.assertEqual(set(out["entries"]),{"agency","wacken"})
        self.assertEqual(research.call_count,2)
        self.assertFalse(out["publicationAllowed"])
        self.assertEqual(out["approvalsProposed"],0)
        self.assertTrue(all(entry["identityVerified"] is False for entry in out["entries"].values()))
