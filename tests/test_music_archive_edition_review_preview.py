"""Offline gate tests; a collected roster cannot authorize membership."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from automation.concerts import festival_music_encyclopedia as seed
from scripts import music_archive_edition_review_preview as preview
from scripts import music_festival_archive_engine as engine
from scripts import music_festival_archive_production as prod
from test_music_festival_archive_production import git

DAY = dt.date(2027, 1, 2)
URL = engine.ADAPTERS["alcatraz-history"][0]
CONFIG = {"schema":engine.CONFIG_SCHEMA,"festivals":[
    {"slug":"alcatraz","name":"Alcatraz","country":"Belgium","adapter":"alcatraz-history"}]}
HISTORY = {"schema":2,"knownFestivals":[]}


def archive_row(year, labels, *, source="https://records.example.invalid/lineup", slug="alcatraz",
                start=None, end=None, **extra):
    return dict(slug=slug, startDate=start or f"{year}-08-01",
                endDate=end or f"{year}-08-02", source=source, lineup=labels, **extra)


def state(labels=None):
    value = engine.empty()
    page = engine.new_page("alcatraz", DAY)
    page.update(attempts=1, lastAttempt=DAY.isoformat(), status="collected",
                snapshots=[{"observedOn":DAY.isoformat(),"documentSha256":"a"*64,
                            "editions":labels or {"2026":["A Band"]}}])
    value["pages"][URL] = page
    return value


def run(value, rows, manual=None):
    archive = dict(HISTORY, knownFestivals=rows)
    if manual:
        archive["manualEditorialAdmissions"] = {
            "schema":"grossesondes.music.manual-editorial-admissions.v1",
            "admissions":{seed.stable_name_key(manual):{
                "name":manual, "reviewedAt":DAY.isoformat(), "sources":["https://editorial.example.invalid/"]}}}
    return preview.build(value, CONFIG, HISTORY, archive, today=DAY)


def statuses(report):
    return {(r["editionYear"], x["observedName"]):x["status"]
            for r in report["work"] for x in r["entries"]}


class ArchiveEditionReviewPreviewTests(unittest.TestCase):
    def test_exact_editions_distinct_hosts_and_no_admission(self):
        v = state({"2026":["A Band","Other Year","DJ Set","Accént","Accent","Known","AC/DC"],
                   "2008":["A Band","Missing Date"]})
        before = copy.deepcopy(v)
        rows = [archive_row(2026, ["A Band","Known","AC/DC","Accent"]),
                archive_row(2025, ["Other Year"])]
        r = run(v, rows, manual="Known")
        self.assertEqual(statuses(r), {
            (2026,"A Band"):"distinct_host_corroboration_candidate",
            (2026,"Other Year"):"same_edition_name_missing",
            (2026,"DJ Set"):"label_requires_review",
            (2026,"Accént"):"label_requires_review",
            (2026,"Accent"):"label_requires_review",
            (2026,"Known"):"already_editorially_admitted_reference",
            (2026,"AC/DC"):"distinct_host_corroboration_candidate",
            (2008,"A Band"):"edition_dates_missing",
            (2008,"Missing Date"):"edition_dates_missing"})
        self.assertEqual(r["counts"]["distinctPendingCorroborationCandidates"],2)
        self.assertEqual(r["counts"]["labelOccurrences"],9)
        self.assertEqual(r["counts"]["distinctReferences"],8)
        self.assertEqual(sum(r["counts"]["referenceStatuses"].values()),8)
        self.assertFalse(r["admissionAllowed"])
        self.assertEqual(r["admissionsAdded"],0)
        self.assertFalse(r["eventPublicationAllowed"])
        self.assertTrue(all(not x["sourceIndependenceVerified"] and not x["identityAuthenticated"]
                            and not x["admissionAllowed"] for w in r["work"] for x in w["entries"]))
        self.assertEqual(v,before)

    def test_same_host_is_not_corroboration(self):
        r = run(state(), [archive_row(2026,["A Band"],source="https://www.alcatraz.be/other")])
        self.assertEqual(statuses(r)[(2026,"A Band")],"historical_source_same_host")
        self.assertEqual(r["counts"]["distinctPendingCorroborationCandidates"],0)

    def test_conflicting_dates_hold_every_label(self):
        r = run(state(),[archive_row(2026,["A Band"]),
                         archive_row(2026,["A Band"],start="2026-08-03",end="2026-08-04")])
        self.assertEqual(statuses(r)[(2026,"A Band")],"edition_dates_conflict")
        self.assertEqual(len(r["work"][0]["candidateDatePairs"]),2)

    def test_cancelled_and_other_festival_do_not_supply_dates(self):
        r = run(state(),[archive_row(2026,["A Band"],cancelled=True),
                         archive_row(2026,["A Band"],slug="other")])
        self.assertEqual(statuses(r)[(2026,"A Band")],"edition_dates_missing")

    def test_held_or_conflicting_latest_snapshot_excluded(self):
        v = state()
        v["pages"][URL]["status"]="held"
        r = run(v,[archive_row(2026,["A Band"])])
        self.assertEqual(r["work"],[])
        self.assertEqual(r["counts"]["excluded"],{"not_current_or_ambiguous_snapshot":1})
        v["pages"][URL]["status"]="collected"
        v["pages"][URL]["snapshots"].append({"observedOn":DAY.isoformat(),
                       "documentSha256":"b"*64,"editions":{"2026":["Other"]}})
        self.assertEqual(run(v,[])["work"],[])

    def test_current_snapshot_not_old_superseded_data(self):
        v = state()
        v["pages"][URL]["snapshots"].insert(0,{"observedOn":"2027-01-01",
                       "documentSha256":"b"*64,"editions":{"2026":["Old Band"]}})
        r = run(v,[archive_row(2026,["A Band","Old Band"])])
        self.assertEqual(set(statuses(r)),{(2026,"A Band")})

    def test_pinned_git_replay_ignores_dirty_worktrees_and_never_writes(self):
        with tempfile.TemporaryDirectory() as root:
            public,private=Path(root)/"public",Path(root)/"private"
            for repo in (public,private):
                repo.mkdir()
                git(repo,"init","--initial-branch=main")
                git(repo,"config","user.name","fixture")
                git(repo,"config","user.email","fixture@example.invalid")
            for repo,path,value in ((public,engine.REGISTRY,CONFIG),
                                    (public,engine.HISTORY,{"schema":2,"knownFestivals":[
                                        archive_row(2026,["A Band"],slug="reference",name="Other")]}),
                                    (private,prod.TARGET,state())):
                dest=repo/path
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_text(json.dumps(value))
            for repo in (public,private):
                git(repo,"add",".")
                git(repo,"commit","-m","fixture")
            public_head=git(public,"rev-parse","HEAD")
            private_head=git(private,"rev-parse","HEAD")
            # Working-tree changes are deliberately ignored, not interpreted.
            (private/prod.TARGET).write_text("{}")
            (public/engine.REGISTRY).write_text("{}")
            before=[git(repo,"status","--porcelain") for repo in (public,private)]
            r=preview.from_commits(public,public_head,private,private_head,today=DAY)
            self.assertEqual(statuses(r)[(2026,"A Band")],"edition_dates_missing")
            self.assertEqual(r["counts"]["labelOccurrences"],1)
            self.assertEqual(r["sourceCommit"],public_head)
            self.assertEqual(r["privateCommit"],private_head)
            self.assertEqual(before,[git(repo,"status","--porcelain") for repo in (public,private)])
            self.assertEqual([public_head,private_head],[git(repo,"rev-parse","HEAD") for repo in (public,private)])

    def test_summary_does_not_materialize_private_labels_or_sources(self):
        v=state()
        archive=dict(HISTORY,knownFestivals=[archive_row(2026,["A Band"])])
        full=preview.build(v,CONFIG,HISTORY,archive,today=DAY)
        slim=preview.build(v,CONFIG,HISTORY,archive,today=DAY,details=False)
        self.assertEqual(full["counts"],slim["counts"])
        self.assertEqual(slim["work"],[])
        self.assertEqual(full["work"][0]["dateEvidence"],[
            {"startDate":"2026-08-01","endDate":"2026-08-02",
             "sources":["https://records.example.invalid/lineup"]}])
        self.assertNotIn("A Band",json.dumps(slim))
        self.assertNotIn("records.example",json.dumps(slim))

    def test_subdomain_alias_is_not_separate_source(self):
        r=run(state(),[archive_row(2026,["A Band"],source="https://history.alcatraz.be/other")])
        self.assertEqual(statuses(r)[(2026,"A Band")],"historical_source_same_host")
