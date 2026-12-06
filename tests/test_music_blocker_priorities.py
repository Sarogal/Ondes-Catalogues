"""Scheduling only: both musical buckets, date dedup and ambiguity guards."""
import copy
import unittest

from scripts import music_blocker_priorities as priority
from scripts import musicbrainz_batch_selection as selection
from scripts import musicbrainz_batch_pilot as pilot
from test_musicbrainz_batch_selection import BatchSelectionTests, DAY, NOW, Q, Q2, M, N
from test_music_targeted_admission_plan import lead


def intake(*rows):
    return {"schema":"grossesondes.concert.intake.v1",
            "items":{str(i):row for i,row in enumerate(rows)}}


class BlockerPriorityTests(unittest.TestCase):
    def setUp(self):
        self.f = BatchSelectionTests()
        self.f.setUp()
        self.name = self.f.checkpoint["research"]["wikidataCandidates"][Q]["labels"][0]

    def test_two_buckets_count_distinct_dates_and_exclude_nonmusical(self):
        registry = intake(lead(self.name),lead(self.name),
                          lead(self.name,"2027-02-02",reviewBucket="genre_tag_review"),
                          lead(self.name,"2027-03-02",reviewBucket="venue_unknown"),
                          lead(self.name,"2027-04-02",cancellationNotice=True))
        before=copy.deepcopy(registry)
        self.assertEqual(priority.by_qid(self.f.checkpoint,registry,today=DAY)[Q][0],2)
        self.assertEqual(registry,before)

    def test_exact_name_collision_does_not_increase_priority(self):
        checkpoint=copy.deepcopy(self.f.checkpoint)
        checkpoint["research"]["wikidataCandidates"][Q2]["labels"].append(self.name.upper())
        self.assertNotIn(Q,priority.by_qid(checkpoint,intake(lead(self.name)),today=DAY))
        self.assertNotIn(Q2,priority.by_qid(checkpoint,intake(lead(self.name)),today=DAY))

    def test_live_blocker_precedes_general_cc0_seed_but_exclusions_win(self):
        f=self.f
        kw=dict(now=NOW,expected_sha=f.sha,limit=1)
        args=(f.memory,f.checkpoint,f.reciprocal,f.single)
        self.assertEqual(selection.select(*args,**kw)[0]["wikidataId"],Q2)
        registry=intake(lead(self.name))
        self.assertEqual(selection.select(*args,**kw,intake=registry)[0]["wikidataId"],Q)
        self.assertEqual(selection.select(*args,**kw,intake=registry,
                         excluded_keys={pilot.scheduler.pair_key(Q,M)})[0]["wikidataId"],Q2)

    def test_prior_qualified_is_excluded_before_limited_pool(self):
        f=self.f
        state=pilot.empty()
        state.update(day=DAY.isoformat(),dailyRequests=0,
                     attempts={pilot.scheduler.pair_key(Q2,N):{"status":"qualified","retryAt":NOW}})
        _,ticket=pilot.reserve(state,f.memory,f.checkpoint,f.reciprocal,f.single,
                    now=NOW,expected_sha=f.sha,intake=intake(lead(self.name)))
        self.assertEqual(ticket["keys"],[pilot.scheduler.pair_key(Q,M)])
