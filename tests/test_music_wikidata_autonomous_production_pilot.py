"""Production pilot safety and aggregate reporting contracts."""
from pathlib import Path
import unittest

from scripts import music_wikidata_production_report as report

ROOT=Path(__file__).resolve().parents[1]
WORKFLOW=ROOT/".github/workflows/music-wikidata-autonomous-production-pilot.yml"


def base(action="none",status="not_due",**fields):
    return dict({"mode":"execute","action":action,"status":status,
                 **dict.fromkeys(report.rehearsal.FLAGS,False)},**fields)


class ProductionReportTests(unittest.TestCase):
    def test_idle_and_recovery(self):
        for result in (base(),base(status="held"),
                       base("private_recovery","recovered",reservationRecovered=True),
                       base("reciprocal_recovery","recovered",reservationRecovered=True)):
            self.assertEqual(report.validate(result),result)

    def test_refresh_and_qualification(self):
        for result in (base("archive_refresh","refreshed",archiveAuthenticated=True,
                            historyWritten=True,changedFiles=2),
                       base("archive_refresh","unchanged",archiveAuthenticated=True,changedFiles=0),
                       base("batch_qualification","completed",archiveAuthenticated=True,
                            reservationWritten=True,candidateCount=200,qualifiedProofCount=180),
                       base("batch_qualification","held",archiveAuthenticated=True,
                            reservationWritten=True,candidateCount=20,qualifiedProofCount=0),
                       base("batch_qualification","not_due",candidateCount=0,qualifiedProofCount=0)):
            self.assertEqual(report.validate(result),result)

    def test_bulk_admission_metric_is_bounded_by_fresh_qualified_proofs(self):
        result = base("batch_qualification","completed",archiveAuthenticated=True,
                      reservationWritten=True,candidateCount=200,qualifiedProofCount=180,
                      durableAdmissionsAdded=150)
        self.assertEqual(report.validate(result),result)
        for value in (181,-1,True):
            with self.assertRaises(ValueError):
                report.validate(dict(result,durableAdmissionsAdded=value))

    def test_bulk_refresh_and_batch_report_bounds(self):
        result=base("batch_qualification","completed",archiveAuthenticated=True,
                    historyWritten=True,changedFiles=2,reservationWritten=True,
                    candidateCount=200,qualifiedProofCount=180,durableAdmissionsAdded=150)
        self.assertEqual(report.validate(result),result)
        for changes in ({"changedFiles":0},{"changedFiles":3},{"changedFiles":True},
                        {"archiveAuthenticated":False},{"reservationRecovered":True},
                        {"historyWritten":False}):
            with self.assertRaises(ValueError):
                report.validate(dict(result,**changes))

    def test_regular_and_reciprocal(self):
        for result in (base("discovery","completed",reservationWritten=True,
                            discoveryOutcome=next(iter(report.discovery.OUTCOMES))),
                       base("name_research","completed",reservationWritten=True,
                            namesChecked=1,serviceHeld=True),
                       base("reciprocal_admission","accepted",reservationWritten=True,admittedArtists=1,
                            durableAdmissionsAdded=1),
                       base("reciprocal_admission","held"),base("discovery","plan_changed")):
            self.assertEqual(report.validate(result),result)

    def test_reciprocal_total_is_not_cycle_delta(self):
        for status in ("unconfirmed","held","pilot_not_qualified","not_due_or_already_known","accepted"):
            added = int(status == "accepted")
            result = base("reciprocal_admission",status,reservationWritten=True,
                          admittedArtists=483,durableAdmissionsAdded=added)
            self.assertEqual(report.validate(result),result)
            for value in (1-added,483,-1,True):
                with self.assertRaises(ValueError):
                    report.validate(dict(result,durableAdmissionsAdded=value))
            without_delta = dict(result)
            del without_delta["durableAdmissionsAdded"]
            with self.assertRaises(ValueError):
                report.validate(without_delta)
        with self.assertRaises(ValueError):
            report.validate(base("reciprocal_admission","accepted",reservationWritten=True,
                                 admittedArtists=0,durableAdmissionsAdded=1))

    def test_refuse_arbitrary_information_and_publication(self):
        for result in (base(privateName="secret"),base(eventPublicationAllowed=True),
                       base("discovery","completed",reservationWritten=True,discoveryOutcome="private"),
                       base("reciprocal_admission","accepted",reservationWritten=True,
                            admittedArtists=1,durableAdmissionsAdded=1,artist="private")):
            with self.assertRaises(ValueError):
                report.validate(result)

    def test_reject_contradictory_actions(self):
        for result in (base("private_recovery","recovered",reservationRecovered=True,
                            reservationWritten=True),
                       base("archive_refresh","refreshed",historyWritten=True,changedFiles=2),
                       base("batch_qualification","held",archiveAuthenticated=True,
                            reservationWritten=True,candidateCount=20,qualifiedProofCount=1),
                       base("batch_qualification","completed",archiveAuthenticated=True,
                            reservationWritten=True,candidateCount=201,qualifiedProofCount=200),
                       base("name_research","completed",reservationWritten=True,namesChecked=-1,
                            serviceHeld=False)):
            with self.assertRaises(ValueError):
                report.validate(result)


class ProductionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text=WORKFLOW.read_text(encoding="utf-8")

    def test_manual_explicit_mode_and_lock_order(self):
        self.assertIn("workflow_dispatch:",self.text)
        self.assertIn("schedule:",self.text)
        self.assertEqual(self.text.count("- cron:"),1)
        self.assertIn("- cron: '49 */2 * * *'",self.text)
        self.assertIn("default: no-operation",self.text)
        self.assertIn("inputs.confirmation == 'execute-one-cycle'",self.text)
        self.assertIn("vars.GROSSES_ONDES_MUSIC_COMMON_MODE == 'autonomous'",self.text)
        self.assertIn('test "$MUSIC_COMMON_MODE" = \'autonomous\'',self.text)
        self.assertLess(self.text.index("group: grossesondes-concerts-public-private-intake"),
                        self.text.index("group: ondes-cloud-publication"))
        self.assertEqual(self.text.count("cancel-in-progress: false"),2)

    def test_schedule_requires_independent_explicit_opt_in(self):
        guard=self.text.split("  qualify:",1)[1].split("    permissions:",1)[0]
        self.assertIn("vars.GROSSES_ONDES_MUSIC_COMMON_MODE == 'autonomous' &&",guard)
        self.assertIn("(github.event_name == 'schedule' && vars.GROSSES_ONDES_MUSIC_AUTONOMOUS_SCHEDULE_ENABLED == 'enabled')",guard)
        self.assertIn("(github.event_name == 'workflow_dispatch' && inputs.confirmation == 'execute-one-cycle')",guard)
        self.assertIn("SCHEDULE_ENABLED: ${{ vars.GROSSES_ONDES_MUSIC_AUTONOMOUS_SCHEDULE_ENABLED }}",self.text)
        self.assertIn("schedule) test \"$SCHEDULE_ENABLED\" = 'enabled' ;;",self.text)
        self.assertIn("test \"$MANUAL_CONFIRMATION\" = 'execute-one-cycle'",self.text)
        self.assertLess(self.text.index('case "$CYCLE_TRIGGER" in'),
                        self.text.index('PRIVATE_HEADER="$(printf'))

    def test_scheduled_hours_cover_all_regular_lane_preferences(self):
        hours=range(0,24,2)
        self.assertEqual(len(hours),12)
        self.assertEqual({hour%3 for hour in hours},{0,1,2})
        self.assertTrue(all(b-a>=2 for a,b in zip(hours,list(hours)[1:])))

    def test_drain_check_before_private_access(self):
        drain=self.text.index("Vérifier les anciens consommateurs et écrivains")
        self.assertLess(drain,self.text.index("repository: Sarogal/GrossesOndes"))
        for name in ("grossesondes-concerts-private-intake-on-public-runners.yml",
                     "music-international-publisher-pilot.yml","music-wikidata-first-batch.yml",
                     "musicbrainz-artist-dump-pilot.yml","music-pilot-memory-bootstrap.yml"):
            self.assertIn(name,self.text[drain:self.text.index("repository: Sarogal/GrossesOndes")])
        self.assertIn("queued in_progress waiting pending requested",self.text)
        self.assertIn("Ancien workflow $workflow ($status, $count",self.text)

    def test_read_only_preflight_before_write_credentials(self):
        self.assertEqual(self.text.count("GROSSES_ONDES_INTAKE_WRITE_TOKEN"),2)
        self.assertEqual(self.text.count("persist-credentials: false"),2)
        self.assertLess(self.text.index('mode="preview"'),
                        self.text.index("GROSSES_ONDES_INTAKE_WRITE_TOKEN"))
        self.assertIn("if: steps.precheck.outputs.archive_due == 'true'",self.text)
        self.assertIn("if: steps.precheck.outputs.action_due == 'true'",self.text)
        self.assertEqual(self.text.count('mode="execute"'),1)
        self.assertIn("unset INTAKE_PUSH_TOKEN PUBLISHER_PUSH_TOKEN",self.text)
        self.assertIn("GIT_CONFIG_KEY_0='http.https://github.com/Sarogal/GrossesOndes.extraheader'",self.text)
        self.assertIn("GIT_CONFIG_KEY_1='http.https://github.com/Sarogal/Ondes-Catalogues.extraheader'",self.text)

    def test_optional_slot_guard_before_all_musical_io(self):
        precheck=self.text.index('mode="preview"')
        claim=self.text.index("id: slot_claim")
        archive=self.text.index("Préparer le trousseau officiel")
        execute=self.text.index("Exécuter un seul cycle protégé")
        self.assertTrue(precheck < claim < archive < execute)
        self.assertIn("GROSSES_ONDES_MUSIC_SLOT_GUARD_ENABLED",self.text)
        self.assertIn("enabled) echo 'enabled=true'",self.text)
        self.assertIn("''|disabled) echo 'enabled=false'",self.text)
        self.assertIn("if: steps.slot_mode.outputs.enabled == 'true' && steps.precheck.outputs.action_due == 'true'",self.text)
        condition="(steps.slot_mode.outputs.enabled == 'false' || steps.slot_claim.outputs.confirmed == 'true')"
        self.assertEqual(self.text.count(condition),2)
        self.assertIn('test "$SLOT_CONFIRMED" = \'true\'',self.text)
        self.assertIn('test "$(git -C ../confidential rev-parse HEAD)" = "$SLOT_BASE"',self.text)
        self.assertIn('gh api --method GET "repos/Sarogal/Ondes-Catalogues/actions/runs/$GITHUB_RUN_ID"',self.text)
        self.assertIn('attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])',self.text)
        self.assertIn('verify_current("../confidential", os.environ["SLOT_BASE"]',self.text)
        self.assertLess(self.text.index("verify_current("),self.text.index('mode="execute"'))
        self.assertNotIn("GROSSES_ONDES_INTAKE_WRITE_TOKEN",self.text[archive:execute])
        self.assertIn("automation/concerts/intake/music-autonomous-slot-guard.json",self.text)
        self.assertNotIn("actions: write",self.text)
        self.assertNotIn("gh workflow run",self.text)

    def test_catchup_requires_all_opt_ins_and_exact_slot(self):
        guard=self.text.split("  qualify:",1)[1].split("    permissions:",1)[0]
        catchup=guard.split("inputs.confirmation == 'execute-catchup-slot'",1)[1].split(") ||",1)[0]
        for name in ("AUTONOMOUS_SCHEDULE","SLOT_GUARD","RECOVERY"):
            self.assertIn("vars.GROSSES_ONDES_MUSIC_"+name+"_ENABLED == 'enabled'",catchup)
        self.assertIn("inputs.recovery_slot != ''",catchup)
        self.assertEqual(self.text.count('recovery_slot=os.environ["RECOVERY_SLOT"] or None'),2)
        self.assertEqual(self.text.count('test "$RECOVERY_ENABLED" = \'enabled\''),3)
        self.assertIn('"wrong_or_early_recovery_slot"',self.text)
        self.assertNotIn("actions: write",self.text)

    def test_failure_logs_fixed_stage_without_raw_exception(self):
        self.assertIn('"observe_stage":observe_stage',self.text)
        self.assertIn("if stage in cycle.STAGES:",self.text)
        self.assertIn("grep -Ex 'music_stage=(archive_fetch|archive_refresh|batch_qualification|regular_lane|reciprocal_admission)'",self.text)
        self.assertLess(self.text.index("grep -Ex 'music_stage="),
                        self.text.index("::error::Cycle refusé ou interrompu"))
        self.assertNotIn('cat "$RUNNER_TEMP/production-error.log"',self.text)

    def test_no_raw_output_or_artifact(self):
        self.assertNotIn("upload-artifact",self.text)
        self.assertNotIn("git push",self.text)
        self.assertNotIn('cat "$RUNNER_TEMP',self.text)
        self.assertIn("music_wikidata_production_report import validate",self.text)
        self.assertIn('"observe_hold":observe_hold',self.text)
        self.assertIn("reason in HOLD_REASONS",self.text)
        self.assertIn("grep -Ex 'hold_reason=",self.text)
        cleanup=self.text.split("- name: Nettoyage",1)[1]
        self.assertIn("if: always()",cleanup)
        for name in ("production-precheck-error.log","production-error.log","production-keyring.log"):
            self.assertIn(name,cleanup)
