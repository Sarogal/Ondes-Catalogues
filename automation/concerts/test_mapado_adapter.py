"""Offline visible Mapado detail lead regressions."""
import datetime as dt
import unittest
import mapado_adapter as m

SRC={"name":"Salle Exemple","city":"Douai","department":"59",
     "url":"https://tickets.example.org/","detailProfile":m.PROFILE}
URL="https://tickets.example.org/event/12345-band"
DAY=dt.date(2026,12,14)
FR=("<main><p>Jeudi4Févr. 202720:00</p><h1>Groupe Test</h1>"
    "<p>SALLE EXEMPLE - Club (59500)</p><p><strong>+ 1ère Partie</strong></p>"
    "<p>Le groupe joue du rock.</p><p>Tarif Plein : 21€</p>"
    "<p>Placement libre debout.<br>Début du concert à 20h.</p>"
    "<p>Numéro de licence : 123</p><h3>Autre artiste</h3></main>")


class MapadoTests(unittest.TestCase):
    def test_fr_and_en_same_id(self):
        a=m.candidate(FR,URL,SRC,DAY)
        self.assertIsNotNone(a)
        self.assertEqual(a["date"],"2027-02-04")
        self.assertEqual(a["localTime"],"20:00")
        self.assertEqual(a["leadArtist"],"Groupe Test")
        self.assertEqual(a["classification"],["Rock"])
        self.assertTrue(a["genreToConfirm"])
        self.assertFalse(a["publicationAllowed"])
        b=m.candidate(FR.replace("Jeudi4Févr. 202720:00","Thursday,Feb4, 202708:00 PM"),
                      URL.replace("/event/","/en/event/"),SRC,DAY)
        self.assertIsNotNone(b)
        self.assertEqual(a["candidateId"],b["candidateId"])

    def test_named_support_and_no_time_inference(self):
        b=m.candidate(FR.replace("+ 1ère Partie","+ 1ère Partie : Autre Groupe")
                       .replace("20h.","21h."),URL,SRC,DAY)
        self.assertIsNotNone(b)
        self.assertEqual(b["leadArtist"],"Groupe Test + Autre Groupe")
        self.assertIsNone(b["localTime"])

    def test_invalid_headers_and_cross_event_genre(self):
        for bad in (FR.replace("Jeudi","Vendredi"),FR.replace("2027","2026"),
                    FR.replace("59500","75000"),
                    FR.replace("SALLE EXEMPLE","AUTRE SALLE"),
                    FR.replace("<h1>","<h1 hidden>"),
                    FR.replace("Groupe Test</h1>","Festival Test</h1>"),
                    FR.replace("Le groupe joue du rock.","Concert annulé."),
                    FR.replace("Le groupe joue du rock.","Le groupe joue.").replace("Autre artiste","Rock"),
                    FR.replace("Début du concert","Ouverture des portes")):
            self.assertIsNone(m.candidate(bad,URL,SRC,DAY))
        self.assertIsNone(m.candidate(FR,URL.replace("tickets.example.org","other.example.org"),SRC,DAY))
        self.assertIsNone(m.candidate(FR,SRC["url"],SRC,DAY))
        self.assertIsNone(m.candidate(FR,URL,dict(SRC,detailProfile="unknown"),DAY))
