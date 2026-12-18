"""Synthetic festival daily lineups and private, read-only catalogue diagnostics."""
import copy
import unittest

from scripts import ondes_mail_festival_daily as daily
from scripts import ondes_mail_mime_pipeline as pipeline
from scripts import ondes_mail_go_bridge as bridge
from scripts import ondes_mail_fixture_feedback as feedback
import test_ondes_mail_go_bridge as fixtures
from test_ondes_mail_organizers import GO, PO, KEY

HEADER=("Programmation journalière du festival : partielle\n"
        "Festival : Festival fictif 2027\n"
        "Date de début : 2027-06-01\n"
        "Date de fin : 2027-06-03\n"
        "Salle : Salle fictive\n"
        "Ville : Commune fictive\n")
FIRST="2027-06-01 | Fixture Gamma"
SECOND="2 juin 2027 | Fixture Beta"
THIRD="03/06/2027 | Fixture Alpha"

def notice(*rows,header=HEADER,general=None):
    if general is not None:
        header+="Programmation générale : "+general+"\n"
    return header+"Date | Artistes\n"+"\n".join(rows)


class DailyFestivalTests(unittest.TestCase):
    def parse(self,text,app=GO):
        result=daily.analyze(text,app)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified","eventIdentityVerified"):
            self.assertFalse(result[flag])
        return result

    def report(self,row,old=fixtures.OLD):
        snapshot=copy.deepcopy(old)
        result=bridge.empty_report()
        index=bridge.common.NameIndex(fixtures.CAT,
            fixtures.historical.advance(fixtures.historical.empty(),fixtures.CAT,
                                        genre_attested=fixtures.genre),
            fixtures.single.empty(),fixtures.international.empty(),
            genre_attested=fixtures.genre,today=fixtures.TODAY)
        bridge.festival_report(row,[snapshot],index,result)
        self.assertEqual(snapshot,old)
        self.assertNotIn("Fixture Gamma",repr(result))
        return result

    def test_partial_one_edition_no_general_or_daily_inheritance(self):
        row,=self.parse(notice(FIRST,THIRD,general="Fixture Delta ; Fixture Gamma"))["events"]
        self.assertEqual(row["artists"],["Fixture Delta","Fixture Gamma"])
        self.assertEqual(row["lineupByDate"],{"2027-06-01":["Fixture Gamma"],"2027-06-03":["Fixture Alpha"]})
        self.assertEqual(row["dailyLineupScope"],"partial")
        row,=self.parse(notice(FIRST))["events"]
        self.assertNotIn("artists",row)

    def test_complete_requires_all_explicit_dates(self):
        header=HEADER.replace("partielle","complète")
        self.assertEqual(self.parse(notice(FIRST,THIRD,header=header))["quarantineReason"],"festival_daily_incomplete")
        self.assertEqual(self.parse(notice(FIRST,SECOND,THIRD,header=header))["events"][0]["dailyLineupScope"],"complete")

    def test_invalid_dates_and_conflicting_rows_hold_whole_notice(self):
        for line in ("2 juin | Fixture Beta","2027-06-04 | Fixture Beta",
                     "2027-02-30 | Fixture Beta","2027-06-02 |",
                     "2027-06-01 | Fixture Alpha","2027-06-02 | A | B"):
            with self.subTest(line=line):
                self.assertEqual(self.parse(notice(FIRST,line))["classification"],"quarantined")
                self.assertEqual(self.parse(notice(FIRST,line))["events"],[])

    def test_exact_duplicate_and_repeated_artist_on_different_dates(self):
        result=self.parse(notice(FIRST,FIRST,"2027-06-03 | Fixture Gamma"))
        self.assertEqual(result["duplicateBlocks"],1)
        self.assertEqual(len(result["events"][0]["lineupByDate"]),2)

    def test_restrictions_and_scope(self):
        for text in (notice(FIRST)+"\nSous embargo",
                     notice(FIRST.replace("Gamma","annulé")),
                     notice(FIRST.replace("Gamma","a@example.invalid")),
                     notice(FIRST.replace("Gamma","G\u202eamma"))):
            self.assertEqual(self.parse(text)["classification"],"quarantined")
        self.assertEqual(self.parse(notice(FIRST),PO)["events"],[])

    def test_mime_single_plain_no_leak_or_attachment_handoff(self):
        raw=fixtures.raw_mail(notice(FIRST,SECOND))
        result=pipeline.analyze(raw,GO,KEY)
        self.assertEqual(result["structuredCandidates"],1)
        self.assertNotIn("Fixture Gamma",repr(result))
        result=pipeline.analyze(fixtures.raw_mail(notice(FIRST),attachment=True),
                                GO,KEY,document_reader=lambda *_:"Festival metal 2027-06-01")
        self.assertEqual(result["structuredCandidates"],0)

    def test_partial_and_new_day_review_without_removal(self):
        row,=self.parse(notice(FIRST,SECOND))["events"]
        result=self.report(row)
        self.assertEqual(result["festivalDailySameHint"],1)
        self.assertEqual(result["festivalDailyNewDateReview"],1)
        self.assertEqual(feedback.classify("festivals",result),"identity_review")
        self.assertEqual(result["festivalDailyConflict"],0)

    def test_new_announcements_and_complete_conflict(self):
        row,=self.parse(notice("2027-06-01 | Fixture Delta",header=HEADER.replace("partielle","nouvelles annonces")))["events"]
        result=self.report(row)
        self.assertEqual(result["festivalDailyAdditionsReview"],1)
        self.assertEqual(result["festivalDailyConflict"],0)
        row,=self.parse(notice("2027-06-01 | Fixture Delta",SECOND,THIRD,
                               header=HEADER.replace("partielle","complète")))["events"]
        self.assertEqual(self.report(row)["festivalDailyConflict"],1)

    def test_partial_subset_not_conflict_and_no_prior_edition_inheritance(self):
        row,=self.parse(notice(FIRST))["events"]
        old={**fixtures.OLD,"lineupByDate":{"2027-06-01":["Fixture Gamma","Fixture Alpha"]}}
        result=self.report(row,old)
        self.assertEqual(result["festivalDailyPartialHint"],1)
        self.assertEqual(result["festivalDailyConflict"],0)
        self.assertEqual(feedback.classify("festivals",result),"identity_review")
        old={**fixtures.OLD,"startDate":"2026-06-01","endDate":"2026-06-03","name":"Festival fictif 2026"}
        result=self.report(row,old)
        self.assertEqual(result["festivalPriorEditionHint"],1)
        self.assertEqual(result["festivalDailySameHint"],0)

    def test_full_bridge_reparse_and_no_publication(self):
        case=fixtures.GoBridgeTests()
        case.setUp()
        try:
            result=case.simulate(notice(FIRST,SECOND))
            self.assertEqual(result["status"],"simulated")
            self.assertEqual(result["festivalCandidates"],1)
            self.assertEqual(result["festivalDailyNewDateReview"],1)
        finally:
            case.doCleanups()
