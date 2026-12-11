import unittest

from scripts import ondes_mail_csv_research as research


GO="grossesondes"
PO="ptitesondes"
HEADER="Type;Date;Artistes;Salle;Commune;Horaire;Tarif\n"
FIRST="Concert;01/05/2027;Fixture Alpha;Salle A;Ville A;20h00;15 €"
SECOND="Concert;03/05/2027;Fixture Beta;Salle B;Ville B;;Gratuit"


class CSVResearchTests(unittest.TestCase):
    def run_csv(self,text,app=GO):
        return research.analyze(text.encode("utf-8"),app)

    def test_explicit_independent_rows(self):
        r=self.run_csv(HEADER+FIRST+"\n"+SECOND)
        self.assertEqual(r["classification"],"structured_research")
        self.assertEqual(r["rowProvenance"],[[2],[3]])
        self.assertEqual(r["events"][0]["artists"],["Fixture Alpha"])
        self.assertEqual(r["events"][1]["artists"],["Fixture Beta"])
        self.assertNotIn("time",r["events"][1])
        self.assertEqual(r["events"][1]["priceCents"],0)
        self.assertFalse(r["publicationAllowed"])

    def test_other_delimiter_and_order(self):
        r=self.run_csv("Commune,Type,Salle,Artistes,Date\nVille A,Concert,Salle A,Fixture Alpha,2027-05-01")
        self.assertEqual(r["classification"],"structured_research")
        self.assertEqual(r["events"][0]["date"],"2027-05-01")

    def test_tab_bom_and_crlf(self):
        r=self.run_csv("\ufeff"+(HEADER+FIRST).replace(";", "\t").replace("\n","\r\n"))
        self.assertEqual(r["classification"],"structured_research")

    def test_po_and_scope(self):
        text="Type;Date;Titre;Salle;Commune\nSortie;2027-05-01;Fixture jeunesse;Salle A;Ville A"
        self.assertEqual(self.run_csv(text,PO)["events"][0]["kind"],"outing")
        self.assertEqual(self.run_csv(text,GO)["events"],[])
        self.assertEqual(self.run_csv(HEADER+FIRST,PO)["events"],[])

    def test_exact_duplicate_provenance(self):
        r=self.run_csv(HEADER+FIRST+"\n"+FIRST)
        self.assertEqual(r["duplicateBlocks"],1)
        self.assertEqual(r["rowProvenance"],[[2,3]])

    def test_slot_conflict_all_held(self):
        r=self.run_csv(HEADER+FIRST+"\n"+FIRST.replace("Fixture Alpha","Fixture Beta"))
        self.assertEqual(r["events"],[])
        self.assertEqual(r["rowProvenance"],[])

    def test_no_inheritance_or_implicit_year(self):
        for bad in (SECOND.replace("Salle B",""),SECOND.replace("03/05/2027","03/05")):
            self.assertEqual(self.run_csv(HEADER+FIRST+"\n"+bad)["events"],[])

    def test_active_cells(self):
        for marker in ("=","+","-","@"):
            r=self.run_csv(HEADER+FIRST.replace("Fixture Alpha",marker+"Fixture Alpha"))
            self.assertEqual(r["quarantineReason"],"csv_active_cell")
            self.assertEqual(r["events"],[])

    def test_restrictions_and_change(self):
        for value in ("embargo","usage interne","annulation","reporté","nom de l’enfant","fixture@example.org"):
            r=self.run_csv(HEADER+FIRST+"\n"+SECOND.replace("Fixture Beta",value))
            self.assertEqual(r["classification"],"quarantined")
            self.assertEqual(r["events"],[])

    def test_malformed_unknown_and_hidden(self):
        for text in (HEADER+FIRST+"\n\n"+SECOND,
                     HEADER+FIRST.replace("Fixture Alpha",'"Fixture\nAlpha"'),
                     HEADER+FIRST.replace("Fixture Alpha","Fixture\u200bAlpha"),
                     HEADER.replace("Artistes","Inconnu")+FIRST,
                     HEADER+FIRST.replace("Fixture Alpha",'"Fixture Alpha'),
                     HEADER.replace("Commune","Ville;Commune")+FIRST):
            self.assertEqual(self.run_csv(text)["classification"],"quarantined")

    def test_bounds_and_binary(self):
        self.assertEqual(research.analyze(b"\xff",GO)["events"],[])
        self.assertEqual(research.analyze(b"a"*(research.MAX_BYTES+1),GO)["events"],[])
        self.assertEqual(self.run_csv(HEADER+"\n".join(
            [FIRST]*research.DISCOVERY_MAX_ROWS))["events"],[])

    def test_quoted_semicolon_artists(self):
        r=self.run_csv(HEADER+FIRST.replace("Fixture Alpha",'"Fixture Alpha;Fixture Beta"'))
        self.assertEqual(r["events"][0]["artists"],["Fixture Alpha","Fixture Beta"])


if __name__=="__main__":
    unittest.main()
