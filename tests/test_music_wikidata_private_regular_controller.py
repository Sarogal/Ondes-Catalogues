"""Private regular lane dispatch: committed Git fixtures, simulated service."""
import unittest
from unittest.mock import patch

from scripts import music_wikidata_private_regular_controller as controller
import test_music_wikidata_first_batch_controller as fixtures

NOW = fixtures.NOW


class PrivateRegularControllerTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FirstBatchControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.base = self.f.base

    def execute(self, mode="preview", now=NOW):
        return controller.run(self.f.public,self.f.public_base,self.f.repo,self.base,
                              clock=lambda:now,mode=mode)

    def plan(self, lane):
        result = controller.preview.run(self.f.public,self.f.public_base,
                                        self.f.repo,self.base,now=NOW)
        return dict(result,status="would_select",lane=lane,blockers=[],nameAction="directory" if lane=="name_research" else None)

    def assert_unchanged(self):
        self.assertEqual(controller.recovery.remote.remote_head(self.f.repo),self.base)
        self.assertEqual(controller.recovery.remote.remote_head(self.f.public),self.f.public_base)

    def test_preview_never_reserves_or_executes(self):
        for lane in controller.LANES:
            with patch.object(controller.preview,"run",return_value=self.plan(lane)), \
                 patch.object(controller.recovery.remote,"acquire") as acquire, \
                 patch.object(controller.discovery,"execute") as discover, \
                 patch.object(controller.names,"execute") as names:
                result = self.execute()
                self.assertEqual(result["status"],"would_execute")
                self.assertEqual(result["lane"],lane)
                self.assertFalse(result["reservationWritten"])
                acquire.assert_not_called()
                discover.assert_not_called()
                names.assert_not_called()
            self.assert_unchanged()

    def test_other_lane_never_falls_back(self):
        for lane in ("reciprocal_admission","batch_qualification"):
            with patch.object(controller.preview,"run",return_value=self.plan(lane)), \
                 patch.object(controller.recovery.remote,"acquire") as acquire:
                self.assertEqual(self.execute("execute")["status"],"other_lane")
                acquire.assert_not_called()
            self.assert_unchanged()

    def test_active_or_expired_reservation_precedes_dispatch(self):
        receipt = controller.recovery.remote.acquire(self.f.repo,self.base,"discovery",
                                                    now=NOW,external_hold_until=0)
        self.assertIsNotNone(receipt)
        self.base = controller.recovery.remote.remote_head(self.f.repo)
        with patch.object(controller.preview,"run") as plan:
            self.assertEqual(self.execute("execute",NOW+3599)["status"],"held")
            result = self.execute("execute",NOW+3600)
            self.assertEqual(result["status"],"would_recover")
            self.assertEqual(result["recovery"],"shared_only")
            plan.assert_not_called()
        self.assert_unchanged()

    def test_plan_change_does_not_spend_quota(self):
        with patch.object(controller.preview,"run",side_effect=[
                self.plan("discovery"),self.plan("name_research")]), \
             patch.object(controller.recovery.remote,"acquire") as acquire:
            self.assertEqual(self.execute("execute")["status"],"plan_changed")
            acquire.assert_not_called()
        self.assert_unchanged()

    def complete(self, lane, outcome):
        def adapter(receipt, public, public_base, *, clock):
            self.assertEqual(receipt._ticket["lane"],lane)
            self.assertEqual(controller.recovery.remote.remote_head(self.f.repo),receipt._base)
            return receipt.execute(lambda:(outcome,7200),clock=clock)
        selected = controller.discovery if lane=="discovery" else controller.names
        other = controller.names if lane=="discovery" else controller.discovery
        with patch.object(controller.preview,"run",return_value=self.plan(lane)), \
             patch.object(selected,"execute",side_effect=adapter) as run, \
             patch.object(other,"execute") as unused:
            result = self.execute("execute")
            run.assert_called_once()
            unused.assert_not_called()
        self.assertEqual(result["status"],"completed")
        self.assertTrue(result["reservationWritten"])
        self.assertFalse(result["eventPublicationAllowed"])
        head = controller.recovery.remote.remote_head(self.f.repo)
        self.assertEqual(controller.preview.git_store.git(self.f.repo,"rev-list","--count",
                                  self.base+".."+head).strip(),b"2")
        state = controller.recovery.preflight.shared.load(self.f.repo,head)[0]
        self.assertIsNone(state["reservation"])
        self.assertEqual(state["nextAllowedAt"],NOW+7200)
        self.assertEqual(controller.recovery.remote.remote_head(self.f.public),self.f.public_base)
        return result

    def test_discovery_uses_one_persisted_lease(self):
        result = self.complete("discovery",{"status":"service_held","eventPublicationAllowed":False})
        self.assertEqual(result["discoveryOutcome"],"service_held")

    def test_names_uses_one_persisted_lease(self):
        result = self.complete("name_research",{"namesChecked":2,"serviceHeld":True,
                                               "eventPublicationAllowed":False})
        self.assertEqual(result["namesChecked"],2)
        self.assertTrue(result["serviceHeld"])

    def test_interruption_preserves_lease_and_never_switches_lane(self):
        with patch.object(controller.preview,"run",return_value=self.plan("discovery")), \
             patch.object(controller.discovery,"execute",side_effect=RuntimeError("fixture")) as run, \
             patch.object(controller.names,"execute") as names:
            with self.assertRaises(RuntimeError):
                self.execute("execute")
            self.base = controller.recovery.remote.remote_head(self.f.repo)
            self.assertEqual(self.execute("execute")["status"],"held")
            run.assert_called_once()
            names.assert_not_called()
        self.assertEqual(controller.recovery.preflight.shared.load(self.f.repo,self.base)[0]
                         ["reservation"]["lane"],"discovery")


    def test_targeted_uses_existing_nominal_lease_only(self):
        plan = dict(self.plan("name_research"), nameAction="targeted")
        def adapter(receipt, public, public_base, *, clock):
            self.assertEqual(receipt._ticket["lane"], "name_research")
            return receipt.execute(lambda:({"targetedOutcome":"admission_proposed",
                     "admissionsAdded":1,"serviceHeld":False,
                     "eventPublicationAllowed":False}, 0), clock=clock)
        with patch.object(controller.preview,"run",return_value=plan), \
             patch.object(controller.targeted,"execute",side_effect=adapter) as run, \
             patch.object(controller.names,"execute") as unused:
            result = self.execute("execute")
            run.assert_called_once()
            unused.assert_not_called()
        self.assertEqual(result["admissionsAdded"],1)
        self.assertTrue(result["reservationWritten"])

    def test_name_action_change_refuses_before_reservation(self):
        plan = self.plan("name_research")
        with patch.object(controller.preview,"run",side_effect=[plan,
                dict(plan,nameAction="targeted")]), \
             patch.object(controller.recovery.remote,"acquire") as acquire:
            self.assertEqual(self.execute("execute")["status"],"plan_changed")
            acquire.assert_not_called()
        self.assert_unchanged()

    def test_booking_uses_one_existing_name_lease_never_directory_fallback(self):
        plan = dict(self.plan("name_research"), nameAction="booking_roster")
        def adapter(receipt, public, public_base, *, clock):
            self.assertEqual(receipt._ticket["lane"], "name_research")
            return receipt.execute(lambda: ({"bookingProfilesObserved":0,
                "bookingSnapshotsAdded":0,"serviceHeld":True,
                "eventPublicationAllowed":False},7200), clock=clock)
        with patch.object(controller.preview,"run",return_value=plan), \
             patch.object(controller.booking,"execute",side_effect=adapter) as run, \
             patch.object(controller.names,"execute") as unused:
            result = self.execute("execute")
            run.assert_called_once()
            unused.assert_not_called()
        self.assertTrue(result["reservationWritten"])
        self.assertTrue(result["serviceHeld"])
        self.assertEqual(result["bookingSnapshotsAdded"],0)

    def test_wacken_uses_one_existing_name_lease_never_directory_fallback(self):
        plan = dict(self.plan("name_research"), nameAction="wacken_ticket")
        def adapter(receipt, public, public_base, *, clock):
            self.assertEqual(receipt._ticket["lane"], "name_research")
            return receipt.execute(lambda: ({"wackenCardsObserved":0,
                "wackenSnapshotsAdded":0,"serviceHeld":True,
                "eventPublicationAllowed":False,"sourceAuthenticated":False,"admissionsAdded":0},7200), clock=clock)
        with patch.object(controller.preview,"run",return_value=plan), \
             patch.object(controller.wacken,"execute",side_effect=adapter) as run, \
             patch.object(controller.names,"execute") as unused:
            result = self.execute("execute")
            run.assert_called_once()
            unused.assert_not_called()
        self.assertTrue(result["reservationWritten"])
        self.assertTrue(result["serviceHeld"])
        self.assertEqual(result["wackenSnapshotsAdded"],0)

    def test_country_only_uses_one_existing_logo_lease_and_separate_metrics(self):
        plan = dict(self.plan("name_research"), nameAction="logo_backfill")
        def adapter(receipt, public, public_base, *, clock):
            self.assertEqual(receipt._ticket["lane"], "name_research")
            return receipt.execute(lambda: ({"logoBackfillChecked":0,
                "logoBackfillFound":0,"countryOnlyChecked":7,"serviceHeld":False,
                "eventPublicationAllowed":False},0), clock=clock)
        with patch.object(controller.preview,"run",return_value=plan), \
             patch.object(controller.logos,"execute",side_effect=adapter) as run, \
             patch.object(controller.names,"execute") as unused:
            result = self.execute("execute")
            run.assert_called_once()
            unused.assert_not_called()
        self.assertTrue(result["reservationWritten"])
        self.assertFalse(result["serviceHeld"])
        self.assertEqual(result["countryOnlyChecked"],7)
        self.assertEqual(result["logoBackfillFound"],0)
        self.assertFalse(result["eventPublicationAllowed"])

    def test_summer_breeze_uses_one_existing_name_lease_never_directory_fallback(self):
        plan = dict(self.plan("name_research"), nameAction="summer_breeze")
        def adapter(receipt, public, public_base, *, clock):
            self.assertEqual(receipt._ticket["lane"], "name_research")
            return receipt.execute(lambda: ({"summerBreezeCardsObserved":0,
                "summerBreezeSnapshotsAdded":0,"serviceHeld":True,
                "eventPublicationAllowed":False,"sourceAuthenticated":False,"admissionsAdded":0},7200), clock=clock)
        with patch.object(controller.preview,"run",return_value=plan), \
             patch.object(controller.summer_breeze,"execute",side_effect=adapter) as run, \
             patch.object(controller.names,"execute") as unused:
            result = self.execute("execute")
            run.assert_called_once()
            unused.assert_not_called()
        self.assertTrue(result["reservationWritten"])
        self.assertTrue(result["serviceHeld"])
        self.assertEqual(result["summerBreezeSnapshotsAdded"],0)
