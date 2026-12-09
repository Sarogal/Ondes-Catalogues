"""Qualification uses the established GO and PO diagnostics on sealed fixtures."""
import copy
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import ondes_mail_spreadsheet_proofs as proof
from scripts import ondes_mail_spreadsheet_qualification as q
from scripts import ondes_mail_fixture_cycle as fixture
from scripts import music_private_single_source_registry as single
from scripts import music_international_admission_registry as international
from scripts.concerts_cloud_sync import generic_publisher_genre_attested as genre
from test_ondes_mail_go_bridge import GoBridgeTests,TODAY
from test_ondes_mail_po_bridge import PoBridgeTests,PO_KEY
from tests.test_ondes_mail_spreadsheet_proofs import mail,NOW

GO="grossesondes"
PO="ptitesondes"
from test_ondes_mail_organizers import KEY
H="Type;Date;Groupe;Salle;Ville"
C="Concert;2027-05-01;Local Band;Salle fictive A;Ville fictive A"


def source(text):
    return fixture.FixtureSource(8,{1:mail(text.encode())})


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.go=GoBridgeTests()
        self.go.setUp()
        self.addCleanup(self.go.doCleanups)
        self.po=PoBridgeTests()
        self.po.setUp()
        self.addCleanup(self.po.doCleanups)
        for obj,app,key in ((self.go,GO,KEY),(self.po,PO,PO_KEY)):
            fixture.initialize(obj.db,app,key)
            proof.initialize(obj.db,app,key)

    def snapshots(self,app):
        if app==GO:
            return dict(current=self.go.current,history=self.go.history,
                        single_state=single.empty(),international_state=international.empty(),
                        festivals=self.go.festivals,genre_attested=genre)
        return dict(outings=self.po.outings,permanent_places=self.po.places)

    def run_preview(self,s,app=GO,mode="discovery",record=True,now=NOW):
        db,key=(self.go.db,KEY) if app==GO else (self.po.db,PO_KEY)
        if record:
            r=proof.record(db,app,key,s,uid=1,mode=mode,now=NOW)
            self.assertEqual(r["status"],"simulated",r)
        before=db.execute("SELECT * FROM fixture_spreadsheet_proofs").fetchall()
        snapshots=self.snapshots(app)
        snapshot_before=copy.deepcopy(snapshots)
        result=q.preview(db,app,key,s,uid=1,mode=mode,now=now,today=TODAY,snapshots=snapshots)
        self.assertEqual(snapshots,snapshot_before)
        self.assertEqual(db.execute("SELECT * FROM fixture_spreadsheet_proofs").fetchall(),before)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(result["mutationAllowed"])
        self.assertFalse(result["duplicateDecisionAllowed"])
        self.assertEqual(result["productionWrites"],0)
        self.assertNotIn("Local Band",repr(result))
        return result

    def test_exact_concert_hint_no_network_or_write(self):
        with patch("socket.create_connection",side_effect=AssertionError):
            r=self.run_preview(source(H+"\n"+C))
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual(r["diagnostics"]["concertExactBillSlotHints"],1)
        self.assertEqual(r["diagnosedByMotor"]["concerts"],1)

    def test_unknown_artist_not_admitted(self):
        r=self.run_preview(source(H+"\n"+C.replace("Local Band","Unknown Fixture")))
        self.assertEqual(r["diagnostics"]["artistStatuses"]["unknown"],1)
        self.assertEqual(r["diagnostics"]["concertSlotReview"],1)

    def test_new_slot_is_only_hint(self):
        r=self.run_preview(source(H+"\n"+C.replace("2027-05-01","2027-05-02")))
        self.assertEqual(r["diagnostics"]["concertNoSlotMatch"],1)

    def test_ambiguous_venue(self):
        self.go.current["venues"].append({**self.go.current["venues"][0],"id":"other"})
        r=self.run_preview(source(H+"\n"+C))
        self.assertEqual(r["diagnostics"]["ambiguousVenue"],1)

    def test_po_editorial_qualification(self):
        h="Type;Date;Titre;Lieu;Commune;Horaire;Tranche d'âge"
        c="Sortie;2027-04-04;Conte fictif;Médiathèque fictive;Ville fictive;10h;3 à 8 ans"
        r=self.run_preview(source(h+"\n"+c),PO)
        self.assertEqual(r["diagnostics"]["outingSameSessionHints"],1)
        r=self.run_preview(source(h+"\n"+c.replace("Conte fictif","Goûter au parc")),PO)
        self.assertEqual(r["diagnostics"]["editorialHeld"],1)

    def test_changes_do_not_authorize_mutation(self):
        h="Type;Statut;Date initiale;Groupe;Salle;Ville;Nouvelle date"
        c="Concert;Reporté;2027-05-01;Local Band;Salle fictive A;Ville fictive A;2027-06-01"
        s=source(h+"\n"+c)
        r=self.run_preview(s,mode="changes")
        self.assertEqual(r["changesReviewed"],1)
        self.assertEqual(r["changeIdentityHints"],1)
        self.assertEqual(r["catalogueWrites"],0)
        self.assertEqual(self.run_preview(s,record=False)["status"],"held")

    def test_no_proof_expired_tampered(self):
        s=source(H+"\n"+C)
        self.assertEqual(self.run_preview(s,record=False)["reason"],"spreadsheet_proof_missing")
        self.run_preview(s)
        self.assertEqual(self.run_preview(s,record=False,now=NOW+dt.timedelta(days=30))["reason"],
                         "spreadsheet_proof_expired")
        self.go.db.execute("UPDATE fixture_spreadsheet_proofs SET tag=?",("0"*64,))
        self.go.db.commit()
        self.assertEqual(self.run_preview(s,record=False)["status"],"held")

    def test_changed_source_and_wrong_account(self):
        s=source(H+"\n"+C)
        self.run_preview(s)
        changed=source(H+"\n"+C.replace("2027-05-01","2027-05-02"))
        self.assertEqual(self.run_preview(changed,record=False)["status"],"held")
        self.assertEqual(self.run_preview(s,app=PO,record=False)["status"],"held")

    def test_bad_catalogue_fails_closed(self):
        self.go.current["venues"].append(copy.deepcopy(self.go.current["venues"][0]))
        r=self.run_preview(source(H+"\n"+C))
        self.assertEqual(r["status"],"held")
        self.assertIsNone(r["diagnostics"])

    def test_festival_existing_edition(self):
        h="Type;Date;Date de fin;Titre;Salle;Ville;Groupe"
        c="Festival;2027-06-01;2027-06-03;Festival fictif 2027;Salle fictive;Commune fictive;Fixture Alpha"
        r=self.run_preview(source(h+"\n"+c))
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual(r["diagnostics"]["festivalExistingEditionHint"],1)
        self.assertEqual(r["diagnostics"]["festivalPartialLineupHeld"],1)


if __name__=="__main__":
    unittest.main()
