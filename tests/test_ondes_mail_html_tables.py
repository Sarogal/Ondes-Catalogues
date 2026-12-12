"""HTML tables: explicit cell boundaries, safety and offline replay."""
from email.message import EmailMessage
import html
import unittest
from unittest.mock import patch

from scripts import ondes_mail_html_tables as tables
from scripts import ondes_mail_mime_pipeline as pipeline
import test_ondes_mail_fixture_cycle as fixture
from test_ondes_mail_organizers import GO, PO, KEY, SENDER
from test_ondes_mail_tour_tables import HEADER as TOUR_HEADER
from test_ondes_mail_festival_daily import HEADER as DAILY_HEADER

COLS=("Artistes","Ville","Date","Salle","Heure","Tarif")
A=("Fixture Alpha","Ville A","2027-05-01","Salle A","20h","15 €")
B=("Fixture Beta","Ville B","2027-05-03","Salle B","","Gratuit")


def table(*rows,caption="Concerts",columns=COLS):
    def cells(values,tag):
        return "<tr>"+"".join("<"+tag+">"+html.escape(v)+"</"+tag+">" for v in values)+"</tr>"
    cap="<caption>"+"<br>".join(html.escape(v) for v in caption.splitlines())+"</caption>" if caption else ""
    return "<html><body><table>"+cap+"<thead>"+cells(columns,"th")+"</thead><tbody>"+"".join(cells(r,"td") for r in rows)+"</tbody></table></body></html>"


def raw_mail(value,alternative=False):
    msg=EmailMessage()
    msg["From"]=SENDER
    msg["Subject"]="Annonce fictive"
    if alternative:
        msg.set_content("Concert metal 2027-05-01")
        msg.add_alternative(value,subtype="html")
    else:
        msg.set_content(value,subtype="html")
    return msg.as_bytes()


class HTMLTableTests(unittest.TestCase):
    def parse(self,value,app=GO):
        result=tables.analyze(value,app)
        for flag in ("publicationAllowed","senderAuthenticated","publicUseVerified","eventIdentityVerified"):
            self.assertFalse(result[flag])
        return result

    def test_cells_reordered_and_optional_blank_never_inherited(self):
        a,b=self.parse(table(A,B))["events"]
        self.assertEqual(a["artists"],["Fixture Alpha"])
        self.assertEqual(b["artists"],["Fixture Beta"])
        self.assertEqual(b["venue"],"Salle B")
        self.assertEqual(b["city"],"Ville B")
        self.assertEqual(b["date"],"2027-05-03")
        self.assertNotIn("time",b)
        self.assertEqual(b["priceCents"],0)

    def test_po_and_go_explicit_scope(self):
        value=table(("Conte fictif","Ville A","2027-05-01","Salle A","3-6 ans"),
                    caption="Sorties jeunesse",columns=("Titre","Ville","Date","Lieu","Âge"))
        row,=self.parse(value,PO)["events"]
        self.assertEqual(row["kind"],"outing")
        self.assertEqual(row["ageYears"],{"minimumYears":3,"maximumYears":6})
        self.assertEqual(self.parse(value,GO)["events"],[])
        self.assertEqual(self.parse(table(A),PO)["events"],[])

    def test_explicit_type_column_without_caption(self):
        row,=self.parse(table(("Concert",*A),caption="",columns=("Type",*COLS)))["events"]
        self.assertEqual(row["kind"],"concert")

    def test_invalid_missing_fields_and_column_alias_conflicts(self):
        for value in (table(A,("Fixture Beta","","2027-05-03","Salle B","","")),
                      table(A,("Fixture Beta","Ville B","3 mai","Salle B","","")),
                      table(A,columns=("Artistes","Ville","Date","Commune","Heure","Tarif")),
                      table(A,B[:-1]),table(A,caption="")):
            self.assertEqual(self.parse(value)["events"],[])

    def test_duplicate_and_same_slot_conflict(self):
        self.assertEqual(self.parse(table(A,B,A))["duplicateBlocks"],1)
        self.assertEqual(self.parse(table(A,("Fixture Beta",*A[1:])))["quarantineReason"],"html_slot_conflict")

    def test_reject_spans_hidden_active_nested_and_malformed(self):
        value=table(A,B)
        for changed in (value.replace("<td>","<td rowspan='2'>",1),
                        value.replace("<td>","<td colspan='2'>",1),
                        value.replace("<td>","<td hidden>",1),
                        value.replace("<td>","<td style='display:none'>",1),
                        value.replace("<td>","<td><script>x</script>",1),
                        value.replace("<td>","<td><table></table>",1),
                        value.replace("</td>","",1),
                        value.replace("<td>","<td><img src='https://example.invalid/x'>",1),
                        value.replace("<td>","<td><a href='https://example.invalid/x'>x</a>",1),
                        value.replace("</table>","</table><table></table>",1)):
            self.assertEqual(self.parse(changed)["classification"],"quarantined")
            self.assertEqual(self.parse(changed)["events"],[])

    def test_entities_restrictions_and_privacy(self):
        value=table(A)
        for name in ("Sous &#101;mbargo","press&#64;example.invalid","Fixture &#8238;Alpha",
                     "Fixture annulé","Fixture Alpha &#124; Fixture Beta"):
            self.assertEqual(self.parse(value.replace("Fixture Alpha",name))["events"],[])
        result=self.parse(value.replace("Fixture Alpha","Fixture &amp; Alpha"))
        self.assertEqual(result["events"][0]["artists"],["Fixture & Alpha"])

    def test_tour_shared_bill_no_guest_inheritance(self):
        value=table(("2027-05-01","Salle A","Ville A","20h","Fixture Gamma","15 €"),
                    ("2027-05-03","Salle B","Ville B","","","Gratuit"),
                    caption=TOUR_HEADER,columns=("Date","Salle","Ville","Heure","Invités","Tarif"))
        a,b=self.parse(value)["events"]
        self.assertIn("Fixture Gamma",a["artists"])
        self.assertNotIn("Fixture Gamma",b["artists"])

    def test_festival_daily_caption_metadata(self):
        value=table(("2027-06-01","Fixture Gamma"),("2027-06-03","Fixture Alpha"),
                    caption=DAILY_HEADER,columns=("Date","Artistes"))
        row,=self.parse(value)["events"]
        self.assertEqual(row["lineupByDate"],{"2027-06-01":["Fixture Gamma"],"2027-06-03":["Fixture Alpha"]})
        self.assertNotIn("artists",row)

    def test_mime_single_html_only_and_no_names_in_report(self):
        value=table(A,B)
        result=pipeline.analyze(raw_mail(value),GO,KEY)
        self.assertEqual(result["structuredCandidates"],2)
        self.assertNotIn("Fixture Alpha",repr(result))
        result=pipeline.analyze(raw_mail(value,alternative=True),GO,KEY)
        self.assertEqual(result["structuredCandidates"],0)

    def test_offline_cycle_replay_private_references(self):
        case=fixture.FixtureCycleTests()
        case.setUp()
        try:
            raw=raw_mail(table(A,B))
            with patch("socket.create_connection",side_effect=AssertionError):
                first=case.run_cycle({1:raw})
                second=case.run_cycle({1:raw})
            self.assertEqual(first["status"],"simulated")
            self.assertEqual(first["report"]["referrals"]["pendingByMotor"],{"concerts":2,"festivals":0})
            self.assertEqual(second["report"]["referrals"]["pending"],2)
        finally:
            case.doCleanups()
