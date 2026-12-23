import unittest

from scripts import ondes_mail_html_tables as html
from scripts import ondes_mail_event_blocks as blocks
from scripts import ondes_mail_csv_research as csv
from scripts import ondes_mail_spreadsheet_changes as changes
from scripts import ondes_mail_spreadsheet_events as events
from tests.test_ondes_mail_xlsx_cells import fixture
from tests.test_ondes_mail_spreadsheet_events import row,sheet

GO="grossesondes"
H=["Type","Date","Date de fin","Titre","Salle","Ville","Groupe"]
R=["Festival","2027-06-01","2027-06-03","Festival fictif 2027","Salle fictive","Commune fictive","Fixture Alpha"]


class SpreadsheetDatePrivacyTests(unittest.TestCase):
    def test_exact_reproduction_of_festival_failure(self):
        data=("\n".join(";".join(v) for v in (H,R))).encode()
        result=csv.analyze(data,GO)
        self.assertEqual(result["classification"],"structured_research",result["quarantineReason"])
        self.assertEqual(result["events"][0]["endDate"],"2027-06-03")

    def test_workbook_dates(self):
        result=events.analyze_xlsx(fixture(sheet1=sheet(row(1,H),row(2,R))),GO)
        self.assertEqual(result["classification"],"structured_research",result["quarantineReason"])

    def test_individual_and_split_phone_still_held(self):
        for values in (["06 12 34 56 78"],["06","12","34","56","78"],
                       ["2027-06-01","06","12","34","56","78"]):
            with self.assertRaisesRegex(blocks.Held,"personal_contact_risk"):
                html.spreadsheet_guards(values)

    def test_no_mask_for_free_text_or_invalid_date(self):
        for values in (["2027-06-01 note","06","12","34","56","78"],
                       ["2027-06-31","2027-06-03"]):
            with self.assertRaisesRegex(blocks.Held,"personal_contact_risk"):
                html.spreadsheet_guards(values)

    def test_valid_date_pairs_and_overlapping_phone_matches(self):
        for values in (["2027-06-01","2027-06-03"],
                       ["2027-06-01","2027-06-03","2027-06-05"]):
            html.spreadsheet_guards(values)
        for values in (["2027-06-01","2027-06-03","06","12","34","56","78"],
                       ["2027-06-01","2027-06-31"],
                       ["2027-06-01","2027-06-03 note"],
                       ["2027-06-01","06","12","34"]):
            with self.subTest(values=values):
                with self.assertRaisesRegex(blocks.Held,"personal_contact_risk"):
                    html.spreadsheet_guards(values)

    def test_privacy_and_change_guards_unchanged(self):
        for values,reason in ((["sous","embargo"],"restricted_notice"),
                              (["liste","des enfants"],"child_privacy_risk"),
                              (["Annulé"],"event_change_unverified"),
                              (["fixture@example.invalid"],"personal_contact_risk")):
            with self.assertRaisesRegex(blocks.Held,reason):
                html.spreadsheet_guards(values)
        html.spreadsheet_guards(["Annulé","2027-06-01"],allow_change_status=True)
        with self.assertRaisesRegex(blocks.Held,"event_change_unverified"):
            html.spreadsheet_guards(["Concert annulé"],allow_change_status=True)

    def test_changes_old_and_new_dates_adjacent(self):
        data=("Type;Statut;Date initiale;Nouvelle date;Groupe;Salle;Ville\n"
              "Concert;Reporté;2027-06-01;2027-06-03;Fixture Alpha;Salle A;Ville A").encode()
        result=changes.analyze_csv(data,GO)
        self.assertEqual(result["classification"],"private_change_research",result["quarantineReason"])


if __name__=="__main__":
    unittest.main()
