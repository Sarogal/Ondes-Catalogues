"""Qualification hints may prioritize independent review, never grant admission."""
import copy
import unittest

from scripts import music_wikidata_qualified_handoff as handoff
from scripts import music_wikidata_common_planner as planner
from scripts import music_international_admission_contract as contract
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_music_international_admission_contract import WD, MB, external, Q, M
import test_music_wikidata_reciprocal_controller as fixtures
import test_music_international_admission_scheduler as admission

NOW=fixtures.NOW
S=handoff.scheduler
OTHER=admission.OTHER
PAIR={"wikidataId":Q,"musicbrainzId":M}


def envelope(q=Q,m=M,now=NOW):
    wd,mb=copy.deepcopy((WD,MB))
    wd["id"]=q
    wd["claims"]["P434"]=[external(m)]
    mb["id"]=m
    mb["relations"][0]["url"]["resource"]=contract.WIKIDATA+q
    proof=contract.verify(wd,mb,expected_qid=q,expected_mbid=m,genre_attested=genre)
    day=S.day_for(now).isoformat()
    result=handoff.store.empty()
    result["pilot"].update(day=day,dailyRequests=1,
                           nextAllowedAt=now,attempts={
        S.pair_key(q,m):{"status":"qualified","retryAt":now}})
    result["reports"][day]={"schema":handoff.store.REPORT_SCHEMA,
        "sourceSha256":"a"*64,"archiveDate":day,"observedOn":day,
        "candidatePairs":1,"rowsScanned":1,"identityMatches":1,
        "qualifiedProofCount":1,"unconfirmedCount":0,"privateProofs":[proof],
        "requiresEditorialAdmission":True,"eventPublicationAllowed":False,
        "commercialReuseCleared":False}
    handoff.store.validate(result)
    return result


class QualifiedHandoffTests(unittest.TestCase):
    def test_empty_registry_requires_independent_qualification_hint(self):
        state=S.empty()
        self.assertEqual(handoff.choose([PAIR],handoff.store.empty(),state,now=NOW),([],False))
        memory=envelope()
        before=copy.deepcopy((state,memory))
        self.assertEqual(handoff.choose([PAIR],memory,state,now=NOW),([PAIR],True))
        self.assertEqual((state,memory),before)

    def test_historical_qualification_still_requires_current_match(self):
        memory=envelope(now=NOW-30*86400)
        self.assertEqual(handoff.choose([],memory,S.empty(),now=NOW),([],False))
        self.assertEqual(handoff.choose([PAIR],memory,S.empty(),now=NOW),([PAIR],True))

    def test_revocation_retry_and_conflicting_links_are_not_bypassed(self):
        memory=envelope()
        state=S.empty()
        state["admissions"]["revokedWikidataIds"]=[Q]
        self.assertEqual(handoff.choose([PAIR],memory,state,now=NOW),([],False))
        state=S.empty()
        state["attempts"][S.pair_key(Q,M)]={"status":"unconfirmed","retryAt":NOW+1}
        self.assertEqual(handoff.choose([PAIR],memory,state,now=NOW),([],False))
        state=S.empty()
        other=dict(PAIR,musicbrainzId=OTHER["musicbrainzId"])
        self.assertEqual(handoff.choose([PAIR,other],memory,state,now=NOW),([],False))

    def admitted_state(self):
        state,ticket=admission.reserve(S.empty(),[admission.HINT],now=NOW-120)
        return admission.complete(state,ticket,admission.Transport(),now=NOW-120)

    def test_concert_blocker_precedes_qualified_artist_without_dates_after_bootstrap(self):
        state=self.admitted_state()
        qualified=dict(OTHER,blockedDates=0)
        blocker={"wikidataId":"Q98766",
                 "musicbrainzId":"12345678-1234-4234-8234-123456789abe",
                 "blockedDates":8}
        memory=envelope(qualified["wikidataId"],qualified["musicbrainzId"])
        before=copy.deepcopy((state,memory))
        self.assertEqual(handoff.choose([qualified,blocker],memory,state,now=NOW),
                         ([blocker],False))
        self.assertEqual((state,memory),before)
        self.assertEqual(handoff.choose([qualified,blocker],memory,S.empty(),now=NOW),
                         ([qualified],True))
        self.assertEqual(handoff.choose([qualified,blocker],
                         envelope(blocker["wikidataId"],blocker["musicbrainzId"]),
                         state,now=NOW),([blocker],True))

    def test_targeted_handoff_preserves_conflicts_and_retry_dates(self):
        state=self.admitted_state()
        qualified=dict(OTHER,blockedDates=0)
        blocker={"wikidataId":"Q98766",
                 "musicbrainzId":"12345678-1234-4234-8234-123456789abe",
                 "blockedDates":8}
        memory=envelope(qualified["wikidataId"],qualified["musicbrainzId"])
        self.assertEqual(handoff.choose([qualified,blocker,
                         dict(blocker,musicbrainzId="12345678-1234-4234-8234-123456789abf")],
                         memory,state,now=NOW),([qualified],True))
        state["attempts"][S.pair_key(blocker["wikidataId"],blocker["musicbrainzId"])]={
            "status":"unconfirmed","retryAt":NOW+1}
        self.assertEqual(handoff.choose([qualified,blocker],memory,state,now=NOW),
                         ([qualified],True))

    def logo_envelope(self):
        # Two independently qualified, current pairs. Use different report
        # days so each report retains its original validated proof shape.
        memory = envelope(now=NOW-86400)
        newer = envelope(OTHER["wikidataId"], OTHER["musicbrainzId"], now=NOW)
        report = next(iter(newer["reports"].values()))
        self.assertEqual(report["privateProofs"][0]["artistType"], "Group")
        report["logoFileHints"] = [{"wikidataId": OTHER["wikidataId"],
                                    "musicbrainzId": OTHER["musicbrainzId"],
                                    "commonsFilenames": ["Group logo.svg"]}]
        memory["reports"].update(newer["reports"])
        memory["pilot"]["day"] = newer["pilot"]["day"]
        memory["pilot"]["dailyRequests"] = newer["pilot"]["dailyRequests"]
        memory["pilot"]["nextAllowedAt"] = newer["pilot"]["nextAllowedAt"]
        memory["pilot"]["attempts"].update(newer["pilot"]["attempts"])
        handoff.store.validate(memory)
        return memory

    def test_logo_hint_prioritizes_only_already_qualified_pairs(self):
        memory = self.logo_envelope()
        state = S.empty()
        self.assertEqual(handoff.choose([PAIR,OTHER],memory,state,now=NOW),
                         ([OTHER],True))
        self.assertEqual(handoff.choose([PAIR],memory,state,now=NOW),
                         ([PAIR],True))
        self.assertEqual(handoff.choose([OTHER],handoff.store.empty(),state,now=NOW),
                         ([],False))

    def test_logo_hint_does_not_override_cooldown_revocation_or_conflict(self):
        memory = self.logo_envelope()
        state = S.empty()
        state["attempts"][S.pair_key(OTHER["wikidataId"],OTHER["musicbrainzId"])] = {
            "status":"unconfirmed","retryAt":NOW+1}
        self.assertEqual(handoff.choose([PAIR,OTHER],memory,state,now=NOW),
                         ([PAIR,OTHER],True))
        _, ticket = S.reserve(state, handoff.choose([PAIR,OTHER],memory,state,now=NOW)[0],now=NOW)
        self.assertEqual(ticket["key"], S.pair_key(Q,M))
        state = S.empty()
        state["admissions"]["revokedWikidataIds"] = [OTHER["wikidataId"]]
        _, ticket = S.reserve(state, handoff.choose([PAIR,OTHER],memory,state,now=NOW)[0],now=NOW)
        self.assertEqual(ticket["key"], S.pair_key(Q,M))
        conflict = dict(OTHER, musicbrainzId="12345678-1234-4234-8234-123456789abf")
        self.assertEqual(handoff.choose([PAIR,OTHER,conflict],memory,S.empty(),now=NOW),
                         ([PAIR],True))

    def test_real_concert_blocker_remains_first_even_with_qualified_logo_hint(self):
        state = self.admitted_state()
        memory = self.logo_envelope()
        blocker = {"wikidataId":"Q98766",
                   "musicbrainzId":"12345678-1234-4234-8234-123456789abe",
                   "blockedDates":8}
        candidates, qualified = handoff.choose([PAIR,OTHER,blocker],memory,state,now=NOW)
        self.assertFalse(qualified)
        self.assertEqual(candidates, [OTHER, blocker])
        _, ticket = S.reserve(state, candidates, now=NOW)
        self.assertEqual(ticket["key"], S.pair_key(blocker["wikidataId"], blocker["musicbrainzId"]))
        # A logo-bearing group without blocked concerts must not displace
        # a genuine concert blocker either.
        visual_only = dict(OTHER, blockedDates=0)
        self.assertEqual(handoff.choose([PAIR,visual_only,blocker],memory,state,now=NOW),
                         ([blocker],False))

    def test_corrupt_envelope_is_refused(self):
        memory=envelope()
        memory["reports"].clear()
        with self.assertRaises(ValueError):
            handoff.choose([PAIR],memory,S.empty(),now=NOW)

    def test_planner_bootstrap_explicit_and_never_grants_network_authority(self):
        ready=dict.fromkeys(planner.gate.LANES,False)
        ready["reciprocal_admission"]=True
        report={"schema":"grossesondes.music.wikidata-hold-audit.v1","blockers":[],
                "nextKnownAllowedAt":0,"networkQualificationAllowed":False,
                "eventPublicationAllowed":False}
        args=(report,planner.gate.empty(),planner.batch.empty(),S.empty(),ready)
        self.assertEqual(planner.plan(*args,now=NOW,archive_authenticated=False)["status"],"not_due")
        result=planner.plan(*args,now=NOW,archive_authenticated=False,qualified_bootstrap=True)
        self.assertEqual(result["lane"],"reciprocal_admission")
        self.assertFalse(result["networkQualificationAllowed"])
        self.assertFalse(result["eventPublicationAllowed"])


class QualifiedHandoffIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReciprocalControllerTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        state=self.f.preview.git_store.decode(self.f.preview.match.committed_bytes(
            self.f.repo,self.f.base,self.f.preview.match.TARGET))
        row=next(iter(state["history"].values()))
        self.memory=envelope(row["wikidataId"],row["musicbrainzId"])
        (self.f.repo/handoff.store.TARGET).write_bytes(self.f.preview.git_store.encode(self.memory))
        self.f.commit_private()

    def test_bootstrap_preview_does_not_write(self):
        result=self.f.execute()
        self.assertEqual(result["status"],"would_execute")
        self.f.assert_unchanged()

    def test_bootstrap_rechecks_independent_result_no_direct_admission(self):
        from unittest.mock import patch
        with patch.object(self.f.adapter.bounded,"run",side_effect=self.f.fake_process) as run:
            result=self.f.execute("execute")
            run.assert_called_once()
        self.assertEqual(result["status"],"unconfirmed")
        self.assertEqual(result["admittedArtists"],0)
        self.assertEqual(result["durableAdmissionsAdded"],0)
        self.assertTrue(result["reservationWritten"])
        self.assertFalse(result["eventPublicationAllowed"])


class FestivalReciprocalNominationTests(unittest.TestCase):
    def setUp(self):
        from test_music_targeted_admission_plan import entry, festival_catalogue, historical_catalogue
        self.state = QualifiedHandoffTests().admitted_state()
        self.single = handoff.memories.single.empty()
        self.day = S.day_for(NOW)
        self.pair = {"wikidataId":"Q98766",
                     "musicbrainzId":"12345678-1234-4234-8234-123456789abe"}
        self.name = "Festival Example Band"
        self.names = {"schema":handoff.targeted.NAME_SCHEMA,
                      "publicationAllowed":False,"approvalsProposed":0,
                      "entries":{"one":entry(self.name, self.pair["wikidataId"],
                                    [self.pair["musicbrainzId"]], [],
                                    checkedAt=self.day.isoformat())}}
        self.discovery = {"research":{"wikidataCandidates":{}}}
        self.festivals = festival_catalogue(self.name)
        self.archive = historical_catalogue(self.name)

    def nominations(self, state=None, festivals=None, archive=None):
        return handoff.nominated_hints(self.discovery, None, self.names, self.single,
                   self.state if state is None else state, festivals, archive, today=self.day)

    def test_future_and_historical_only_pairs_use_existing_scheduler(self):
        for festivals, archive, key in ((self.festivals,None,"festivalNomination"),
                                        (None,self.archive,"historicalNomination")):
            before = copy.deepcopy((self.state,self.names,self.discovery))
            rows = self.nominations(festivals=festivals,archive=archive)
            self.assertEqual(len(rows),1)
            self.assertTrue(rows[0][key])
            self.assertEqual(rows[0]["blockedDates"],0)
            self.assertEqual(set(rows[0]),set(self.pair)|{"blockedDates",
                             "festivalNomination","historicalNomination"})
            selected, qualified = handoff.choose(rows,handoff.store.empty(),self.state,now=NOW)
            self.assertFalse(qualified)
            _, ticket = S.reserve(self.state,selected,now=NOW)
            self.assertEqual(ticket["key"],S.pair_key(*self.pair.values()))
            self.assertEqual((self.state,self.names,self.discovery),before)

    def test_nomination_cannot_bootstrap_or_replace_genre_evidence(self):
        self.assertEqual(self.nominations(state=S.empty(),archive=self.archive),[])
        rows = self.nominations(archive=self.archive)
        self.assertEqual(handoff.choose(rows,handoff.store.empty(),S.empty(),now=NOW),([],False))

    def test_conflicting_discovery_identifier_or_name_blocks_nomination(self):
        q,m = self.pair.values()
        rows = self.discovery["research"]["wikidataCandidates"]
        rows["Q98767"] = {"musicbrainzIdHints":[m],"labels":["Other"]}
        self.assertEqual(self.nominations(archive=self.archive),[])
        rows["Q98767"] = {"musicbrainzIdHints":[],"labels":[self.name.upper()]}
        self.assertEqual(self.nominations(archive=self.archive),[])
        rows.clear()
        rows[q] = {"musicbrainzIdHints":[m],"identifierConflict":True}
        self.assertEqual(self.nominations(archive=self.archive),[])

    def test_future_then_history_and_real_concert_first_with_cooldown(self):
        future = self.nominations(festivals=self.festivals)[0]
        historical = dict(OTHER,blockedDates=0,historicalNomination=True)
        blocker = {"wikidataId":"Q98768",
                   "musicbrainzId":"12345678-1234-4234-8234-123456789abf",
                   "blockedDates":2}
        rows = [historical,future,blocker]
        empty = handoff.store.empty()
        for row in (blocker,future,historical):
            selected,_ = handoff.choose(rows,empty,self.state,now=NOW)
            self.assertEqual(selected,[row])
            self.state["attempts"][S.pair_key(row["wikidataId"],row["musicbrainzId"])] = {
                "status":"unconfirmed","retryAt":NOW+1}

    def test_stale_name_and_revoked_identifier_remain_excluded(self):
        self.state["admissions"]["revokedWikidataIds"] = [self.pair["wikidataId"]]
        self.assertEqual(self.nominations(archive=self.archive),[])
        self.state["admissions"]["revokedWikidataIds"] = []
        self.names["entries"]["one"]["checkedAt"] = (self.day-handoff.dt.timedelta(days=31)).isoformat()
        self.assertEqual(self.nominations(archive=self.archive),[])

    def test_booking_only_pair_uses_existing_scheduler_and_never_bootstraps(self):
        def nominate(state):
            return handoff.nominated_hints(self.discovery, None, self.names, self.single,
                    state, None, None, today=self.day, booking_names=[self.name])
        rows = nominate(self.state)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["bookingNomination"])
        self.assertEqual(rows[0]["blockedDates"], 0)
        self.assertEqual(nominate(S.empty()), [])
        selected, qualified = handoff.choose(rows, handoff.store.empty(), self.state, now=NOW)
        self.assertFalse(qualified)
        _, ticket = S.reserve(self.state, selected, now=NOW)
        self.assertEqual(ticket["key"], S.pair_key(*self.pair.values()))
        self.state["admissions"]["revokedWikidataIds"] = [self.pair["wikidataId"]]
        self.assertEqual(nominate(self.state), [])

    def test_wacken_only_pair_uses_existing_scheduler_and_never_bootstraps(self):
        def nominate(state):
            return handoff.nominated_hints(self.discovery, None, self.names, self.single,
                    state, None, None, today=self.day, wacken_names=[self.name])
        rows = nominate(self.state)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["wackenNomination"])
        self.assertEqual(rows[0]["blockedDates"], 0)
        self.assertEqual(nominate(S.empty()), [])
        selected, qualified = handoff.choose(rows, handoff.store.empty(), self.state, now=NOW)
        self.assertFalse(qualified)
        _, ticket = S.reserve(self.state, selected, now=NOW)
        self.assertEqual(ticket["key"], S.pair_key(*self.pair.values()))
        self.state["admissions"]["revokedWikidataIds"] = [self.pair["wikidataId"]]
        self.assertEqual(nominate(self.state), [])

    def test_summer_breeze_only_pair_uses_existing_scheduler_and_never_bootstraps(self):
        def nominate(state):
            return handoff.nominated_hints(self.discovery, None, self.names, self.single,
                    state, None, None, today=self.day, summer_breeze_names=[self.name])
        rows = nominate(self.state)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["summerBreezeNomination"])
        self.assertEqual(rows[0]["blockedDates"], 0)
        self.assertEqual(nominate(S.empty()), [])
        selected, qualified = handoff.choose(rows, handoff.store.empty(), self.state, now=NOW)
        self.assertFalse(qualified)
        _, ticket = S.reserve(self.state, selected, now=NOW)
        self.assertEqual(ticket["key"], S.pair_key(*self.pair.values()))
        self.state["admissions"]["revokedWikidataIds"] = [self.pair["wikidataId"]]
        self.assertEqual(nominate(self.state), [])

    def test_private_archive_roster_preserves_reciprocal_priority_and_revocations(self):
        from scripts import music_festival_archive_nominations as bridge
        archive = {"schema": 2, "knownFestivals": [], bridge.FIELD:[self.name]}
        def nominate(state):
            return handoff.nominated_hints(self.discovery, None, self.names, self.single,
                    state, None, archive, today=self.day)
        rows = nominate(self.state)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["archiveRosterNomination"])
        self.assertFalse(rows[0]["historicalNomination"])
        self.assertEqual(nominate(S.empty()), [])
        empty = handoff.store.empty()
        chosen, qualified = handoff.choose(rows, empty, self.state, now=NOW)
        self.assertEqual(chosen, rows)
        self.assertFalse(qualified)
        blocker = {"wikidataId":"Q98768", "musicbrainzId":"12345678-1234-4234-8234-123456789abf",
                   "blockedDates":2}
        chosen, _ = handoff.choose(rows + [blocker], empty, self.state, now=NOW)
        self.assertEqual(chosen, [blocker])
        self.state["admissions"]["revokedWikidataIds"] = [self.pair["wikidataId"]]
        self.assertEqual(nominate(self.state), [])
