"""Offline, exact-source regression for recurring festival updates."""
from copy import deepcopy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))

from grossesondes_existing_official_updates import (
    apply_independently_verified_updates, linked_pages, page,
    signed_rotation, listed_artists, advertised_passes,
    current_official_ticket_city, current_visible_artist_card_roster,
)
from grossesondes_cloud_sync import _verified_official_update_delta

DAY = "2026-11-22"
MOZHELL = "https://www.mozhell.fr/fr/"
ARTICLE = "https://www.mozhell.fr/fr/3-groupes-annonces-et-billetterie-ouverte"
MOTO = "https://www.motocultor-festival.com/"
MOTO_NEWS = MOTO + "actualites/21-nouveaux-groupes/"

def festival(slug, site, *, lineup=None, dates=("2027-07-23", "2027-07-25"), price=None):
    names = [] if lineup is None else lineup
    return {"slug": slug, "name": slug + " 2027",
            "startDate": dates[0], "endDate": dates[1],
            "officialSite": site, "lineup": names,
            "bands": len(names), "price": price,
            "notes": "Édition future", "lastVerified": "2026-11-18",
            "auditSources": [site],
            "showOnMap": False, "lat": None, "lon": None}

def doc(*rows):
    return {"schema": 1, "generatedAt": "2026-11-18",
            "festivals": [deepcopy(r) for r in rows]}

HOME = (
    "<main><h1>MozHell Open Air 2027</h1>"
    "<p>Festival métal en 2027 les 23, 24, 25 juillet.</p>"
    '<a href="/fr/3-groupes-annonces-et-billetterie-ouverte">'
    "3 groupes annoncés et billetterie ouverte</a>"
    '<a href="https://outside.example/programmation">Fake</a>'
    "</main>")
NEWS = (
    "<article><p>Ultra Vomit débarque au MozHell en 2027 ! "
    "Aux côtés de THE ARRS et LocoMuerte.</p>"
    "<h2>Trois groupes, trois énergies</h2><ul>"
    "<li><strong>Ultra Vomit</strong> c'est le metal parodique.</li>"
    "<li><strong>THE ARRS</strong> fait son retour.</li>"
    "<li><strong>LocoMuerte</strong> débarque pour le crossover.</li>"
    "</ul><h2>Early pass 3 jours</h2>"
    "<p>Les PASS 3 jours sont en vente au tarif early de "
    "129,90€ (hors frais). Disponibles en quantité limitée.</p>"
    "</article>")
MOTO_HOME = (
    "<main><h1>Motocultor Festival 2027 — 19 au 22 août 2027</h1>"
    "<p>Programmation 2027 : groupes annoncés.</p>"
    '<a href="/actualites/21-nouveaux-groupes/">'
    "21 nouveaux noms rejoignent l'affiche</a></main>")
MOTO_ARTICLE = (
    "<main><article><h1>21 nouveaux noms rejoignent l'affiche !</h1>"
    "<p>La 18e édition continue avec 21 nouveaux groupes "
    "attendus du 19 au 22 août à Carhaix :</p>"
    "<p>Alestorm, Cavalera Chaos A.D., DevilDriver, Eluveitie, "
    "Gogol Bordello, Katatonia, Sventevith, Agriculture, "
    "Flotsam &amp; Jetsam, Grima, Villagers of Ioannina City, "
    "Dirty Sound Magnet, Godsleep, Gorod, Holy Fawn, "
    "Les Bâtards du Roi, Les Garçons Bouchers, Lion’s Law, "
    "Spitting Glass, Suicidal Angels et VCTMS.</p>"
    "</article></main>")



class VisibleProgrammeCardPublisherTests(unittest.TestCase):
    SITE = "https://northern-festival.example.org/"
    KNOWN = ["Old Thunder", "Iron Wolf"]
    HOME = (
        '<main><h1>Northern Festival 2027 — 23 au 25 juillet 2027</h1>'
        '<section id="programmation"><div>Programmation 2027</div>'
        '<article><img alt="Old Thunder"><a aria-label="Écouter Old Thunder" '
        'href="https://open.spotify.com/artist/Ab123">Écouter</a></article>'
        '<article><div>Iron Wolf</div><a aria-label="Écouter Iron Wolf" '
        'href="https://open.spotify.com/artist/Cd456">Écouter</a></article>'
        '<article><img alt="New Storm"><a aria-label="Écouter New Storm" '
        'href="https://open.spotify.com/intl-fr/artist/Ef789">Écouter</a></article>'
        '<article><div>Storm &amp; River</div><a aria-label="Écouter Storm &amp; River" '
        'href="https://open.spotify.com/artist/Gh123">Écouter</a></article>'
        '<article><div>Prochaine annonce</div><form><img alt="loader"></form></article>'
        '</section></main>')

    def row(self):
        return dict(festival("northern-festival", self.SITE,
                             lineup=list(self.KNOWN)),
                    name="Northern Festival")

    def test_exact_dated_programme_and_signed_edition(self):
        self.assertEqual(current_visible_artist_card_roster(
            self.HOME, self.row(), DAY),
            self.KNOWN + ["New Storm", "Storm & River"])

    def test_old_undated_and_conflicting_programme_labels_are_not_proof(self):
        for html in (
            self.HOME.replace("Programmation 2027", "Programmation 2026"),
            self.HOME.replace("Programmation 2027", "Programmation"),
            self.HOME.replace("Programmation 2027</div>",
                              "Programmation 2027</div><div>Programmation 2026</div>"),
            self.HOME.replace("23 au 25 juillet", "24 au 26 juillet"),
            self.HOME.replace("Northern Festival 2027", "Other Festival 2027"),
            self.HOME.replace("Northern Festival 2027", "Northern Festival 2027 annulé"),
        ):
            with self.subTest(html=html):
                self.assertEqual(current_visible_artist_card_roster(
                    html, self.row(), DAY), [])

    def test_structured_date_conflict_refuses_visible_card_route(self):
        conflict = ('<script type="application/ld+json">'
                    '{"@type":"MusicFestival","name":"Northern Festival 2027",'
                    '"startDate":"2027-07-24","endDate":"2027-07-26"}'
                    '</script>')
        self.assertEqual(current_visible_artist_card_roster(
            self.HOME + conflict, self.row(), DAY), [])

    def test_no_anchor_cancelled_or_expired_edition(self):
        self.assertEqual(current_visible_artist_card_roster(
            self.HOME, dict(self.row(), lineup=["Other One", "Other Two"]), DAY), [])
        self.assertEqual(current_visible_artist_card_roster(
            self.HOME, dict(self.row(), cancelled=True), DAY), [])
        self.assertEqual(current_visible_artist_card_roster(
            self.HOME, self.row(), "2027-07-26"), [])

    def test_generated_counts_follow_new_artists_in_same_pass(self):
        row = dict(self.row(), source=self.SITE,
                   notes="2 artistes nommément confirmés dans la programmation publiée.",
                   verificationStatus="Dates confirmées ; 2 artistes annoncés")
        signed = doc(row)
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda url: self.HOME, limit=1, tick=0)
        new = out["festivals"][0]
        self.assertEqual(new["bands"], 4)
        self.assertEqual(new["notes"], row["notes"].replace("2 artistes", "4 artistes"))
        self.assertEqual(new["verificationStatus"], "Dates confirmées ; 4 artistes annoncés")
        self.assertTrue(_verified_official_update_delta(row, new))
        self.assertEqual(report["accepted_changes"][0]["artists_added"], 2)
        for edit in (dict(verificationStatus="Complet ; 4 artistes annoncés"),
                     dict(notes=new["notes"] + " Complet."), dict(lat=45.0),
                     dict(lineup=list(reversed(new["lineup"])))):
            self.assertFalse(_verified_official_update_delta(row, dict(new, **edit)))

    def test_actual_publisher_additive_delta_no_extra_fetch(self):
        row = self.row()
        signed = doc(row)
        calls = []
        def fetch(url):
            calls.append(url)
            if url != self.SITE:
                raise AssertionError("Unexpected external fetch")
            return self.HOME
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=fetch, limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(updated["lineup"], self.KNOWN + ["New Storm", "Storm & River"])
        self.assertEqual(updated["bands"], 4)
        self.assertEqual(updated["startDate"], row["startDate"])
        self.assertEqual(updated["endDate"], row["endDate"])
        self.assertEqual(signed["festivals"][0], row)
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(calls, [self.SITE])


class ReviewedVenueCommuneTests(unittest.TestCase):
    SITE = "https://billetterie.leplan.com/en/event/871004-we-metal-fest-2027"
    OTHER = "https://www.jardinmoderne.org/agenda/superbowl-of-hardcore-2027/"
    TOURISM = "https://www.tourisme-rennes.com/sortir/superbowl-of-hardcore/"
    TICKET = ("<main><h1>WE METAL FEST 2027</h1><p>LE PLAN (RIS-ORANGIS)</p>"
              "<p>Le Plan présente le WE METAL FEST 2027, festival qui se déroule "
              "au Plan à Ris-Orangis (91) du vendredi 02 avril au dimanche 04 avril 2027.</p>"
              "</main>")
    ANNOUNCEMENT = ("<main><h2>Superbowl of Hardcore 2027</h2>"
                    "<p>Du vendredi 25 au 26 juin 2027</p></main>")
    ADDRESS = ("<main><h1>Superbowl of Hardcore</h1><h2>Dates</h2>"
               "<p>Du 25 juin 2027 au 26 juin 2027</p><h2>Adresse</h2>"
               "<p>Le Jardin Moderne<br>11 rue du Manoir de Servigné<br>35000 Rennes</p>"
               "<button>Contacter</button></main>"
               "<footer>Office de tourisme 75000 Paris</footer>")

    def ticket_row(self):
        return dict(festival("we-metal-fest-2027", self.SITE,
                             dates=("2027-04-02", "2027-04-04")),
                    name="We Metal Fest 2027", source=self.SITE,
                    city=None, department=None, venue=None, status="Annoncé")

    def superbowl_row(self):
        return dict(festival("superbowl-of-hardcore-2027", self.OTHER,
                             dates=("2027-06-25", "2027-06-26")),
                    name="Superbowl of Hardcore 2027", source=self.OTHER,
                    city=None, department=None, venue=None, status="Annoncé")

    def test_explicit_venue_ticket_current_city_and_conflicts(self):
        from grossesondes_reviewed_venue_city import reviewed_current_city
        row = self.ticket_row()
        proof = reviewed_current_city(row, self.TICKET, lambda _: self.fail("Extra fetch"))
        self.assertEqual((proof["city"], proof["reviewed_department"]), ("Ris-Orangis", "91"))
        for bad in (self.TICKET.replace("dimanche 04", "dimanche 11"),
                    self.TICKET.replace("LE PLAN (RIS-ORANGIS)", "LE PLAN (PARIS)"),
                    self.TICKET.replace("au Plan à", "au Caveau à"),
                    self.TICKET.replace("festival qui", "festival annulé qui"),
                    self.TICKET.replace("2027", "2026")):
            self.assertIsNone(reviewed_current_city(row, bad, lambda _: self.fail("Extra fetch")))

    def test_tourism_address_rechecked_for_exact_current_edition(self):
        from grossesondes_reviewed_venue_city import reviewed_current_city
        row = self.superbowl_row()
        calls = []
        def read(url):
            calls.append(url)
            return self.ADDRESS
        proof = reviewed_current_city(row, self.ANNOUNCEMENT, read)
        self.assertEqual(calls, [self.TOURISM])
        self.assertEqual((proof["city"], proof["access_postcode"]), ("Rennes", "35000"))
        for bad in (self.ADDRESS.replace("26 juin 2027", "27 juin 2027"),
                    self.ADDRESS.replace("Le Jardin Moderne", "Autre salle"),
                    self.ADDRESS.replace("<h2>Adresse</h2>", "<h2>Contact</h2>"),
                    self.ADDRESS.replace("<p>Le Jardin", "<p hidden>Le Jardin")):
            self.assertIsNone(reviewed_current_city(row, self.ANNOUNCEMENT, lambda _: bad))
        self.assertIsNone(reviewed_current_city(
            dict(row, officialSite="https://evil.example/"), self.ANNOUNCEMENT,
            lambda _: self.fail("Unreviewed source")))

    def test_only_reviewed_box_office_enters_signed_rotation(self):
        row = self.ticket_row()
        other = dict(row, slug="unrelated-2027", name="Unrelated 2027",
                     officialSite="https://www.billetweb.fr/unrelated-2027",
                     source="https://www.billetweb.fr/unrelated-2027")
        rotated = signed_rotation(doc(row, other), DAY, limit=8)
        self.assertEqual([url for url, _ in rotated], [self.SITE])

    def test_publisher_commune_marker_and_exact_external_address_audit(self):
        from official_admin_communes import search_url
        for row, city, dept, code, sources in (
                (self.ticket_row(), "Ris-Orangis", "91", "91521", {self.SITE: self.TICKET}),
                (self.superbowl_row(), "Rennes", "35", "35238",
                 {self.OTHER: self.ANNOUNCEMENT, self.TOURISM: self.ADDRESS})):
            with self.subTest(city=city):
                def admin(actual, department):
                    self.assertEqual((actual, department), (city, dept))
                    return {"city": city, "lat": 48.0, "lon": 2.0,
                            "codeInsee": code, "geoSource": search_url(city)}
                before = doc(row)
                out, report = apply_independently_verified_updates(
                    before, before, DAY, fetch=sources.__getitem__,
                    commune_resolver=admin, limit=1, tick=0)
                updated = out["festivals"][0]
                self.assertEqual(updated["city"], city)
                self.assertTrue(updated["showOnMap"])
                self.assertEqual(updated["geoPrecision"], "commune")
                self.assertIsNone(updated["venue"])
                self.assertTrue(_verified_official_update_delta(row, updated))
                self.assertFalse(_verified_official_update_delta(
                    row, dict(updated, auditSources=updated["auditSources"] + ["https://evil.example/"])))
                if city == "Rennes":
                    self.assertIn(self.TOURISM, updated["auditSources"])
                self.assertEqual(report["accepted"], [row["slug"]])


    def daily_ticket(self):
        names = ["Act Alpha", "Act Beta", "Act Gamma", "Act Delta",
                 "Act Epsilon", "Act Zeta", "Act Eta", "Act Theta", "Act Iota",
                 "Act Kappa", "Act Lambda", "Act Mu", "Act Nu", "Act Xi",
                 "Act Omicron", "Act Pi", "Act Rho", "Act Sigma", "Act Tau",
                 "Act Upsilon", "Act Phi", "Act Chi"]
        html = self.TICKET.replace("</main>",
            "<p>Un line-up de 22 artistes répartis sur les 3 jours.</p>"
            "<h3>LINE UP :</h3>"
            "<p>Vendredi 02 avril : " + " + ".join(names[:4]) + "</p>"
            "<p>Samedi 03 avril : " + " + ".join(names[4:13]) + "</p>"
            "<p>Dimanche 04 avril : " + " + ".join(names[13:]) + "</p>"
            "<h3>TARIFS :</h3><p>PASS 3 Jours : 79€</p>"
            "<footer><p>Autre artiste</p></footer></main>")
        return html, names

    def test_reviewed_ticket_daily_lineup_exact_count(self):
        from grossesondes_existing_official_updates import reviewed_ticket_daily_artists
        html, names = self.daily_ticket()
        row = self.ticket_row()
        self.assertEqual(reviewed_ticket_daily_artists(self.SITE, html, row, DAY), names)
        self.assertEqual(reviewed_ticket_daily_artists(
            self.SITE, html.replace("</p><p>Samedi", "<br>Samedi")
                           .replace("</p><p>Dimanche", "<br>Dimanche"),
            row, DAY), names)

    def test_reviewed_ticket_daily_lineup_rejects_bad_evidence(self):
        from grossesondes_existing_official_updates import reviewed_ticket_daily_artists
        html, _ = self.daily_ticket()
        row = self.ticket_row()
        for bad in (html.replace("22 artistes", "23 artistes"),
                    html.replace("Samedi 03 avril", "Vendredi 03 avril"),
                    html.replace("Dimanche 04 avril", "Dimanche 11 avril"),
                    html.replace("Act Chi", "Act Alpha"),
                    html.replace("<p>Dimanche", "<p hidden>Dimanche"),
                    html.replace("2027", "2026"),
                    html.replace("LINE UP :", "PARTENAIRES :"),
                    html.replace("Act Chi", "Act Chi; autre annonce")):
            self.assertEqual(reviewed_ticket_daily_artists(self.SITE, bad, row, DAY), [])
        self.assertEqual(reviewed_ticket_daily_artists(
            "https://example.org/", html, row, DAY), [])
        self.assertEqual(reviewed_ticket_daily_artists(
            self.SITE, html, row, "2027-04-05"), [])

    def test_reviewed_ticket_daily_lineup_publisher_delta(self):
        html, names = self.daily_ticket()
        row = self.ticket_row()
        before = doc(row)
        out, report = apply_independently_verified_updates(
            before, before, DAY, fetch={self.SITE: html}.__getitem__,
            commune_resolver=lambda *_: None, limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(updated["lineup"], names)
        self.assertEqual(updated["bands"], 22)
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertEqual(report["accepted_changes"][0]["artists_added"], 22)



    def category_ticket(self):
        html, _ = self.daily_ticket()
        return html.replace("<p>PASS 3 Jours : 79€</p>",
            "<p>PASS 3 Jours : Tarif Plein = 79€ / Tarif réduit = 74€ / "
            "Tarif adhérent Le Plan/L'Empreinte = 69€</p>"
            "<p>PASS 1 Jour : Tarif Plein = 35€ / Tarif réduit = 32€ / "
            "Tarif adhérent Le Plan/L'Empreinte = 29€</p>"
            "<p>Pour les Adhérents, merci de réserver vos pass.</p>")

    def test_reviewed_category_tariffs_exact_labels(self):
        from grossesondes_announced_tariffs import reviewed_category_tariffs, parse_announced_tariffs
        row = self.ticket_row()
        html = self.category_ticket()
        summary = reviewed_category_tariffs(self.SITE, html, row, DAY)
        self.assertIsNotNone(summary)
        parsed, age = parse_announced_tariffs(summary, row)
        self.assertIsNone(age)
        self.assertEqual(len(parsed), 6)
        self.assertEqual(parsed["3 jours (plein)"][1], "79 €")
        self.assertEqual(parsed["1 jour (adhérent Le Plan/L'Empreinte)"][1], "29 €")
        self.assertNotIn("ouverte", summary)
        self.assertIsNone(parse_announced_tariffs(summary, dict(row, source="https://example.fr/")))
        self.assertEqual(reviewed_category_tariffs(self.SITE, html.replace("</p><p>PASS 1", "<br>PASS 1"), row, DAY), summary)

    def test_reviewed_category_tariffs_conflicts(self):
        from grossesondes_announced_tariffs import reviewed_category_tariffs
        row, html = self.ticket_row(), self.category_ticket()
        for bad in (html.replace("PASS 1 Jour", "PASS 4 Jours"),
                    html.replace("PASS 1 Jour", "PASS 3 Jours"),
                    html.replace("Tarif réduit = 32", "Tarif Plein = 32"),
                    html.replace("Tarif Plein = 35€ / ", ""),
                    html.replace("29€","0€"),
                    html.replace("69€", "69€ / inconnu"),
                    html.replace("2027", "2026")):
            self.assertIsNone(reviewed_category_tariffs(self.SITE, bad, row, DAY))
        self.assertIsNone(reviewed_category_tariffs("https://example.fr/", html, row, DAY))

    def test_reviewed_category_tariffs_publisher(self):
        from grossesondes_announced_tariffs import parse_announced_tariffs
        row = self.ticket_row()
        before = doc(row)
        out, report = apply_independently_verified_updates(
            before, before, DAY, fetch={self.SITE: self.category_ticket()}.__getitem__,
            commune_resolver=lambda *_: None, limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(len(parse_announced_tariffs(updated["price"], row)[0]), 6)
        self.assertEqual(updated["bands"], 22)
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertIn("price", report["accepted_changes"][0]["fields"])

    def legacy_venue_metadata(self, row):
        return dict(row, notes="Édition annoncée sur une page du site officiel ; dates visibles revérifiées. Lieu, séances, tarifs et coordonnées à confirmer.",
                    verificationStatus="Édition vérifiée sur une annonce officielle de la salle ; lieu et coordonnées de la nouvelle édition à confirmer",
                    sourceConfidence="Site officiel (HTML visible vérifié indépendamment)")

    def reviewed_metadata_fixture(self, precise=False):
        from official_admin_communes import search_url
        row = self.legacy_venue_metadata(self.superbowl_row() if precise else self.ticket_row())
        city, code, sources = (("Rennes","35238",{self.OTHER:self.ANNOUNCEMENT,self.TOURISM:self.ADDRESS})
                               if precise else ("Ris-Orangis","91521",{self.SITE:self.category_ticket()}))
        before = doc(row)
        out,_ = apply_independently_verified_updates(
            before,before,DAY,fetch=sources.__getitem__,limit=1,tick=0,
            commune_resolver=lambda *_:{"city":city,"codeInsee":code,
                                        "lat":48.1,"lon":2.0,"geoSource":search_url(city)})
        if precise:
            out,_ = apply_independently_verified_updates(
                out,out,DAY,fetch=sources.__getitem__,limit=1,tick=0,
                commune_resolver=lambda *_:None)
        return out,sources

    def test_reviewed_venue_metadata_publisher_repairs_legacy_note_only(self):
        for precise in (False,True):
            with self.subTest(precise=precise):
                before,sources = self.reviewed_metadata_fixture(precise)
                old = before["festivals"][0]
                out,report = apply_independently_verified_updates(
                    before,before,DAY,fetch=sources.__getitem__,limit=1,tick=0,
                    commune_resolver=lambda *_:None)
                new = out["festivals"][0]
                changed = {k for k in set(old)|set(new) if old.get(k)!=new.get(k)}
                self.assertEqual(changed,{"notes","verificationStatus"})
                self.assertNotIn("tarifs et coordonnées à confirmer",new["notes"])
                self.assertIn("bâtiment" if precise else "commune",new["notes"])
                self.assertTrue(_verified_official_update_delta(old,new))
                self.assertFalse(_verified_official_update_delta(old,dict(new,notes="Billetterie ouverte")))
                self.assertFalse(_verified_official_update_delta(old,dict(new,lastVerified="2026-11-23")))
                self.assertEqual(report["accepted"],[old["slug"]])
                again,_ = apply_independently_verified_updates(
                    out,out,DAY,fetch=sources.__getitem__,limit=1,tick=0,
                    commune_resolver=lambda *_:None)
                self.assertEqual(again,out)

    def test_reviewed_venue_metadata_refuses_custom_notes_and_unproven_pins(self):
        from grossesondes_existing_official_updates import reconciled_reviewed_venue_metadata
        for precise in (False,True):
            before,_ = self.reviewed_metadata_fixture(precise)
            old = before["festivals"][0]
            self.assertIsNotNone(reconciled_reviewed_venue_metadata(old))
            for bad in (dict(old, notes="Note personnalisée"),dict(old, status="Annulé"),
                        dict(old, geoVerification=dict(old["geoVerification"],proofMode="fake")),
                        dict(old, showOnMap=False),dict(old, auditSources=[])):
                self.assertIsNone(reconciled_reviewed_venue_metadata(bad))



class CurrentEditionPostalAccessTests(unittest.TestCase):
    SITE = "https://festival-exemple.fr/"
    INFO = SITE + "infos-pratiques/"
    SPLIT = ("<main><h1>Infos pratiques</h1><p>La 14ème édition de "
             "Festival Exemple aura lieu du 29 au 31 juillet 2027 "
             "à Parc des Musiques, avec une soirée warm up le jeudi 29 juillet "
             "et 2 jours de festival vendredi 30 et samedi 31 juillet !</p>"
             "<h3>Venir</h3><p>Parc des Musiques, 59500 Douai - FRANCE</p>"
             "<h3>Parking</h3><p>Parking de secours, 75000 Paris</p>"
             "<p>En cas d'annulation, voir les conditions générales.</p></main>")
    SINGLE = ("<main><h1>Festival Exemple 2027</h1>"
              "<p>Samedi 10 avril 2027</p>"
              "<p>Dès 18h · Concerts à 20h · Salle des Musiques · Douai (59)</p>"
              "<h3>Comment venir ?</h3><p>Salle des Musiques<br>59500 Douai</p>"
              "</main>")

    def row(self, dates):
        row = festival("festival-exemple-2027", self.SITE, dates=dates)
        row.update(name="Festival Exemple 2027", city=None, department=None, venue=None)
        return row

    def test_explicit_split_warmup_and_current_venue_postal_address(self):
        from grossesondes_existing_official_updates import current_edition_postal_access
        row = self.row(("2027-07-30", "2027-07-31"))
        self.assertEqual(current_edition_postal_access(self.SPLIT, row, DAY),
                         ("Douai", "59500"))
        for invalid in (
            self.SPLIT.replace("2027", "2026"),
            self.SPLIT.replace("le jeudi 29", "le vendredi 29"),
            self.SPLIT.replace("à Parc des Musiques", "à Autre Salle"),
            self.SPLIT.replace("<h3>Venir</h3>", "<h3>Contact</h3>"),
            self.SPLIT.replace("<p>Parc des Musiques,", "<p hidden>Parc des Musiques,"),
            self.SPLIT.replace("<h3>Parking</h3><p>Parking de secours, 75000 Paris",
                               "<h3>Venir</h3><p>Parc des Musiques, 75000 Paris"),
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(current_edition_postal_access(invalid, row, DAY))

    def test_single_day_banner_and_postal_address_must_agree(self):
        from grossesondes_existing_official_updates import current_edition_postal_access
        row = self.row(("2027-04-10", "2027-04-10"))
        self.assertEqual(current_edition_postal_access(self.SINGLE, row, DAY),
                         ("Douai", "59500"))
        for invalid in (
            self.SINGLE.replace("Samedi", "Vendredi"),
            self.SINGLE.replace("10 avril", "11 avril"),
            self.SINGLE.replace("2027", "2026"),
            self.SINGLE.replace("Douai (59)", "Lille (59)"),
            self.SINGLE.replace("Douai (59)", "Douai (62)"),
            self.SINGLE.replace("59500 Douai", "75000 Paris"),
            self.SINGLE.replace("Salle des Musiques<br>", "Autre Salle<br>"),
            self.SINGLE.replace("<h1>", "<h1 hidden>"),
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(current_edition_postal_access(invalid, row, DAY))

    def test_single_day_date_div_is_visible_isolated_and_not_conflicting(self):
        from grossesondes_existing_official_updates import current_edition_postal_access
        row = self.row(("2027-04-10", "2027-04-10"))
        actual_shape = self.SINGLE.replace(
            "<p>Samedi 10 avril 2027</p>",
            '<div class="date-banner">Samedi 10 avril 2027</div>')
        self.assertEqual(current_edition_postal_access(actual_shape, row, DAY),
                         ("Douai", "59500"))
        for invalid in (
            actual_shape.replace('class="date-banner"', "hidden"),
            actual_shape.replace('class="date-banner"', 'style="display:none"'),
            actual_shape.replace("Samedi 10 avril", "Vendredi 10 avril"),
            actual_shape.replace("Samedi 10 avril", "Dimanche 11 avril"),
            actual_shape.replace("</div>", "</div><div>Dimanche 11 avril 2027</div>", 1),
            actual_shape.replace("Samedi 10 avril 2027</div>",
                                 "Samedi 10 avril <span>2027</span></div>"),
            actual_shape.replace("Samedi 10 avril 2027</div>",
                                 "Ancienne édition : Samedi 10 avril 2027</div>"),
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(current_edition_postal_access(invalid, row, DAY))
        row.update(venue=None, city=None, department=None)
        before = doc(row)
        from official_admin_communes import search_url
        def admin(city, dept):
            self.assertEqual((city, dept), ("Douai", "59"))
            return {"city": city, "lat": 50.37, "lon": 3.08,
                    "codeInsee": "59178", "geoSource": search_url(city)}
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch={self.SITE: actual_shape}.__getitem__, commune_resolver=admin)
        updated = after["festivals"][0]
        self.assertTrue(updated["showOnMap"])
        self.assertEqual(updated["geoPrecision"], "commune")
        self.assertIsNone(updated["venue"])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_single_day_semantic_address_requires_access_heading_and_exact_banner(self):
        from grossesondes_existing_official_updates import current_edition_postal_access
        from official_admin_communes import search_url
        row = self.row(("2027-04-10", "2027-04-10"))
        html = self.SINGLE.replace(
            "<p>Samedi 10 avril 2027</p>",
            '<div class="date-banner">Samedi 10 avril 2027</div>').replace(
            "<p>Salle des Musiques<br>59500 Douai</p>",
            "<address>Salle des Musiques<br/>59500 Douai</address>")
        self.assertEqual(current_edition_postal_access(html, row, DAY),
                         ("Douai", "59500"))
        for invalid in (
            html.replace("<address>", "<address hidden>"),
            html.replace("<address>", '<address style="visibility:hidden">'),
            html.replace("<h3>Comment venir ?</h3>", "<h3>Contact</h3>"),
            html.replace("<address>", "<footer><address>").replace(
                "</address>", "</address></footer>"),
            html.replace("59500 Douai", "59000 Lille"),
            html.replace("59500 Douai", "75000 Paris"),
            html.replace("Salle des Musiques<br/>", "Autre Salle<br/>"),
            html.replace("</address>", "</address><address>Salle des Musiques<br/>59000 Lille</address>"),
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(current_edition_postal_access(invalid, row, DAY))
        before = doc(row)
        def admin(city, dept):
            self.assertEqual((city, dept), ("Douai", "59"))
            return {"city": city, "lat": 50.37, "lon": 3.08,
                    "codeInsee": "59178", "geoSource": search_url(city)}
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch={self.SITE: html}.__getitem__, commune_resolver=admin)
        updated = after["festivals"][0]
        self.assertTrue(updated["showOnMap"])
        self.assertEqual(updated["geoPrecision"], "commune")
        self.assertIsNone(updated["venue"])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_access_diagnostics_cover_combined_page_structure_and_calendar_gate(self):
        from grossesondes_existing_official_updates import current_edition_postal_access
        row = self.row(("2027-04-10", "2027-04-10"))
        # Reproduce the combined structural features of an observed festival
        # site, with fictional content and no network dependency.
        html = ('<html><head><title>Festival Exemple 2027</title></head>'
                '<body><main><div class="hero"><div aria-hidden="true">'
                '<span></span></div><div><h1 class="sr-only">Festival Exemple 2027</h1>'
                '<div><svg aria-hidden="true"><line x1="0" x2="1"></line></svg>'
                '<img alt="Festival Exemple" src="/logo.webp"/></div>'
                '<div>Samedi 10 avril 2027</div>'
                '<p>Dès 18h · Concerts à 20h · Salle des Musiques · Douai (59)</p>'
                '<p>Artiste A<i>✶</i><span>Artiste B</span></p>'
                '<div><a href="#billetterie">Réserver</a></div></div></div>'
                '<nav><ul><li><a href="#acces">Douai</a></li></ul></nav>'
                '<section><h2>Le line-up</h2><article><h3>Artiste A</h3></article></section>'
                '<section><h2>Infos pratiques</h2><h3>Date</h3>'
                '<p>Samedi 10 avril 2027</p><h3>Lieu</h3>'
                '<p>Salle des Musiques<br/>Douai (59)</p>'
                '<div id="acces"><div><h3>Comment venir ?</h3>'
                '<address>Salle des Musiques<br/>59500 Douai</address>'
                '<ul><li>Covoiturage</li></ul></div>'
                '<div><iframe title="Carte"></iframe></div></div></section>'
                '</main><footer><address>Autre adresse, 75000 Paris</address></footer>'
                '</body></html>')
        d = {}
        self.assertEqual(current_edition_postal_access(html, row, DAY, diagnostic=d),
                         ("Douai", "59500"))
        self.assertEqual(d["outcome"], "MATCHED_POSTAL_ACCESS")
        self.assertEqual(d["semantic_address_blocks"], 1)
        self.assertGreaterEqual(d["exact_date_blocks"], 1)
        for invalid, expected in (
            (html.replace("Comment venir ?", "Contact"), "NO_MATCHING_ACCESS_ADDRESS"),
            (html.replace("59500 Douai", "59000 Lille"), "ADDRESS_ADMINISTRATIVE_CONFLICT"),
            (html.replace("Samedi 10 avril 2027", "Dimanche 11 avril 2027", 1),
             "VISIBLE_DATE_CONFLICT"),
            (html.replace("Salle des Musiques · Douai (59)", "Salle des Musiques"),
             "NO_MATCHING_EDITION_VENUE_BANNER"),
        ):
            with self.subTest(expected=expected):
                d = {}
                self.assertIsNone(current_edition_postal_access(invalid, row, DAY, diagnostic=d))
                self.assertEqual(d["outcome"], expected)
        before = doc(row)
        from unittest.mock import patch
        with patch("grossesondes_existing_official_updates.artist_profile_calendar_intervals",
                   return_value=set()):
            after, report = apply_independently_verified_updates(
                before, before, DAY, limit=1, tick=0,
                fetch={self.SITE: html}.__getitem__, commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        diagnostics = report["official_edition_diagnostics"][0]["postal_access_diagnostic"]
        self.assertEqual(diagnostics, [{"outcome": "CALENDAR_GATE_REJECTED"}])

    def test_signed_one_evening_calendar_requires_explicit_bounded_local_times(self):
        import json
        from datetime import date
        from grossesondes_existing_official_updates import (
            signed_evening_structured_date, artist_profile_calendar_intervals,
            current_edition_postal_access,
        )
        row = self.row(("2027-04-10", "2027-04-10"))
        event = {"@type": "MusicEvent", "name": row["name"],
                 "startDate": "2027-04-10T18:00:00+02:00",
                 "endDate": "2027-04-11T02:00:00+02:00",
                 "eventStatus": "https://schema.org/EventScheduled"}
        def html(events, base=self.SINGLE):
            return base + '<script type="application/ld+json">' + json.dumps(
                {"@graph": events}) + "</script>"
        dates = (date(2027, 4, 10), date(2027, 4, 10))
        good = html([event])
        diagnostic = {}
        self.assertEqual(signed_evening_structured_date(good, row, diagnostic=diagnostic), dates)
        self.assertEqual(diagnostic["outcome"], "SIGNED_EVENING_CORROBORATED")
        self.assertEqual(artist_profile_calendar_intervals([(self.SITE, good)], row, DAY), {dates})
        self.assertEqual(current_edition_postal_access(good, row, DAY), ("Douai", "59500"))
        for bad in (
            html([dict(event, endDate="2027-04-11")]),
            html([dict(event, endDate="2027-04-11T10:00:00+02:00")]),
            html([dict(event, startDate="2027-04-10T12:00:00+02:00")]),
            html([dict(event, endDate="2027-04-11T02:00:00+01:00")]),
            html([dict(event, endDate="2027-04-12T02:00:00+02:00")]),
            html([dict(event, eventStatus="https://schema.org/EventPostponed")]),
            html([event, dict(event, endDate="2027-04-11T03:00:00+02:00")]),
            html([event], self.SINGLE.replace("10 avril 2027", "11 avril 2027")),
            html([event], self.SINGLE + "<p>Festival annulé</p>"),
            html([event], self.SINGLE + "<p>Festival Exemple 2027 : dimanche 11 avril 2027</p>"),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(signed_evening_structured_date(bad, row))
                self.assertIsNone(current_edition_postal_access(bad, row, DAY))
        self.assertIsNone(signed_evening_structured_date(
            good, dict(row, endDate="2027-04-11")))
        self.assertIsNone(signed_evening_structured_date(good, dict(row, cancelled=True)))

    def test_signed_single_day_missing_end_is_not_a_calendar_conflict(self):
        import json
        from datetime import date
        from grossesondes_existing_official_updates import (
            signed_single_day_missing_structured_end, artist_profile_calendar_intervals,
            current_edition_postal_access,
        )
        from official_admin_communes import search_url
        row = self.row(("2027-04-10", "2027-04-10"))
        event = {"@type": "MusicEvent", "name": row["name"],
                 "startDate": "2027-04-10T18:00:00+02:00",
                 "eventStatus": "https://schema.org/EventScheduled"}
        def html(events, base=self.SINGLE):
            return base + '<script type="application/ld+json">' + json.dumps(
                {"@graph": events}) + "</script>"
        dates = (date(2027, 4, 10), date(2027, 4, 10))
        good = html([event])
        diagnostic = {}
        self.assertEqual(signed_single_day_missing_structured_end(
            good, row, diagnostic=diagnostic), dates)
        self.assertEqual(diagnostic["outcome"], "SIGNED_DAY_CORROBORATED_WITHOUT_END")
        self.assertEqual(artist_profile_calendar_intervals([(self.SITE, good)], row, DAY), {dates})
        self.assertEqual(current_edition_postal_access(good, row, DAY), ("Douai", "59500"))
        for raw in ("2027-04-10", "2027-04-10T18:00:00"):
            self.assertEqual(signed_single_day_missing_structured_end(
                html([dict(event, startDate=raw)]), row), dates)
        for bad in (
            html([dict(event, startDate="2027-04-11")]),
            html([dict(event, startDate="2027-04-10T18:00:00+01:00")]),
            html([dict(event, startDate="2027-04-10T99:00:00")]),
            html([dict(event, startDate=None)]),
            html([dict(event, endDate="2027-04-11")]),
            html([dict(event, endDate="")]),
            html([dict(event, eventStatus="https://schema.org/EventCancelled")]),
            html([dict(event, eventStatus="https://schema.org/EventPostponed")]),
            html([event, dict(event, startDate="2027-04-11")]),
            html([event, dict(event, endDate="2027-04-11")]),
            html([event, dict(event, startDate="2027-04-10T19:00:00+02:00")]),
            html([event], self.SINGLE.replace("10 avril 2027", "11 avril 2027")),
            html([event], self.SINGLE + "<p>Festival annulé</p>"),
            html([event], self.SINGLE + "<p>Festival Exemple 2027 : dimanche 11 avril 2027</p>"),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(signed_single_day_missing_structured_end(bad, row))
                self.assertIsNone(current_edition_postal_access(bad, row, DAY))
        self.assertIsNone(signed_single_day_missing_structured_end(
            good, dict(row, endDate="2027-04-11")))
        self.assertIsNone(signed_single_day_missing_structured_end(good, dict(row, cancelled=True)))
        before = doc(row)
        def admin(city, dept):
            self.assertEqual((city, dept), ("Douai", "59"))
            return {"city": city, "lat": 50.37, "lon": 3.08,
                    "codeInsee": "59178", "geoSource": search_url(city)}
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch={self.SITE: good}.__getitem__, commune_resolver=admin)
        updated = after["festivals"][0]
        self.assertTrue(updated["showOnMap"])
        self.assertEqual(updated["geoPrecision"], "commune")
        self.assertEqual((updated["startDate"], updated["endDate"]),
                         (row["startDate"], row["endDate"]))
        self.assertIsNone(updated["venue"])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_signed_delta_uses_only_administrative_centre_not_venue_pin(self):
        from official_admin_communes import search_url
        for row, pages in (
            (self.row(("2027-07-30", "2027-07-31")),
             {self.SITE: ('<main><h1>Festival Exemple</h1>'
                          '<a href="/infos-pratiques/">Infos pratiques</a></main>'),
              self.INFO: self.SPLIT}),
            (self.row(("2027-04-10", "2027-04-10")), {self.SITE: self.SINGLE}),
        ):
            with self.subTest(row=row):
                before = doc(row)
                def admin(city, department):
                    self.assertEqual((city, department), ("Douai", "59"))
                    return {"city": city, "lat": 50.37, "lon": 3.08,
                            "codeInsee": "59178", "geoSource": search_url(city)}
                after, report = apply_independently_verified_updates(
                    before, before, DAY, limit=1, tick=0,
                    fetch=pages.__getitem__, commune_resolver=admin)
                updated = after["festivals"][0]
                self.assertTrue(updated["showOnMap"])
                self.assertEqual(updated["geoPrecision"], "commune")
                self.assertIsNone(updated["venue"])
                self.assertEqual(updated["city"], "Douai")
                self.assertEqual(updated["startDate"], row["startDate"])
                self.assertTrue(_verified_official_update_delta(row, updated))
                rejected, _ = apply_independently_verified_updates(
                    before, before, DAY, limit=1, tick=0,
                    fetch=pages.__getitem__,
                    commune_resolver=lambda city, dept: dict(admin(city, dept), codeInsee="75056"))
                self.assertFalse(rejected["festivals"][0]["showOnMap"])


class SplitWarmupDatesTests(unittest.TestCase):
    SITE = "https://www.fictionmetalfest.fr/"
    INFO = SITE + "infos-pratiques/"
    PARENT = {"name": "Fiction Metal Fest"}
    SENTENCE = (
        "La prochaine édition de Fiction Metal Fest aura lieu du "
        "29 au 31 juillet 2027 sur le site, avec une soirée warm-up "
        "le jeudi 29 juillet et deux jours de festival vendredi 30 "
        "et samedi 31 juillet !")

    def proof(self, sentence):
        from grossesondes_existing_official_updates import explicitly_split_warmup_dates
        return explicitly_split_warmup_dates(
            "<main>" + sentence + "</main>", self.PARENT, 2027)

    def test_explicit_main_dates_do_not_include_warmup(self):
        from datetime import date
        self.assertEqual(self.proof("<p>" + self.SENTENCE + "</p>"),
                         ((date(2027, 7, 30), date(2027, 7, 31)),
                          (date(2027, 7, 29), date(2027, 7, 31))))

    def test_no_guessing_from_wrong_weekdays_years_or_unrelated_events(self):
        for sentence in (
            self.SENTENCE.replace("jeudi 29", "mercredi 29"),
            self.SENTENCE.replace("2027", "2026"),
            self.SENTENCE.replace("samedi 31", "samedi 30"),
            self.SENTENCE.replace("deux jours de festival", "deux jours de camping"),
            self.SENTENCE.replace("Fiction Metal Fest aura lieu",
                                  "Fiction Metal Fest présente Other Fest qui aura lieu"),
            self.SENTENCE.replace("29 juillet et", "29 juin et"),
            self.SENTENCE.replace("avec une soirée warm-up", "avec une soirée"),
        ):
            with self.subTest(sentence=sentence):
                self.assertIsNone(self.proof("<p>" + sentence + "</p>"))

    def test_hidden_and_contradictory_named_announcements_are_not_proof(self):
        self.assertIsNone(self.proof("<p hidden>" + self.SENTENCE + "</p>"))
        self.assertIsNone(self.proof("<p>" + self.SENTENCE + "</p>"
                                    "<p>Fiction Metal Fest aura lieu du "
                                    "12 au 13 août 2027.</p>"))
        self.assertIsNone(self.proof("<p>" + self.SENTENCE + "</p>"
                                    "<p>Fiction Metal Fest 2027 est annulé.</p>"))

    def test_practical_page_with_refund_calendar_and_old_footer(self):
        # Reproduce the structure of the real organizer's practical page,
        # without making this festival/domain a special production case.
        from datetime import date
        sentence = self.SENTENCE.replace(
            "La prochaine édition de Fiction",
            "La 14ème édition de Fiction").replace(
            "warm-up", "warm up").replace("deux jours", "2 jours")
        html = ("<footer>Copyright 2024 Fiction Metal Fest</footer>"
                "<h1>Infos pratiques</h1><p>" + sentence + "</p>"
                "<h3>Billetterie</h3><p>En cas d’annulation, "
                "consulter les conditions de remboursement.</p>"
                "<h3>Cashless</h3><p>Remboursement du 1er au 31 août 2027.</p>")
        self.assertEqual(self.proof(html),
                         ((date(2027, 7, 30), date(2027, 7, 31)),
                          (date(2027, 7, 29), date(2027, 7, 31))))

    def test_conflicting_first_party_page_or_jsonld_blocks_date_update(self):
        row = festival("fiction-metal-fest-2027", self.SITE,
                       dates=(None, None))
        row.update(name="Fiction Metal Fest 2027", status="Dates à venir")
        before = doc(row)
        other = self.SITE + "programmation/"
        home = ("<main><h1>Fiction Metal Fest</h1>"
                '<a href="/infos-pratiques/">Infos pratiques</a>'
                '<a href="/programmation/">Programmation</a></main>')
        info = "<main><p>" + self.SENTENCE + "</p></main>"
        conflict = ("<main><h1>Fiction Metal Fest 2027</h1>"
                    "<p>Fiction Metal Fest 2027 : 12 au 13 août 2027.</p></main>")
        structured = ('<script type="application/ld+json">'
                      '{"@context":"https://schema.org","@type":"MusicEvent",'
                      '"name":"Fiction Metal Fest 2027",'
                      '"startDate":"2027-08-12","endDate":"2027-08-13"}'
                      '</script>')
        for pages in (
            {self.SITE: home, self.INFO: info, other: conflict},
            {self.SITE: home, self.INFO: info + structured,
             other: "<h1>Programmation</h1>"},
        ):
            with self.subTest(pages=list(pages)):
                after, report = apply_independently_verified_updates(
                    before, before, DAY, limit=1, tick=0,
                    fetch=lambda u: pages[u], commune_resolver=lambda *_: None)
                self.assertEqual(after, before)
                self.assertEqual(report["accepted"], [])

    def test_dated_split_recheck_cleans_only_stale_date_note(self):
        row = festival("fiction-metal-fest-2027", self.SITE,
                       dates=("2027-07-30", "2027-07-31"))
        row.update(name="Fiction Metal Fest 2027", status="Annoncé",
                   notes="Retour de l'édition future confirmé ; dates exactes, artistes, "
                         "lieu futur et coordonnées non établis. "
                         "Ne pas déduire les informations de l'édition précédente.")
        before = doc(row)
        home = ("<main><h1>Fiction Metal Fest</h1>"
                '<a href="/infos-pratiques/">Infos pratiques</a></main>')
        info = ("<main><p>" + self.SENTENCE +
                "</p><p>En cas d'annulation, voir les conditions.</p></main>")
        pages = {self.SITE: home, self.INFO: info}
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch=lambda u: pages[u], commune_resolver=lambda *_: None)
        updated = after["festivals"][0]
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertNotIn("dates exactes", updated["notes"])
        self.assertIn("Artistes, lieu futur et coordonnées non établis.", updated["notes"])
        self.assertIn("Ne pas déduire les informations", updated["notes"])
        self.assertEqual(updated["startDate"], row["startDate"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        # The same stale note must not be rewritten from a mismatching proof.
        pages[self.INFO] = info.replace("2027", "2026")
        rejected, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch=lambda u: pages[u], commune_resolver=lambda *_: None)
        self.assertEqual(rejected, before)
        self.assertEqual(report["accepted"], [])

    def test_signed_split_edition_notes_reconcile_artists_commune_and_warmup(self):
        row = festival("fiction-metal-fest-2027", self.SITE,
                       dates=("2027-07-30", "2027-07-31"), lineup=["Iron Sound"])
        row.update(name="Fiction Metal Fest 2027", status="Annoncé", days="2",
                   dateRangeIsContinuous=True,
                   verificationStatus="Dates confirmées sur le site officiel",
                   city="Douai", geoCity="Douai", venue=None,
                   lat=50.37, lon=3.08, showOnMap=True, geoPrecision="commune",
                   geoVerification={"proofMode": "current-edition-commune-direct-official.v1",
                                    "officialSite": self.SITE,
                                    "markerMeaning": "centre_indicatif_de_commune"},
                   notes="Retour de l'édition future explicitement annoncé sur le site officiel; "
                         "Artistes, lieu futur et coordonnées non établis. "
                         "Ne pas déduire les informations de l'édition précédente.")
        before = doc(row)
        home = ("<main><h1>Fiction Metal Fest</h1>"
                '<a href="/infos-pratiques/">Infos pratiques</a></main>')
        info = "<main><p>" + self.SENTENCE + "</p></main>"
        pages = {self.SITE: home, self.INFO: info}
        def run(signed):
            return apply_independently_verified_updates(
                signed, signed, DAY, limit=1, tick=0,
                fetch=pages.__getitem__, commune_resolver=lambda *_: None)
        after, report = run(before)
        updated = after["festivals"][0]
        self.assertIn("artistes annoncés", updated["notes"])
        self.assertIn("lieu précis et coordonnées exactes à confirmer", updated["notes"])
        self.assertIn("Warm-up distinct le 29/07/2027", updated["notes"])
        self.assertEqual(updated["lineup"], row["lineup"])
        self.assertEqual((updated["startDate"], updated["endDate"]),
                         (row["startDate"], row["endDate"]))
        self.assertIsNone(updated["venue"])
        self.assertIn(self.INFO, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        forged = dict(updated, notes=updated["notes"].replace("29/07/2027", "28/07/2027"))
        self.assertFalse(_verified_official_update_delta(row, forged))
        forged = dict(updated, notes=updated["notes"].replace(
            "lieu précis et coordonnées exactes à confirmer", "lieu exact confirmé"))
        self.assertFalse(_verified_official_update_delta(row, forged))
        stable, _ = run(after)
        self.assertEqual(stable, after)
        for invalid in (
            info.replace("2027", "2026"),
            info.replace("jeudi 29", "mercredi 29"),
            info.replace("<p>", "<p hidden>"),
        ):
            pages[self.INFO] = invalid
            unchanged, report = run(before)
            self.assertEqual(unchanged, before)
            self.assertEqual(report["accepted"], [])

    def test_split_note_requires_signed_roster_and_commune(self):
        from grossesondes_existing_official_updates import reconciled_split_edition_notes
        row = festival("fiction-metal-fest-2027", self.SITE,
                       dates=("2027-07-30", "2027-07-31"))
        row.update(name="Fiction Metal Fest 2027", status="Annoncé", days="2",
                   dateRangeIsContinuous=True,
                   verificationStatus="Dates confirmées sur le site officiel",
                   notes="Retour de l'édition future explicitement annoncé sur le site officiel; "
                         "Artistes, lieu futur et coordonnées non établis. "
                         "Ne pas déduire les informations de l'édition précédente.")
        self.assertEqual(reconciled_split_edition_notes(row), row["notes"])
        self.assertEqual(reconciled_split_edition_notes(dict(
            row, lineup=["Iron Sound"], bands=1)), row["notes"])

    def test_publisher_stages_only_dates_and_retains_signed_delta_guard(self):
        # Synthetic organizer HTML using the real-world structure: a separate
        # practical-information page explicitly distinguishes the two passes.
        # Generic cancellation terms in ticket/refund conditions are not a
        # cancellation of the named festival.
        row = festival("fiction-metal-fest-2027", self.SITE,
                       dates=(None, None))
        row.update(name="Fiction Metal Fest 2027", status="Dates à venir")
        home = ("<main><h1>Fiction Metal Fest</h1>"
                '<a href="/infos-pratiques/">Infos pratiques</a></main>')
        info = ("<main><h1>Infos pratiques</h1><p>" + self.SENTENCE +
                "</p><p>En cas d'annulation, voir les conditions.</p></main>")
        before = doc(row)
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch=lambda u: {self.SITE: home, self.INFO: info}[u],
            commune_resolver=lambda *_: None)
        updated = after["festivals"][0]
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertEqual((updated["startDate"], updated["endDate"]),
                         ("2027-07-30", "2027-07-31"))
        self.assertEqual(updated["days"], "2")
        self.assertEqual(updated["lineup"], row["lineup"])
        self.assertEqual(updated["price"], row["price"])
        self.assertIn(self.INFO, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertTrue(any(p["explicit_warmup_split_validator"]
                            for p in report["official_edition_diagnostics"][0]
                            ["undated_page_proof"]))


class ExistingOfficialFestivalTests(unittest.TestCase):
    def test_billetweb_calendar_city_is_independent_review_only(self):
        from ticket_provider_probe import billetweb_calendar_city_review
        site = "https://festival-exemple.fr/"
        url = "https://www.billetweb.fr/festival-exemple-2027-8"
        row = festival("festival-exemple-2027", site,
                       dates=("2027-08-13", "2027-08-15"))
        row["name"] = "Festival Exemple 2027"
        title = "Festival Exemple 2027 #8"
        date_text = "Fri Aug 13, 2027 at 12:00 PM to Sun Aug 15, 2027 at 11:00 PM"
        date_block = ('<div class="event_start_time"><span class="text">'
                      + date_text + '</span></div>')
        city_block = '<div class="location_summary">Douai, France</div>'
        calendar = (
            '<var class="atc_event">'
            '<var class="atc_title">' + title + '</var>'
            '<var class="atc_date_start">2027-08-13 12:00:00</var>'
            '<var class="atc_date_end">2027-08-15 23:00:00</var>'
            '<var class="atc_timezone">Europe/Paris</var>'
            '<var class="atc_location">Douai, France</var>'
            '<var class="atc_organizer">Association Exemple</var></var>')
        header = ('<div id="event_title_container"><div class="event_name">'
                  + title + '</div>' + date_block + city_block + '</div>')
        detail = ('<div id="page_block_datetime">' + date_block
                  + calendar + city_block + '</div>')
        organizer = ('<div id="page_block_organizer">'
                     '<div class="organizer_address">75000 Paris, France</div>'
                     '<div class="organizer_link_container"><a href="'
                     + site + '"></a></div></div>')
        html = header + detail + organizer
        proof = billetweb_calendar_city_review(html, row, url)
        self.assertEqual(proof, {"city": "Douai", "publication_authorized": False,
                                 "proof_mode": "billetweb_calendar_visible_city_review.v1"})
        for bad in (
                html.replace("2027-08-15 23:00:00", "2027-08-16 23:00:00"),
                html.replace(date_text, "Fri Aug 13, 2027 at 12:00 PM", 1),
                html.replace("Douai, France", "Paris, France", 1),
                html.replace('class="atc_location"', 'class="other"'),
                html.replace('class="atc_timezone">Europe/Paris',
                             'class="atc_timezone">UTC'),
                html.replace(title, "Festival Exemple 2027 #9"),
                html.replace(site, "https://other.example/"),
                html.replace('class="organizer_link_container"',
                             'class="organizer_link_container" hidden'),
                html.replace('id="event_title_container"',
                             'id="event_title_container" style="display:none"'),
                html.replace("Association Exemple", "Association Exemple annulé"),
                html.replace(city_block, "", 1),
                html.replace(calendar, calendar + calendar),
                html + header,
                html.replace('class="atc_title"', 'class="atc_title" hidden'),
                html.replace('class="atc_location"', 'class="atc_location" class="atc_location"'),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(billetweb_calendar_city_review(bad, row, url))
        self.assertIsNone(billetweb_calendar_city_review(
            html, dict(row, city="Paris"), url))
        self.assertIsNone(billetweb_calendar_city_review(
            html, row, url.replace("billetweb.fr", "example.org")))
        self.assertIsNone(billetweb_calendar_city_review(
            html, row, url + "?token=private"))

        # Full review lane: raw and independently rendered signed home must
        # corroborate exactly one edition URL. Even a proven city stays private.
        from grossesondes_existing_official_updates import rendered_ticket_calendar_review
        button = ('<button role="link" type="button" onclick="'
                  "x5engine.utils.location('" + url + "');"
                  '">RESERVER</button>')
        raw = '<main><div hidden>' + button + '</div></main>'
        # Reproduce the actual isolated DOM calendar banner observed in production:
        # the word-only fold previously turned it into an apparent single day.
        banner = ('<div><span>13</span><span> - </span><span>14</span>'
                  '<span> - </span><span>15</span><span> | AOUT | </span>'
                  '<span>2027</span></div>')
        rendered = '<main>' + banner + button + '</main>'
        calls = []
        def read(target):
            calls.append(target)
            self.assertEqual(target, url)
            return html
        diagnostic = {}
        rendered_ticket_calendar_review(
            raw, rendered, row, DAY, fetch=read, diagnostic=diagnostic)
        self.assertEqual(calls, [url])
        self.assertEqual(diagnostic["outcome"], "EXACT_CALENDAR_CITY_REVIEW")
        self.assertFalse(diagnostic["publication_authorized"])
        self.assertNotIn(url, str(diagnostic))
        self.assertNotIn("Douai", str(diagnostic))
        for bad_raw, bad_rendered in (
                ("<main></main>", rendered),
                (raw, raw),
                (raw, rendered.replace("-2027-8", "-2027-9")),
                (raw + raw.replace("-2027-8", "-2027-9"), rendered),
                (raw.replace("-2027-8", "-2026-8"),
                 rendered.replace("-2027-8", "-2026-8")),
                (raw.replace("billetweb.fr", "example.org"),
                 rendered.replace("billetweb.fr", "example.org")),
        ):
            calls.clear()
            diagnostic = {}
            rendered_ticket_calendar_review(
                bad_raw, bad_rendered, row, DAY, fetch=read, diagnostic=diagnostic)
            self.assertEqual(calls, [])
            self.assertFalse(diagnostic["publication_authorized"])
        from dns_pinned_https import OfficialHTTPStatusError
        def refused(target):
            calls.append(target)
            raise OfficialHTTPStatusError(403)
        calls.clear()
        diagnostic = {}
        rendered_ticket_calendar_review(raw, rendered, row, DAY,
                                        fetch=refused, diagnostic=diagnostic)
        self.assertEqual(calls, [url])
        self.assertEqual(diagnostic["http_status"], 403)

        before = doc(row)
        calls.clear()
        def fetch(target):
            calls.append(target)
            return {site: raw, url: html}[target]
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0, fetch=fetch,
            browser_fetch=lambda _: rendered, browser_sites={site},
            commune_resolver=lambda *_: self.fail("Review cannot resolve GPS"),
            calendar_commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        self.assertEqual(calls.count(url), 1)
        self.assertEqual(report["ticket_location_checks"], 1)
        self.assertNotIn(url, str(report))
        self.assertEqual(report["official_edition_diagnostics"][0]
                         ["ticket_location_diagnostic"]["rendered_calendar_review"]
                         ["outcome"], "EXACT_CALENDAR_CITY_REVIEW")

        # A separate, strict administrative resolver authorizes only an
        # indicative current commune, not the organizer's postal address.
        from official_admin_communes import search_url, verified_unique_current_commune
        from grossesondes_cloud_sync import _verified_official_update_delta
        admin_calls = []
        def admin(city, department):
            admin_calls.append((city, department))
            return verified_unique_current_commune(city, department, lambda _: {
                "type": "FeatureCollection", "features": [{
                    "type": "Feature", "properties": {"nom": "Douai",
                        "code": "59178", "codeDepartement": "59",
                        "departement": {"code": "59", "nom": "Nord"}},
                    "geometry": {"type": "Point", "coordinates": [3.08, 50.37]}}]})
        calls.clear()
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0, fetch=fetch,
            browser_fetch=lambda _: rendered, browser_sites={site},
            commune_resolver=lambda *_: self.fail("Legacy GPS resolver forbidden"),
            calendar_commune_resolver=admin)
        updated = after["festivals"][0]
        self.assertEqual(admin_calls, [("Douai", None)])
        self.assertEqual(calls.count(url), 1)
        self.assertEqual(updated["city"], "Douai")
        self.assertEqual(updated["geoInsee"], "59178")
        self.assertEqual(updated["geoPrecision"], "commune")
        self.assertTrue(updated["showOnMap"])
        self.assertEqual(updated["geoVerification"]["proofMode"],
                         "current-edition-commune-billetweb-calendar.v1")
        self.assertEqual(updated["geoVerification"]["ticketSource"], url)
        self.assertNotIn("ticketPostalCode", updated["geoVerification"])
        self.assertEqual(updated.get("venue"), row.get("venue"))
        self.assertEqual(updated["startDate"], row["startDate"])
        self.assertEqual(updated["endDate"], row["endDate"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        for field, value in (
                ("ticketSource", url.replace("-2027", "-2026")),
                ("ticketSource", url.replace("billetweb.fr", "example.org")),
                ("ticketPostalCode", "75000"),
                ("historicalInsee", "59178"),
                ("verifiedAt", "2028-01-01")):
            bad = deepcopy(updated)
            bad["geoVerification"][field] = value
            self.assertFalse(_verified_official_update_delta(row, bad))
        for field, value in (
                ("geoSource", search_url("Paris")),
                ("geoInsee", "2A004"),
                ("venue", "Adresse inventée"),
                ("startDate", "2027-08-14")):
            bad = deepcopy(updated)
            bad[field] = value
            self.assertFalse(_verified_official_update_delta(row, bad))
        self.assertFalse(_verified_official_update_delta(
            dict(row, department="75"), dict(updated, department="75")))
        # No administrative call after failed vendor or conflicting DOM.
        for invalid in (rendered.replace("-2027-8", "-2027-9"),
                        rendered.replace("<span>13</span>", "<span>12</span>")
                                .replace("<span>14</span>", "<span>13</span>")
                                .replace("<span>15</span>", "<span>14</span>"),
                        rendered + '<p>Festival Exemple 2027 : du 20 au 22 août 2027</p>',
                        rendered + '<p>Festival Exemple 2027 est annulé.</p>'):
            admin_calls.clear()
            unchanged, _ = apply_independently_verified_updates(
                before, before, DAY, limit=1, tick=0, fetch=fetch,
                browser_fetch=lambda _: invalid, browser_sites={site},
                commune_resolver=lambda *_: None, calendar_commune_resolver=admin)
            self.assertEqual(unchanged, before)
            self.assertEqual(admin_calls, [])

    def test_signed_archive_commune_metadata_only_preserves_verification_date(self):
        from official_admin_communes import search_url
        from grossesondes_existing_official_updates import reconciled_archive_commune_metadata
        from grossesondes_cloud_sync import _verified_official_update_delta
        site = "https://festival-exemple.fr/"
        row = festival("festival-exemple-2027", site)
        row.update(name="Festival Exemple 2027", city="Douai", geoCity="Douai",
                   geoPrecision="commune", geoInsee="59178", geoSource=search_url("Douai"),
                   lat=50.37, lon=3.08, showOnMap=True, venue=None,
                   status="Annoncé",
                   sourceConfidence="Site officiel (HTML visible vérifié indépendamment)",
                   notes="Édition annoncée sur une page du site officiel ; dates visibles revérifiées. Lieu, séances, tarifs et coordonnées à confirmer.",
                   verificationStatus="Édition vérifiée sur le site officiel de l'archive ; lieu et coordonnées 2027 non confirmés",
                   geoVerification={"proofMode": "current-edition-commune-direct-official.v1",
                                    "firstObserved": "2026-11-18", "verifiedAt": "2026-11-18",
                                    "officialSite": site, "markerMeaning": "centre_indicatif_de_commune"})
        metadata = reconciled_archive_commune_metadata(row)
        self.assertIsNotNone(metadata)
        new = dict(row, **metadata)
        self.assertTrue(_verified_official_update_delta(row, new))
        self.assertIsNone(reconciled_archive_commune_metadata(new))
        before = doc(row)
        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch=lambda _: "<main><p>Accueil officiel</p></main>",
            commune_resolver=lambda *_: self.fail("No new location lookup"))
        self.assertEqual(after["festivals"][0], new)
        self.assertEqual(report["accepted_changes"][0]["fields"], ["notes", "verificationStatus"])
        self.assertEqual(new["lastVerified"], row["lastVerified"])
        self.assertEqual(new["auditSources"], row["auditSources"])
        for field, value in (("notes", "Texte libre"), ("lat", None),
                             ("geoSource", search_url("Paris")),
                             ("geoPrecision", "lieu"), ("venue", "Salle"),
                             ("geoCity", "Autre commune"), ("cancelled", True),
                             ("status", "Reporté"), ("startDate", "2028-07-23")):
            invalid = dict(row, **{field: value})
            self.assertIsNone(reconciled_archive_commune_metadata(invalid))
        for field, value in (("lat", 42.0), ("lastVerified", DAY),
                             ("auditSources", [site, site + "infos"]),
                             ("verificationStatus", "Lieu confirmé")):
            self.assertFalse(_verified_official_update_delta(row, dict(new, **{field: value})))
        invalid = deepcopy(row)
        invalid["geoVerification"]["historicalInsee"] = "59178"
        self.assertIsNone(reconciled_archive_commune_metadata(invalid))

    def test_literal_reservation_button_is_review_only(self):
        from grossesondes_existing_official_updates import literal_reservation_button_leads
        target = "https://www.billetweb.fr/festival-exemple-2027-8"
        button = ('<button role="link" type="button" onclick="'
                  "x5engine.utils.location('" + target + "');"
                  '">RESERVER</button>')
        self.assertEqual(literal_reservation_button_leads(button), {target})
        self.assertEqual(literal_reservation_button_leads(button + button), {target})
        for altered in (
            button.replace("RESERVER", "Contact"),
            button.replace("RESERVER", '<span hidden>RESERVER</span>'),
            '<div hidden>' + button + '</div>',
            '<div style="display:none">' + button + '</div>',
            '<nav>' + button + '</nav>',
            '<form>' + button + '</form>',
            '<script>' + button + '</script>',
            button.replace('type="button"', 'type="submit"'),
            button.replace('role="link"', 'role="link" role="link"'),
            button.replace('type="button"', 'type="button" disabled'),
            button.replace('type="button"', 'type="button" onmouseover="evil()"'),
            button.replace(");", "); evil();"),
            button.replace("'" + target + "'", "destination"),
            button.replace(target, target + "?token=private"),
            button.replace(target, target + "#fragment"),
            button.replace("www.billetweb.fr", "www.billetweb.fr.example.org"),
            button.replace("https://", "http://"),
            button.replace("https://", "https://user@"),
            button.replace("/festival-exemple", "/../festival-exemple"),
        ):
            with self.subTest(altered=altered):
                self.assertEqual(literal_reservation_button_leads(altered), set())

        row = festival("festival-exemple", "https://festival-exemple.fr/",
                       dates=("2027-08-13", "2027-08-15"))
        row["name"] = "Festival Exemple 2027"
        site = row["officialSite"]
        ticket_page = site + "billetterie.html"
        root = ('<main><h1>Festival Exemple 2027</h1>'
                '<p>Du 13 au 15 août 2027</p>'
                '<a href="/billetterie.html">Billetterie</a></main>')
        before = doc(row)
        requested = []

        def fetch(url):
            requested.append(url)
            return {site: root, ticket_page:
                    '<main><h1>Festival Exemple 2027 #8</h1>' + button + '</main>'}[url]

        after, report = apply_independently_verified_updates(
            before, before, DAY, limit=1, tick=0,
            fetch=fetch, commune_resolver=lambda *_: None)
        self.assertEqual(after, before)
        self.assertIn(ticket_page, requested)
        self.assertNotIn(target, requested)
        diagnostic = report["official_edition_diagnostics"][0]
        self.assertEqual(diagnostic["literal_reservation_button_targets_review_only"], 1)
        self.assertNotIn(target, str(report))
        page_diagnostics = diagnostic["literal_reservation_button_page_diagnostics"]
        self.assertEqual([x["accepted_targets"] for x in page_diagnostics], [0, 1])
        self.assertEqual(page_diagnostics[1]["literal_actions"], 1)
        self.assertEqual(page_diagnostics[1]["outcome"], "TARGETS_FOUND")

        for source, counter in (
                ('<div hidden>' + button + '</div>', "rejected_context"),
                (button.replace('type="button"', 'type="submit"'), "rejected_attributes"),
                (button.replace(target, target + "?token=private"), "rejected_target"),
                (button.replace("RESERVER", "Contact"), "rejected_label")):
            details = {}
            self.assertEqual(literal_reservation_button_leads(source, diagnostic=details), set())
            self.assertEqual(details[counter], 1)
            self.assertNotIn(target, str(details))
        details = {}
        self.assertEqual(literal_reservation_button_leads("x" * 650001, diagnostic=details), set())
        self.assertEqual(details["outcome"], "HTML_SIZE_LIMIT")
        self.assertEqual(details["html_bytes"], 650001)


    def test_current_official_poster_discovery_is_review_only(self):
        from grossesondes_existing_official_updates import current_official_poster_candidates
        site = "https://festival-exemple.fr/"
        row = festival("festival-123", site)
        row["name"] = "Festival 123 2027"
        html = ('<main><img src="/images/123-2027.jpg">'
                '<img src="/images/123-2026.jpg">'
                '<img src="/images/123-2026-2027.jpg">'
                '<img src="https://external.example/123-2027.jpg">'
                '<img hidden src="/images/affiche-2027.png">'
                '<div hidden><img src="/images/poster-2027.jpg"></div>'
                '<img src="/images/other-2027.png">'
                '<img src="/images/123-2027.svg">'
                '<img src="/images/123-2027.jpg?x=1">'
                '<footer><img src="/images/123-2027-footer.jpg"></footer></main>')
        self.assertEqual(current_official_poster_candidates(html, site, row),
                         [site + "images/123-2027.jpg"])
        self.assertEqual(row["lineup"], [])
        self.assertIsNone(row["lat"])

    def test_poster_hero_and_lazy_images_but_not_logo_or_hidden_navigation(self):
        from grossesondes_existing_official_updates import current_official_poster_candidates
        site = "https://festival-exemple.fr/"
        row = festival("festival-123", site)
        row["name"] = "Festival 123 2027"
        html = ('<header><img src="/logo-123-2027.jpg">'
                '<img src="/placeholder.png" data-src="/images/123-2027.jpg">'
                '<nav><img src="/poster-2027.jpg"></nav></header>'
                '<main><img data-original="/affiche-2027.png">'
                '<img hidden data-src="/hidden-123-2027.jpg">'
                '<img data-lazy-src="https://outside.example/123-2027.jpg"></main>')
        self.assertEqual(current_official_poster_candidates(html, site, row),
                         [site + "affiche-2027.png", site + "images/123-2027.jpg"])

    def test_poster_neutral_filename_can_use_own_editorial_metadata(self):
        from grossesondes_existing_official_updates import current_official_poster_candidates
        site = "https://festival-exemple.fr/"
        row = festival("festival-123", site)
        row["name"] = "Festival 123 2027"
        html = ('<main><img src="/a.jpg" alt="Affiche 2027">'
                '<img src="/b.png" title="Affiche Festival 123">'
                '<img src="/c.jpg" alt="Affiche 2026">'
                '<img src="/2026.jpg" alt="Affiche 2027">'
                '<img src="/d.jpg" alt="Logo Festival 123">'
                '<img src="/e.jpg" alt="Affiche">'
                '<img hidden src="/f.jpg" alt="Affiche 2027"></main>')
        self.assertEqual(current_official_poster_candidates(html, site, row),
                         [site + "a.jpg", site + "b.png"])

    def test_multivenue_homonym_uses_only_current_named_venue_address(self):
        from grossesondes_openagenda_linked_edition import PROFESSIONAL_PUBLIC_CONFIDENCE
        from grossesondes_existing_official_updates import multivenue_department_from_access
        site = "https://salle-exemple.fr/festival/"
        access = "https://salle-exemple.fr/infos-pratiques/"
        row = festival("festival-exemple-2027", site, dates=("2027-02-06","2027-02-07"))
        row.update(name="Festival Exemple : Une célébration 2027",
                   source=site, sourceConfidence=PROFESSIONAL_PUBLIC_CONFIDENCE,
                   city=None, department=None, venue=None)
        event = ("<nav><a href='/infos-pratiques/'>Infos pratiques</a></nav>"
                 "<main><h1>Festival Exemple : Une célébration</h1>"
                 "<p>Les 6 et 7 février 2027, le Festival Exemple investit 4 salles "
                 "de la ville de Colonne pour un festival post-punk. "
                 "Les artistes sont répartis entre les scènes de Salle des Rives, "
                 "du Bal du Port et du Théâtre.</p></main>")
        info = ("<main><h1>Infos pratiques</h1><h2>Salle des Rives</h2>"
                "<p>21 rue des Arts<br>39000 COLONNE</p></main>")
        self.assertEqual(multivenue_department_from_access(event, row, "Colonne",
            lambda _: info), ("39", access))
        for spelling in ("6 &amp; 7", "6, 7", "6-7"):
            self.assertEqual(multivenue_department_from_access(
                event.replace("6 et 7", spelling), row, "Colonne",
                lambda _: info), ("39", access), spelling)
        self.assertIsNone(multivenue_department_from_access(
            event.replace("6 et 7", "6 &amp; 8"), row, "Colonne",
            lambda _: info))

        for bad in (info.replace("Salle des Rives", "Bureau administratif"),
                    info.replace("COLONNE", "Autreville"),
                    info.replace("39000", "20000"),
                    info.replace("<p>21", "<p hidden>21"),
                    info.replace("<main>", "<footer>").replace("</main>", "</footer>")):
            self.assertIsNone(multivenue_department_from_access(event, row, "Colonne",
                lambda _: bad), bad)
        self.assertIsNone(multivenue_department_from_access(
            event.replace("Salle des Rives", "Autre salle"), row, "Colonne", lambda _: info))
        self.assertIsNone(multivenue_department_from_access(event,
            dict(row, sourceConfidence="unknown"), "Colonne", lambda _: info))
        calls = []
        def resolve(city, department):
            calls.append((city, department))
            if department is None:
                return None
            from official_admin_communes import search_url
            return {"city": "Colonne", "codeInsee": "39160", "lat": 47.1, "lon": 5.6,
                    "geoSource": search_url("Colonne")}
        original = doc(row)
        out, report = apply_independently_verified_updates(original, original, DAY,
            fetch={site: event, access: info}.__getitem__, limit=1, tick=0,
            commune_resolver=resolve)
        self.assertEqual(calls, [("Colonne", None), ("Colonne", "39")])
        updated = out["festivals"][0]
        self.assertTrue(updated["showOnMap"])
        self.assertIsNone(updated["venue"])
        self.assertIn(access, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_multivenue_named_contact_on_signed_event_page(self):
        from grossesondes_openagenda_linked_edition import PROFESSIONAL_PUBLIC_CONFIDENCE
        from grossesondes_existing_official_updates import multivenue_department_from_access
        site = "https://salle-exemple.fr/festival/"
        row = festival("festival-exemple-2027", site, dates=("2027-02-06","2027-02-07"))
        row.update(name="Festival Exemple : Une célébration 2027",
                   source=site, sourceConfidence=PROFESSIONAL_PUBLIC_CONFIDENCE,
                   city=None, department=None, venue=None)
        event = ("<main><h1>Festival Exemple : Une célébration</h1>"
                 "<p>Les 6 et 7 février 2027, le Festival Exemple investit 4 salles "
                 "de la ville de Colonne pour un festival post-punk. "
                 "Les artistes sont répartis entre les scènes de Salle des Rives, "
                 "du Bal du Port et du Théâtre.</p></main>")
        contact = ("<footer><h4>SALLE DES RIVES</h4>"
                   "<p>21 RUE DES ARTS<br>39000 COLONNE</p>"
                   "<h4>Newsletter</h4></footer>")
        def no_fetch(_):
            self.fail("The signed event page is already available")
        diagnostic = {}
        self.assertEqual(multivenue_department_from_access(
            event + contact, row, "Colonne", no_fetch,
            diagnostic=diagnostic), ("39", site))
        self.assertEqual(diagnostic["multivenue_postcode"],
                         "unique_named_venue_department")
        wrapped_event = event.replace("scènes de Salle des Rives",
                                      "scènes de\n <strong>Salle des Rives</strong>")
        wrapped_contact = contact.replace("SALLE DES RIVES",
                                          "\n SALLE <span>DES RIVES</span> \n")
        self.assertEqual(multivenue_department_from_access(
            wrapped_event + wrapped_contact, row, "Colonne", no_fetch,
            diagnostic=diagnostic), ("39", site))
        self.assertIsNone(multivenue_department_from_access(
            event + contact.replace("39000", "code inconnu"),
            row, "Colonne", no_fetch, diagnostic=diagnostic))
        self.assertEqual(diagnostic["multivenue_postcode"],
                         "named_venue_postcode_absent")
        for bad in (contact.replace("SALLE DES RIVES", "BUREAU ADMINISTRATIF"),
                    contact.replace("<p>21", "<p hidden>21"),
                    contact.replace("COLONNE", "AUTREVILLE"),
                    contact.replace("39000", "20000"),
                    contact.replace("<h4>SALLE DES RIVES</h4>",
                                    "<h4>SALLE DES RIVES</h4><h4>Autre lieu</h4>")):
            self.assertIsNone(multivenue_department_from_access(
                event + bad, row, "Colonne", no_fetch))
        conflict = ('<main><h2>Salle des Rives</h2>'
                    '<p>21 rue des Arts<br>93000 Colonne</p></main>')
        linked = event + "<a href='/infos-pratiques/'>Infos pratiques</a>" + contact
        self.assertIsNone(multivenue_department_from_access(
            linked, row, "Colonne", lambda _: conflict))

    def test_counted_inline_roster_and_stale_municipal_note(self):
        from grossesondes_openagenda_linked_edition import MUNICIPAL_PUBLIC_CONFIDENCE
        site = "https://agenda.example.org/evenement/festival-brume/"
        row = festival("festival-brume-2027", site)
        row.update(name="Festival Brume 2027", city="Exemple",
                   sourceConfidence=MUNICIPAL_PUBLIC_CONFIDENCE,
                   venue="Salle des Arts", geoPrecision="commune",
                   showOnMap=True, lat=48.1, lon=2.1,
                   notes=("Dates et genre revérifiés sur une fiche municipale officielle ; "
                          "salle confirmée, artistes à confirmer ; "
                          "repère indicatif au centre de la commune."))
        html = ("<article><h1>Festival Brume 2027</h1>"
                "<p>23 au 25 juillet 2027</p>"
                "<p><strong>UNE PROGRAMMATION DE FEU</strong></p>"
                "<p>Vous découvrirez quatres nouveaux groupes : "
                "<strong>Brume Noire, Rivages, Echo et Fracture</strong>.</p>"
                "</article>")
        self.assertEqual(listed_artists(page(html).relevant()),
                         ["Brume Noire", "Rivages", "Echo", "Fracture"])
        signed = doc(row)
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda _: html, limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(updated["lineup"],
                         ["Brume Noire", "Rivages", "Echo", "Fracture"])
        self.assertEqual(updated["bands"], 4)
        self.assertIn("artistes annoncés sur la source officielle", updated["notes"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertEqual((updated["lat"], updated["lon"]), (48.1, 2.1))
        self.assertFalse(_verified_official_update_delta(
            row, dict(updated, notes="Information non prouvée")))
        for bad in (
                html.replace("quatres", "trois"),
                html.replace("Echo", "Rivages"),
                html.replace("Echo", "billetterie"),
                html.replace("Echo et Fracture", "Echo et Fracture ; ouverture des portes"),
                html.replace("<p>Vous", "<p hidden>Vous")):
            self.assertEqual(listed_artists(page(bad).relevant()), [])
        out, _ = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda _: html.replace("2027", "2028"),
            limit=1, tick=0)
        self.assertEqual(out["festivals"][0], row)

    def test_mozhell_official_news_updates_artists_and_price_without_secondary(self):
        row = festival("mozhell-open-air", MOZHELL)
        signed = doc(row)
        calls = []
        def fetch(url):
            calls.append(url)
            return {MOZHELL: HOME, ARTICLE: NEWS}[url]
        output, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=fetch, limit=1, tick=0)
        self.assertEqual(calls, [MOZHELL, ARTICLE])
        updated = output["festivals"][0]
        self.assertEqual(updated["lineup"], ["Ultra Vomit", "THE ARRS", "LocoMuerte"])
        self.assertEqual(updated["bands"], 3)
        self.assertIn("129,90 €", updated["price"])
        self.assertIn("billetterie officielle ouverte", updated["price"])
        self.assertEqual(updated["auditSources"], [MOZHELL, ARTICLE])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertFalse(report["private_proposal_is_authority"])
        self.assertEqual(updated["showOnMap"], False)
        self.assertIsNone(updated["lat"])

    def test_isolated_browser_recovers_http_403_then_rechecks_real_official_news(self):
        row = festival("mozhell-open-air", MOZHELL)
        signed = doc(row)
        visited = []
        def fetch(url):
            visited.append(url)
            if url == MOZHELL:
                raise OSError("HTTP 403 SECRET_TOKEN_MUST_NOT_LEAK")
            return {ARTICLE: NEWS}[url]
        browser_urls = []
        def browser_fetch(url):
            browser_urls.append(url)
            return HOME
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=fetch, browser_fetch=browser_fetch,
            limit=1, tick=0)
        self.assertEqual(browser_urls, [MOZHELL])
        self.assertEqual(visited, [MOZHELL, ARTICLE])
        self.assertEqual(report["browser_recoveries"], 1)
        self.assertEqual(report["unavailable"], 0)
        self.assertEqual(out["festivals"][0]["lineup"],
                         ["Ultra Vomit", "THE ARRS", "LocoMuerte"])
        self.assertNotIn("SECRET_TOKEN_MUST_NOT_LEAK", str(report))

    def test_official_summer_ticket_city_proves_current_edition_not_winter(self):
        site = "https://festivalgueulesdebois.com/"
        link = site + "billet/"
        row = festival("les-gueules-de-bois-2027", site,
                       dates=("2027-08-19", "2027-08-21"))
        row.update(name="Les Gueules de Bois 2027", department="39")
        winter = ('<main><h1>Winter 2027 - 13 février 2027 à Légna</h1>'
                  '<a href="/billet/">Billetterie officielle</a></main>')
        summer = ('<html><head><title>Billetterie – Festival Les Gueules '
                  'de Bois – Été 2027</title></head><body><main>'
                  '<h1>Ton billet pour l’été</h1>'
                  '<p>Été 2027 · 19–21 août à Légna (Jura)</p>'
                  '</main></body></html>')
        self.assertEqual(current_official_ticket_city(summer, row), "Légna")
        self.assertIsNone(current_official_ticket_city(
            summer.replace("19–21 août", "13 février"), row))
        self.assertIsNone(current_official_ticket_city(winter, row))
        pages = {site: winter, link: summer}
        calls = []
        def browser(url):
            calls.append(url)
            return pages[url]
        def admin(city, department):
            self.assertEqual((city, department), ("Légna", "39"))
            return {"city": "Légna", "lat": 46.47, "lon": 5.64,
                    "codeInsee": "39000", "geoSource": "https://geo.api.gouv.fr/"}
        original = doc(row)
        out, report = apply_independently_verified_updates(
            original, original, DAY,
            fetch=lambda _: (_ for _ in ()).throw(OSError("HTTP 403")),
            browser_fetch=browser, commune_resolver=admin, limit=1, tick=0)
        self.assertEqual(calls, [site, link])
        self.assertEqual(out["festivals"][0]["city"], "Légna")
        self.assertTrue(out["festivals"][0]["showOnMap"])
        self.assertIn("les-gueules-de-bois-2027", report["accepted"])

    def test_linked_ticket_location_is_independently_certified_commune_only(self):
        import json
        from official_admin_communes import search_url
        site = "https://festival-exemple.fr/"
        vendor = "https://my.weezevent.com/festival-exemple"
        row = festival("festival-exemple-2027", site)
        row.update(name="Festival Exemple 2027", city=None, department=None, venue=None)
        event = {"@type": "MusicEvent", "name": row["name"],
                 "startDate": row["startDate"], "endDate": row["endDate"]}
        def html(obj):
            return '<main><h1>Festival Exemple</h1></main><script type="application/ld+json">' + json.dumps(obj) + '</script>'
        root = html({**event, "offers": {"url": vendor}})
        detail = html({**event, "location": {"@type": "Place", "name": "Salle des Arts",
                       "address": {"@type": "PostalAddress", "addressCountry": "FR",
                                   "addressLocality": "Douai", "postalCode": "59500"}}})
        calls = []
        def fetch(url):
            calls.append(url)
            return root if url == site else detail
        def admin(city, department):
            self.assertEqual((city, department), ("Douai", "59"))
            return {"city": city, "lat": 50.37, "lon": 3.08,
                    "codeInsee": "59178", "geoSource": search_url(city)}
        original = doc(row)
        out, report = apply_independently_verified_updates(original, original, DAY,
            fetch=fetch, commune_resolver=admin, limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(calls, [site, vendor])
        self.assertEqual(report["ticket_location_checks"], 1)
        self.assertTrue(updated["showOnMap"])
        self.assertEqual(updated["geoPrecision"], "commune")
        self.assertIsNone(updated["venue"])
        self.assertEqual(updated["geoVerification"]["ticketSource"], vendor)
        self.assertEqual(updated["geoVerification"]["proofMode"],
                         "current-edition-commune-linked-ticket.v1")
        self.assertTrue(_verified_official_update_delta(row, updated))
        bad = deepcopy(updated)
        bad["geoVerification"]["ticketSource"] = "https://example.org/fake"
        self.assertFalse(_verified_official_update_delta(row, bad))
        bad = deepcopy(updated)
        bad["geoVerification"]["ticketPostalCode"] = "75001"
        self.assertFalse(_verified_official_update_delta(row, bad))
        for bad_root in ('<main><a href="' + vendor + '">Billetterie</a></main>',
                         html({**event, "offers": {"url": vendor},
                               "startDate": "2026-07-23"})):
            root = bad_root
            calls.clear()
            out, report = apply_independently_verified_updates(original, original, DAY,
                fetch=fetch, commune_resolver=lambda *_: self.fail("Unproved city"),
                limit=1, tick=0)
            self.assertFalse(out["festivals"][0]["showOnMap"])
            self.assertEqual(calls, [site])

    def test_direct_edition_daily_programme_can_gain_commune_marker(self):
        from grossesondes_first_party_direct_edition import PUBLISHED_CONFIDENCE
        site = "https://nocturnesauvage.fr/"
        ticket = site + "tickets/"
        row = festival("nocturne-sauvage-2026", site,
                       dates=("2026-12-01", "2026-12-06"))
        row.update(name="Nocturne Sauvage 2026", city="Toulouse",
                   department=None, sourceConfidence=PUBLISHED_CONFIDENCE)
        home = ("<h1>Festival Nocturne Sauvage</h1><p>Festival gothique</p>"
                "<a href='/tickets/'>Billetterie</a>"
                "<h2>mardi 1er décembre</h2><p>Expo le 1er décembre 2026</p>"
                "<h2>mercredi 2 décembre</h2><p>Concerts</p>"
                "<h2>jeudi 3 décembre</h2><p>Concerts</p>"
                "<h2>vendredi 4 décembre</h2><p>Concerts</p>"
                "<h2>samedi 5 décembre</h2><p>Concerts</p>"
                "<h2>dimanche 6 décembre</h2><p>Cinéma</p>")
        info = ("<h1>Billetteries – Tickets</h1>"
                "<p>Du 1er au 6 décembre 2026 - Toulouse</p>"
                "<footer>Nocturne Sauvage</footer>")
        admin_calls = []
        def admin(city, department):
            admin_calls.append((city, department))
            return {"city": city, "lat": 43.6, "lon": 1.44,
                    "codeInsee": "31555",
                    "geoSource": "https://geo.api.gouv.fr/communes?nom=Toulouse"}
        original = doc(row)
        out, report = apply_independently_verified_updates(
            original, original, "2026-11-26", limit=1, tick=0,
            fetch=lambda url: {site: home, ticket: info}[url],
            commune_resolver=admin)
        self.assertEqual(admin_calls, [("Toulouse", None)])
        self.assertTrue(out["festivals"][0]["showOnMap"])
        self.assertEqual(out["festivals"][0]["geoPrecision"], "commune")
        self.assertIn(row["slug"], report["accepted"])
        self.assertTrue(_verified_official_update_delta(row, out["festivals"][0]))
        for bad in (info.replace("1er au 6", "2 au 5"),
                    info.replace("Toulouse", "Bordeaux"),
                    info + "<p>Festival annulé</p>"):
            admin_calls.clear()
            out, _ = apply_independently_verified_updates(
                original, original, "2026-11-26", limit=1, tick=0,
                fetch=lambda url: {site: home, ticket: bad}[url],
                commune_resolver=admin)
            self.assertFalse(out["festivals"][0]["showOnMap"])
            self.assertEqual(admin_calls, [])

    def test_year_before_dates_title_and_visible_current_locality_map(self):
        from future_city_preflight import exact_edition_city
        site = "https://festival-exemple.fr/"
        row = festival("festival-foudre-libre-2027", site,
                       dates=("2027-08-19", "2027-08-21"))
        row.update(name="Festival Foudre Libre 2027", department=None)
        html = ('<html><head><title>Festival Foudre Libre – Été 2027 · '
                '19, 20 et 21 août à Légna (39)</title></head>'
                '<body><main><h2>Été 2027</h2>'
                '<p>19, 20 &amp; 21 AOÛT 2027</p><p>Légna (39) · Jura</p>'
                '<h2>Hiver 2027</h2><p>13 février à Autreville</p>'
                '</main><footer>Été 2027 · 19–21 août à Légna (Jura)</footer>'
                '</body></html>')
        self.assertEqual(exact_edition_city(html, row)["city"], "Légna")
        for bad in (
            html.replace("19, 20 et 21", "19 et 21"),
            html.replace("19, 20 et 21", "19, 20 et 22"),
            html.replace("Légna", "Autreville", 1),
            html.replace("2027", "2026"),
        ):
            self.assertIsNone(exact_edition_city(bad, row))
        original = doc(row)
        def admin(city, department):
            self.assertEqual((city, department), ("Légna", None))
            return {"city": city, "lat": 46.47, "lon": 5.64,
                    "codeInsee": "39000", "geoSource": "https://geo.api.gouv.fr/communes?nom=L%C3%A9gna"}
        out, report = apply_independently_verified_updates(
            original, original, DAY,
            fetch=lambda _: (_ for _ in ()).throw(OSError("HTTP 403")),
            browser_fetch=lambda _: html, commune_resolver=admin, limit=1, tick=0)
        self.assertEqual(out["festivals"][0]["city"], "Légna")
        self.assertTrue(out["festivals"][0]["showOnMap"])
        self.assertIn(row["slug"], report["accepted"])
        self.assertTrue(_verified_official_update_delta(row, out["festivals"][0]))
        invalid = deepcopy(out["festivals"][0])
        invalid["geoSource"] = "https://geo.api.gouv.fr/"
        self.assertFalse(_verified_official_update_delta(row, invalid))

    def test_first_names_section_bound_to_exact_season_and_dates(self):
        from grossesondes_existing_official_updates import season_scoped_first_names
        site = "https://festival-exemple.fr/"
        row = festival("festival-foudre-libre-2027", site,
                       dates=("2027-08-19", "2027-08-21"))
        row.update(name="Festival Foudre Libre 2027", department="39")
        # Adapted semantic structure of a real first-party homepage:
        # separate seasonal labels, figcaption roster, history and ticket list.
        html = (
            '<html><head><title>Festival Foudre Libre – Été 2027 · '
            '19, 20 et 21 août à Légna (39)</title></head><body>'
            '<nav><p>Été 2027</p><h3>Les premiers noms.</h3>'
            '<ul><li>Navigation</li></ul></nav>'
            '<main><h2>Festival Foudre Libre 2027</h2>'
            '<p>19, 20 &amp; 21 AOÛT 2027</p><p>Légna (39) · Jura</p>'
            '<figure><figcaption><p>Été 2027</p>'
            '<h3>Les premiers noms.</h3><ul>'
            '<li><a>Foudre Noire ↗</a></li><li>Brume Rouge</li>'
            '<li>Ombre Vive</li></ul></figcaption></figure>'
            '<h2>Billetterie</h2><ul><li>Camping</li></ul>'
            '<p>Hiver 2027</p><h3>Les premiers noms.</h3>'
            '<ul><li>Artiste Hivernal</li></ul>'
            '<p>Été 2026</p><h3>Les premiers noms.</h3>'
            '<ul><li>Ancien Artiste</li></ul></main></body></html>')
        expected = ["Foudre Noire", "Brume Rouge", "Ombre Vive"]
        self.assertEqual(season_scoped_first_names(page(html), html, row, DAY),
                         expected)
        for bad in (
            html.replace("19, 20 et 21", "19, 20 et 22"),
            html.replace("<figcaption><p>Été 2027</p>",
                         "<figcaption><p>Hiver 2027</p>"),
            html.replace("<figcaption><p>Été 2027</p>",
                         "<figcaption><p>Été 2026</p>"),
        ):
            self.assertEqual(season_scoped_first_names(page(bad), bad, row, DAY),
                             [])
        original = doc(row)
        out, report = apply_independently_verified_updates(
            original, original, DAY,
            fetch=lambda _: (_ for _ in ()).throw(OSError("HTTP 403")),
            browser_fetch=lambda _: html, commune_resolver=lambda *_: None,
            limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(updated["lineup"], expected)
        self.assertEqual(updated["bands"], 3)
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_split_title_description_visible_city_and_roster(self):
        from future_city_preflight import current_edition_description, exact_edition_city
        from grossesondes_existing_official_updates import season_scoped_first_names
        site = "https://festival-exemple.fr/"
        row = festival("festival-foudre-libre-2027", site,
                       dates=("2027-08-19", "2027-08-21"))
        row.update(name="Festival Foudre Libre 2027", department=None)
        html = (
            '<html><head><title>Festival Foudre Libre</title>'
            '<meta property="og:description" content="Été 2027 · '
            '19, 20 et 21 août à Légna (39)"></head><body>'
            '<main><section><p>7e édition</p><h2>Et cet été</h2>'
            '<p>19, 20 &amp; 21 AOÛT 2027<br/>Légna (39) · Jura</p>'
            '<figure><figcaption><p>Été 2027</p>'
            '<h3>Les premiers noms.</h3><ul><li>Brume Noire</li>'
            '<li>Foudre Rouge</li></ul></figcaption></figure></section>'
            '<section><p>Hiver 2027</p><h3>Les premiers noms.</h3>'
            '<ul><li>Autre Artiste</li></ul></section></main></body></html>')
        self.assertEqual(current_edition_description(html, row),
                         {"city": "Légna", "season": "ete", "year": 2027})
        self.assertEqual(exact_edition_city(html, row)["city"], "Légna")
        self.assertEqual(season_scoped_first_names(page(html), html, row, DAY),
                         ["Brume Noire", "Foudre Rouge"])
        for bad in (
            html.replace("21 AOÛT 2027", "22 AOÛT 2027"),
            html.replace("<br/>Légna (39)", "</p><p>Légna (39)"),
            html.replace("<br/>Légna (39)", "<br/>Légna (01)"),
            html.replace("<title>Festival Foudre Libre", "<title>Autre Festival"),
            html.replace("</head>", '<meta name="description" content="Hiver 2027 · '
                         '13 février à Légna (39)"></head>'),
        ):
            self.assertIsNone(current_edition_description(bad, row))
            self.assertEqual(season_scoped_first_names(page(bad), bad, row, DAY), [])
        original = doc(row)
        def admin(city, department):
            return {"city": city, "lat": 46.47, "lon": 5.64,
                    "codeInsee": "39000",
                    "geoSource": "https://geo.api.gouv.fr/communes?nom=L%C3%A9gna"}
        out, report = apply_independently_verified_updates(
            original, original, DAY,
            fetch=lambda _: (_ for _ in ()).throw(OSError("HTTP 403")),
            browser_fetch=lambda _: html, commune_resolver=admin,
            limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(updated["city"], "Légna")
        self.assertTrue(updated["showOnMap"])
        self.assertEqual(updated["lineup"], ["Brume Noire", "Foudre Rouge"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(report["accepted"], [row["slug"]])

    def test_seasonal_ticket_cards_preserve_price_tiers_and_status(self):
        from grossesondes_existing_official_updates import (
            seasonal_ticket_card_offers, seasonal_ticket_summary,
        )
        site = "https://festival-exemple.fr/"
        row = festival("festival-foudre-libre-2027", site,
                       dates=("2027-08-19", "2027-08-21"))
        row.update(name="Festival Foudre Libre 2027", department="39")
        html = (
            '<html><head><title>Festival Foudre Libre</title>'
            '<meta property="og:description" content="Été 2027 · '
            '19, 20 et 21 août à Légna (39)"></head><body><main>'
            '<section><p>19, 20 &amp; 21 AOÛT 2027<br/>Légna (39) · Jura</p></section>'
            '<section><p>Billetterie · Été 2027</p><h2>Choisis ton pass.</h2><ul>'
            '<li><img alt="Pass 3 jours Tarif réduit : 89 €."><p>Festival</p>'
            '<h3>Tarif réduit</h3><p>Disponibilité : Épuisé</p></li>'
            '<li><img alt="Pass 3 jours Plein tarif : 115 €."><p>Festival</p>'
            '<h3>Pass 3 jours · Plein tarif</h3><p>Disponibilité : Disponible</p></li>'
            '<li><img alt="Pass 3 jours Soutien : 130 €."><p>Festival</p>'
            '<h3>Tarif soutien</h3><p>Disponibilité : Disponible</p></li>'
            '<li><p>Camping</p><h3>Aire de bivouac</h3><p>Gratuit</p></li>'
            '</ul></section><section><p>Billetterie · Hiver 2027</p><ul>'
            '<li><img alt="Pass 1 jour Hiver : 35 €"><p>Festival</p>'
            '<h3>Hiver</h3><p>Disponibilité : Disponible</p></li>'
            '</ul></section></main></body></html>')
        offers = seasonal_ticket_card_offers(html, row, DAY)
        self.assertEqual(len(offers), 3)
        self.assertEqual(offers[(3, "tarif reduit")], ("Tarif réduit", "89 €", "épuisé"))
        self.assertEqual(offers[(3, "plein tarif")], ("Plein tarif", "115 €", "disponible"))
        summary = seasonal_ticket_summary(offers)
        self.assertIn("130 € (disponible)", summary)
        self.assertIn("89 € (épuisé)", summary)
        self.assertNotIn("35 €", summary)
        for bad in (
            html.replace("Disponibilité : Épuisé", "Disponibilité : Actualisation…"),
            html.replace('alt="Pass 3 jours Tarif réduit', 'hidden alt="Pass 3 jours Tarif réduit'),
            html.replace("Pass 3 jours Soutien", "Pass 3 jours Autre formule"),
            html.replace("Billetterie · Été 2027", "Billetterie · Été 2026"),
            html.replace("21 AOÛT 2027", "22 AOÛT 2027"),
            html.replace("115 €.", "115 €.").replace(
                "Disponibilité : Disponible</p></li><li><img alt=\"Pass 3 jours Soutien",
                "Disponibilité : Épuisé</p><p>Disponibilité : Disponible</p></li><li><img alt=\"Pass 3 jours Soutien"),
        ):
            self.assertEqual(seasonal_ticket_card_offers(bad, row, DAY), {})
        self.assertIn("formules affichées épuisées", seasonal_ticket_summary({
            (3, "tarif reduit"): ("Tarif réduit", "89 €", "épuisé")}))
        original = doc(row)
        out, report = apply_independently_verified_updates(
            original, original, DAY,
            fetch=lambda _: (_ for _ in ()).throw(OSError("HTTP 403")),
            browser_fetch=lambda _: html, commune_resolver=lambda *_: None,
            limit=1, tick=0)
        updated = out["festivals"][0]
        self.assertEqual(updated["price"], summary)
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(report["accepted"], [row["slug"]])

        # A previously published canonical set must refresh both amounts and
        # availability, including exhaustion of every displayed paid tier.
        sold_out = html.replace("Disponibilité : Disponible", "Disponibilité : Épuisé")
        sold_out = sold_out.replace("115 €.", "119 €.")
        sold_doc, sold_report = apply_independently_verified_updates(
            out, out, DAY, fetch=lambda _: sold_out,
            commune_resolver=lambda *_: None, limit=1, tick=0)
        sold = sold_doc["festivals"][0]
        self.assertIn("119 € (épuisé)", sold["price"])
        self.assertIn("formules affichées épuisées", sold["price"])
        self.assertNotIn("billetterie officielle ouverte", sold["price"])
        self.assertTrue(_verified_official_update_delta(updated, sold))
        self.assertEqual(sold_report["accepted"], [row["slug"]])
        # A disappeared card is not proof of a removed or sold-out tier.
        incomplete = sold_out.replace(
            '<li><img alt="Pass 3 jours Soutien : 130 €."><p>Festival</p>'
            '<h3>Tarif soutien</h3><p>Disponibilité : Épuisé</p></li>', '')
        self.assertNotEqual(incomplete, sold_out)
        result, _ = apply_independently_verified_updates(
            sold_doc, sold_doc, DAY, fetch=lambda _: incomplete,
            commune_resolver=lambda *_: None, limit=1, tick=0)
        self.assertEqual(result["festivals"][0]["price"], sold["price"])

        # A raw response with valid edition identity but all statuses still
        # loading must not suppress the independently rendered same-root DOM.
        pending = html.replace("Disponibilité : Épuisé", "Disponibilité : Actualisation…").replace(
            "Disponibilité : Disponible", "Disponibilité : Actualisation…")
        out, report = apply_independently_verified_updates(
            original, original, DAY, fetch=lambda _: pending,
            browser_fetch=lambda _: html, browser_sites=(site,),
            commune_resolver=lambda *_: None, limit=1, tick=0)
        self.assertEqual(out["festivals"][0]["price"], summary)
        self.assertTrue(_verified_official_update_delta(row, out["festivals"][0]))
        diagnostic = report["official_edition_diagnostics"][0]
        self.assertTrue(diagnostic["seasonal_ticket_rendered_proof"])
        self.assertEqual(diagnostic["seasonal_ticket_tiers_found"], 3)
        self.assertEqual(diagnostic["commune_diagnostic"],
                         "admin_resolution_unavailable_or_ambiguous")
        # An explicit competing raw status is not merely a loading screen.
        mixed = pending.replace("Disponibilité : Actualisation…",
                                "Disponibilité : Épuisé", 1)
        for raw, allowed in ((mixed, (site,)), (pending, ())):
            out, report = apply_independently_verified_updates(
                original, original, DAY, fetch=lambda _: raw,
                browser_fetch=lambda _: html, browser_sites=allowed,
                commune_resolver=lambda *_: None, limit=1, tick=0)
            self.assertIsNone(out["festivals"][0]["price"])
            self.assertFalse(report["official_edition_diagnostics"][0]
                             ["seasonal_ticket_rendered_proof"])


    def test_linked_official_news_can_recover_when_both_raw_requests_fail(self):
        signed = doc(festival("mozhell-open-air", MOZHELL))
        browser_calls = []
        def blocked(_):
            raise OSError("HTTP 403")
        def browser(url):
            browser_calls.append(url)
            return {MOZHELL: HOME, ARTICLE: NEWS}[url]
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=blocked, browser_fetch=browser,
            limit=1, tick=0)
        self.assertEqual(browser_calls, [MOZHELL, ARTICLE])
        self.assertEqual(out["festivals"][0]["lineup"],
                         ["Ultra Vomit", "THE ARRS", "LocoMuerte"])
        self.assertEqual(report["browser_recoveries"], 1)
        self.assertEqual(report["unavailable"], 0)

    def test_isolated_browser_wrong_edition_cannot_modify_signed_row(self):
        row = festival("mozhell-open-air", MOZHELL)
        signed = doc(row)
        def fail(_):
            raise OSError("HTTP 403")
        fake = HOME.replace("2027", "2026").replace("25 juillet", "25 mars")
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=fail, browser_fetch=lambda _: fake,
            limit=1, tick=0)
        self.assertEqual(out, signed)
        self.assertEqual(report["browser_recoveries"], 1)
        self.assertEqual(report["accepted"], [])

    def test_prevalidated_ticket_status_and_new_prices_are_composable(self):
        # Reproduces the actual Motocultor Publisher order: a separately
        # validated ticket-availability update precedes the current official
        # price recheck on the same signed edition.
        row = festival(
            "motocultor-festival", MOTO,
            dates=("2027-08-19", "2027-08-22"),
            lineup=["Helloween", "Halestorm"],
            price="Pass 1 jour : 82 € — billetterie officielle ouverte")
        row["name"] = "Motocultor Festival"
        signed = doc(row)
        intermediate = deepcopy(signed)
        intermediate["festivals"][0]["ticketAvailability"] = {
            "source": MOTO, "verifiedAt": DAY,
            "scope": "per_category_only", "categories": [
                {"name": "Pass 1 jour", "status": "in_stock"},
                {"name": "Pass 4 jours", "status": "in_stock"}]}
        official_home = (
            "<main><h1>Motocultor Festival 2027</h1>"
            "<p>Carhaix, du 19 au 22 août 2027.</p>"
            "<section><ul><li><h3>Pass 4 jours</h3><p>Les quatre "
            "jours du festival.</p><ol><li>Tarif normal239 €En vente"
            "</li></ol></li><li><h3>Pass 1 jour</h3>"
            "<p>Choisissez votre journée.</p>"
            "<ol><li>Journée au choix82 €En vente</li></ol>"
            "</li></ul></section>"
            "<article><p>Les Pass 4J Early Birds sont SOLD OUT ; "
            "le Pass 4J passe au tarif normal de 239 € hors frais, "
            "et les Pass 1J restent en vente.</p></article></main>")
        out, report = apply_independently_verified_updates(
            intermediate, signed, DAY, fetch=lambda _: official_home,
            limit=1, tick=0)
        value = out["festivals"][0]
        self.assertEqual(value["ticketAvailability"],
                         intermediate["festivals"][0]["ticketAvailability"])
        self.assertIn("Pass 4 jours : 239 €", value["price"])
        self.assertIn("Pass 1 jour : 82 €", value["price"])
        self.assertEqual(report["accepted"], ["motocultor-festival"])
        # The official delta is valid ONLY relative to the prior stage.
        # A combined signed-row delta is deliberately NOT accepted as a
        # single unqualified official update.
        self.assertTrue(_verified_official_update_delta(
            intermediate["festivals"][0], value))
        self.assertFalse(_verified_official_update_delta(row, value))

        # Other pre-mutated fields are not admissible to the official scan.
        altered = deepcopy(intermediate)
        altered["festivals"][0]["lineup"].append("unverified private artist")
        unchanged, held = apply_independently_verified_updates(
            altered, signed, DAY, fetch=lambda _: official_home,
            limit=1, tick=0)
        self.assertEqual(unchanged, altered)
        self.assertEqual(held["official_edition_diagnostics"][0]["reason"],
                         "different_from_current_signed_edition")

    def test_official_host_diagnostics_do_not_leak_fetch_errors(self):
        import json
        row = festival("mozhell-open-air", MOZHELL)
        signed = doc(row)
        def forbidden_fetch(_url):
            raise ValueError("UNTRUSTED_PRIVATE_MESSAGE_DO_NOT_LOG")
        target, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=forbidden_fetch, limit=1, tick=0)
        self.assertEqual(target, signed)
        self.assertEqual(report["checked_official_hosts"], 1)
        self.assertEqual(report["checked_official_sources"], [MOZHELL])
        self.assertEqual(report["unavailable"], 1)
        self.assertEqual(report["unavailable_official_sources"],
                         [{"url": MOZHELL, "error_type": "ValueError"}])
        self.assertNotIn("UNTRUSTED_PRIVATE_MESSAGE_DO_NOT_LOG",
                         json.dumps(report))

    def test_official_scan_explains_no_changed_fields_without_mutating_catalogue(self):
        row = festival("mozhell-open-air", MOZHELL)
        signed = doc(row)
        home = "<main><h1>mozhell-open-air 2027</h1><p>Infos festival 2027</p></main>"
        target, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda _: home, limit=1, tick=0)
        self.assertEqual(target, signed)
        self.assertEqual(report["unavailable_official_sources"], [])
        self.assertEqual(report["checked_official_sources"], [MOZHELL])
        self.assertEqual(report["official_edition_diagnostics"][0]["slug"],
                         row["slug"])
        self.assertTrue(report["official_edition_diagnostics"][0][
            "homepage_matches_signed_edition"])
        self.assertEqual(report["official_edition_diagnostics"][0]["reason"],
                         "no_changed_fields_from_official_evidence")

    def test_current_official_lineup_location_heading_and_tickets(self):
        # A current-edition homepage may group artists beneath
        # "Ils seront à Carhaix" without a "groupes annoncés" heading.
        # The complete 2027 edition identity is independently checked.
        row = festival(
            "motocultor-festival", MOTO,
            dates=("2027-08-19", "2027-08-22"),
            lineup=["Helloween", "Halestorm"],
            price="Pass 4 jours : 228 € (Early Bird 3)")
        home = (
            "<main><p>Du jeudi 19 au dimanche 22 août 2027</p>"
            "<h2>Ils seront à Carhaix</h2><ul>"
            "<li>Helloween</li><li>Alestorm</li>"
            "<li>Cavalera Chaos A.D.</li><li>VCTMS</li>"
            "<li>Alestorm</li><li>+ 12 groupes à confirmer</li>"
            "</ul><h3>Pass 4 jours</h3>"
            "<p>Tarif normal 239 € en vente</p>"
            "<h3>Pass 1 jour</h3><p>82 € en vente</p>"
            "<p>Motocultor Festival 2027</p></main>")
        signed = doc(row)
        updated, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda _: home, limit=1, tick=0)
        festival_2027 = updated["festivals"][0]
        self.assertEqual(
            festival_2027["lineup"],
            ["Helloween", "Halestorm", "Alestorm",
             "Cavalera Chaos A.D.", "VCTMS"])
        self.assertEqual(festival_2027["bands"], 5)
        self.assertIn("239 €", festival_2027["price"])
        self.assertIn("82 €", festival_2027["price"])
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertTrue(_verified_official_update_delta(row, festival_2027))

        # A current-year page cannot serve as proof for next year's edition.
        old_home = home.replace("2027", "2026")
        untouched, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda _: old_home, limit=1, tick=0)
        self.assertEqual(untouched["festivals"][0], row)
        self.assertEqual(report["accepted"], [])

    def test_cloud_scan_rotation_ignores_pr_only_run_numbers(self):
        # 48 signed official hosts must be covered by the two daily
        # publisher scans regardless of any intervening CI-only PR runs.
        from datetime import date
        yml = (Path(__file__).resolve().parents[1] /
               ".github/workflows/grossesondes-cloud-sync.yml"
               ).read_text(encoding="utf-8")
        self.assertNotIn("GROSSES_ONDES_OFFICIAL_UPDATE_RUN:", yml)
        self.assertIn("cron: '47 10 * * *'", yml)
        self.assertIn("cron: '45 17 * * *'", yml)
        hosts = [festival(f"festival-{i:02d}",
                          f"https://festival-{i:02d}.fr/")
                 for i in range(48)]
        published = doc(*hosts)
        morning = date.fromisoformat(DAY).toordinal() * 2
        first = {url for url, _ in signed_rotation(
            published, DAY, limit=24, tick=morning)}
        second = {url for url, _ in signed_rotation(
            published, DAY, limit=24, tick=morning + 1)}
        self.assertEqual(len(first), 24)
        self.assertEqual(len(second), 24)
        self.assertFalse(first & second)
        self.assertEqual(len(first | second), 48)

    def test_motocultor_real_format_from_official_article(self):
        row = festival("motocultor", MOTO,
                       dates=("2027-08-19", "2027-08-22"),
                       lineup=["Helloween", "Halestorm"])
        signed = doc(row)
        result, report = apply_independently_verified_updates(
            signed, signed, DAY, limit=1, tick=0,
            fetch=lambda u: {MOTO: MOTO_HOME, MOTO_NEWS: MOTO_ARTICLE}[u])
        names = result["festivals"][0]["lineup"]
        self.assertIn("Alestorm", names)
        self.assertIn("Flotsam & Jetsam", names)
        self.assertIn("Les Bâtards du Roi", names)
        self.assertIn("VCTMS", names)
        self.assertEqual(len(names), 23)
        self.assertEqual(report["accepted_changes"][0]["artists_added"], 21)

    def test_image_only_edition_h1_proves_signed_motocultor_2027(self):
        # Real Astro homepage: the hero H1 contains ONLY the edition logo
        # image. The accessible alt is the visible name/year; date and ticket
        # details are ordinary HTML. News <article> cards compete for scope.
        home = (
            "<main><header><h1 class='hero__logo'>"
            "<img alt='Motocultor Festival 2027' src='/logo.webp'></h1>"
            "<p>Du jeudi 19 au dimanche 22 août 2027</p></header>"
            "<h2>Ils seront à Carhaix</h2><ul><li>Helloween</li>"
            "<li>Halestorm</li></ul>"
            "<h2>Billetterie</h2>"
            "<h3>Pass 4 jours</h3>"
            "<p>Les quatre jours du festival.</p>"
            "<ol><li><span>Tarif normal</span>"
            "<span>239 €</span><span>En vente</span></li></ol>"
            "<h3>Pass 1 jour</h3>"
            "<p>Choisissez votre journée.</p>"
            "<ol><li><span>Journée au choix</span>"
            "<span>82 €</span><span>En vente</span></li></ol>"
            "<article><h3><a href='/actualites/21-nouveaux-groupes/'>"
            "21 nouveaux noms rejoignent l'affiche !</a></h3></article>"
            "</main>")
        row = festival("motocultor-festival", MOTO,
                       dates=("2027-08-19", "2027-08-22"),
                       lineup=["Helloween", "Halestorm"],
                       price="Pass 4 jours : 228 € (Early Bird 3)")
        row["name"] = "Motocultor Festival"  # public signed row lacks year
        signed = doc(row)
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, limit=1, tick=0,
            fetch=lambda u: {MOTO: home, MOTO_NEWS: MOTO_ARTICLE}[u])
        updated = out["festivals"][0]
        self.assertEqual(report["accepted"], ["motocultor-festival"])
        self.assertEqual(updated["bands"], 23)
        self.assertIn("Alestorm", updated["lineup"])
        self.assertIn("VCTMS", updated["lineup"])
        self.assertIn("239 €", updated["price"])
        self.assertIn("82 €", updated["price"])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_only_accessible_visible_heading_logo_can_identify_edition(self):
        parsed = page(
            "<main><h1><img alt='Motocultor Festival 2027' "
            "src='/signed.webp'></h1><p>19 au 22 août 2027</p></main>")
        self.assertTrue(any(b["tag"] == "h1" and
                            b["text"] == "Motocultor Festival 2027"
                            for b in parsed.blocks))
        # Non-heading logo and hidden image cannot authenticate an edition.
        ignored = page(
            "<main><img alt='Motocultor Festival 2027' src='/other.webp'>"
            "<h1>Événement annoncé</h1>"
            "<span aria-hidden='true'>"
            "<img alt='Motocultor Festival 2027' src='/hidden.webp'>"
            "</span><p>19 au 22 août 2027</p></main>")
        self.assertFalse(any("Motocultor Festival 2027" in b["text"]
                             for b in ignored.blocks))

    def test_no_artist_count_ceiling_for_a_verified_official_roster(self):
        # A real festival can confirm >60 groups on its own official page.
        # The HTML, source, edition and individual names remain validated.
        row = festival("mozhell-open-air", MOZHELL)
        announced = [f"Artist {i:03d}" for i in range(1, 76)]
        official = (
            "<main><h1>MozHell Open Air 2027</h1>"
            "<h2>Groupes annoncés</h2><ul>" +
            "".join(f"<li>{name}</li>" for name in announced) +
            "</ul></main>"
        )
        signed = doc(row)
        result, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda url: official, limit=1, tick=0)
        new = result["festivals"][0]
        self.assertEqual(new["lineup"], announced)
        self.assertEqual(new["bands"], 75)
        self.assertTrue(_verified_official_update_delta(row, new))
        self.assertEqual(report["accepted"], ["mozhell-open-air"])

    def test_motocultor_homepage_news_cards_do_not_hide_main_ticket_prices(self):
        # Public homepage mixes historic news <article> cards with 2027
        # programming and ticket categories in <main>.
        home = (MOTO_HOME.replace("</main>", (
            "<h3>Pass 4 jours</h3><p>Tarif normal 239 € en vente</p>"
            "<h3>Pass 1 jour</h3><p>Journée au choix 82 € en vente</p>"
            "</main>")) +
            "<article><p>Dernières actualités : édition 2026</p></article>")
        row = festival(
            "motocultor-festival", MOTO,
            dates=("2027-08-19", "2027-08-22"),
            lineup=["Helloween", "Halestorm"],
            price="Pass 4 jours : 228 € (Early Bird 3)")
        signed = doc(row)
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, limit=1, tick=0,
            fetch=lambda url: {MOTO: home, MOTO_NEWS: MOTO_ARTICLE}[url])
        updated = out["festivals"][0]
        self.assertEqual(updated["bands"], 23)
        self.assertIn("Alestorm", updated["lineup"])
        self.assertIn("239 €", updated["price"])
        self.assertIn("82 €", updated["price"])
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertTrue(_verified_official_update_delta(row, updated))

    def test_motocultor_real_layout_header_outside_main_news_inside_main(self):
        # Real signed homepage composition: the 2027 logo is in a header,
        # ticket cards in main, and archival 2026 articles inside main.
        # Exactly one John Bush act, despite two historical billings.
        long_billing = "John Bush celebrating the songs of Anthrax, 1993-2003"
        home = (
            "<header><h1><img alt='Motocultor Festival 2027' "
            "src='/current.webp'></h1>"
            "<p>Du jeudi 19 au dimanche 22 août 2027</p></header>"
            "<main><section><h2>Ils seront à Carhaix</h2><ul>"
            "<li>Helloween</li><li>John Bush "
            "celebrating the songs of Anthrax, 1993-2003</li></ul></section>"
            "<section><h2>Billetterie</h2><ul><li><h3>Pass 4 jours</h3>"
            "<p>Les quatre jours du festival</p><ol>"
            "<li>Tarif normal 239 € En vente</li></ol></li>"
            "<li><h3>Pass 1 jour</h3><ol>"
            "<li>Journée au choix 82 € En vente</li></ol></li></ul></section>"
            "<article><h3>Souvenirs 2026</h3>"
            "<p>Ancienne édition 2026 en images</p></article></main>"
        )
        row = festival("motocultor-festival", MOTO,
                       dates=("2027-08-19", "2027-08-22"),
                       lineup=["Helloween", "John Bush", long_billing],
                       price="Pass 4 jours : 228 € (Early Bird 3)")
        row["name"] = "Motocultor Festival"
        signed = doc(row)
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, limit=1, tick=0,
            fetch=lambda _: home)
        updated = out["festivals"][0]
        self.assertEqual(updated["lineup"], ["Helloween", long_billing])
        self.assertEqual(updated["bands"], 2)
        self.assertIn("239 €", updated["price"])
        self.assertIn("82 €", updated["price"])
        self.assertEqual(report["accepted"], ["motocultor-festival"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        tampered = deepcopy(updated)
        tampered["lineup"] = ["Helloween"]
        tampered["bands"] = 1
        self.assertFalse(_verified_official_update_delta(row, tampered))

    def test_live_pass_card_ignores_sold_out_earlier_tier(self):
        # The real festival site now advertises the regular 4-day pass at
        # 239 euros, despite three older Early Bird tiers being sold out.
        # A nested LI card can contain both words "épuisé" and "en vente".
        home = (
            "<header><h1>Motocultor Festival 2027</h1>"
            "<p>19 au 22 août 2027</p></header>"
            "<main><section><ul>"
            "<li><h3>Pass 4 jours</h3>"
            "<p>Early Bird 3 : 228 € Épuisé</p>"
            "<p>Tarif normal 239 € En vente</p>"
            "<p>Hors frais de location</p></li>"
            "<li><h3>Pass 1 jour</h3>"
            "<p>Journée au choix 82 € En vente</p></li>"
            "</ul></section>"
            "<article><h3>Pass 4 jours Early Birds SOLD OUT</h3>"
            "<p>L'ancienne offre est épuisée</p></article></main>"
        )
        clean = page(home)
        available = advertised_passes([
            b for b in clean.blocks if b["scope"] == "main"])
        self.assertEqual(available, {4: "239 €", 1: "82 €"})
        row = festival(
            "motocultor-festival", MOTO,
            dates=("2027-08-19", "2027-08-22"),
            lineup=["Helloween"],
            price="Pass 4 jours : 228 € (Early Bird 3)")
        row["name"] = "Motocultor Festival"
        updated, report = apply_independently_verified_updates(
            doc(row), doc(row), DAY, limit=1, tick=0,
            fetch=lambda _: home)
        self.assertEqual(report["accepted"], [row["slug"]])
        self.assertEqual(
            updated["festivals"][0]["price"],
            "Pass 4 jours : 239 € ; Pass 1 jour : 82 €"
            " — billetterie officielle ouverte")
        self.assertTrue(_verified_official_update_delta(
            row, updated["festivals"][0]))

        sold_out = (
            "<main><h1>Motocultor Festival 2027</h1>"
            "<li><h3>Pass 4 jours</h3>"
            "<p>Tarif normal 239 € Épuisé</p></li></main>")
        self.assertEqual(advertised_passes(page(sold_out).relevant()), {})

    def test_official_4j_normal_price_after_sold_out_early_bird(self):
        # Reproduces the current 21-Nov first-party announcement: "Pass 4J"
        # is the shorthand for pass 4 jours. The *Early Bird* tiers were
        # sold out; the currently available normal pass costs 239 €.
        news = (
            "<main><article>"
            "<h1>Les Pass 4J Early Birds sont SOLD OUT !</h1>"
            "<p>Motocultor Festival 2027, 19 au 22 août à Carhaix.</p>"
            "<h2>Le Pass 4J passe au tarif normal</h2>"
            "<p>Après l'épuisement des trois paliers d'Early Birds, "
            "le Pass 4J est désormais disponible au tarif normal "
            "de 239 € (hors frais de location).</p>"
            "<p>Les Pass 1J sont également disponibles à la vente "
            "depuis une semaine.</p></article></main>"
        )
        found = advertised_passes(page(news).relevant())
        self.assertEqual(found, {4: "239 €"})
        self.assertEqual(
            advertised_passes(page(
                "<article><h2>Les Pass 4J Early Birds sont SOLD OUT !</h2>"
                "<p>Ancien palier 228 € épuisé.</p></article>"
            ).relevant()), {})

        home = (
            MOTO_HOME.replace("</main>",
                "<section><h3>Pass 1 jour</h3>"
                "<p>Journée au choix 82 € en vente</p></section>"
                "<a href='/actualites/early-birds-epuises/'>"
                "Pass 4J tarif normal annoncé</a></main>")
        )
        ticket_url = "https://www.motocultor-festival.com/actualites/early-birds-epuises/"
        row = festival("motocultor-festival", MOTO,
                       dates=("2027-08-19", "2027-08-22"),
                       lineup=["Helloween"],
                       price="Pass 4 jours : 228 € (Early Bird 3)")
        row["name"] = "Motocultor Festival"
        pages = {MOTO: home, ticket_url: news, MOTO_NEWS: MOTO_ARTICLE}
        updated, report = apply_independently_verified_updates(
            doc(row), doc(row), DAY, limit=1, tick=0,
            fetch=lambda url: pages[url])
        self.assertEqual(report["accepted"], [row["slug"]])
        item = updated["festivals"][0]
        self.assertIn("239 €", item["price"])
        self.assertIn("82 €", item["price"])
        self.assertNotIn("228 €", item["price"])
        self.assertIn(ticket_url, item["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, item))

    def test_normal_four_day_fare_in_mixed_one_day_official_teaser(self):
        # Motocultor official homepage: 4J moved from sold-out Early Bird
        # to the normal tier, while 1J stays in sale without a price HERE.
        teaser = (
            "<main><article><p>Les trois paliers d'Early Birds sont "
            "épuisés. Le Pass 4J passe au tarif normal de 239 € hors frais "
            "de location, et les Pass 1J restent en vente.</p>"
            "</article></main>")
        self.assertEqual(advertised_passes(page(teaser).relevant()),
                         {4: "239 €"})
        # Ticket cards on the same first-party home offer the actual 1J
        # amount. Keep both distinct amounts, independent of page order.
        cards = (
            "<main><ul><li>Pass 4 jours <p>Tarif normal239 €En vente"
            "</p></li><li>Pass 1 jour <p>Journée au choix82 €En "
            "vente</p></li></ul></main>")
        offers = advertised_passes(page(cards).relevant())
        offers.update(advertised_passes(page(teaser).relevant()))
        self.assertEqual(offers, {4: "239 €", 1: "82 €"})

    def test_one_day_pass_never_borrows_four_day_price_from_same_news_teaser(self):
        # Real official news teasers mention BOTH categories in one paragraph,
        # but only the 4-day pass has a stated amount. Do not invent a 1J price.
        combined = (
            "<main><article><p>Le Pass 4J est désormais disponible au tarif "
            "normal de 239 €, et les Pass 1J restent disponibles à la vente."
            "</p></article></main>")
        self.assertEqual(advertised_passes(page(combined).relevant()),
                         {4: "239 €"})
        # Price association remains strict when the 4-day offer is sold out.
        sold_out = (
            "<main><p>Les Pass 4J Early Bird à 228 € sont SOLD OUT, et "
            "les Pass 1J sont disponibles sans tarif annoncé.</p></main>")
        self.assertEqual(advertised_passes(page(sold_out).relevant()), {})

    def test_artist_alias_cannot_collapse_without_current_official_roster(self):
        from grossesondes_existing_official_updates import verified_artist_alias_cleanup
        long_billing = "John Bush celebrating the songs of Anthrax, 1993-2003"
        old = ["Helloween", "John Bush", long_billing]
        self.assertEqual(verified_artist_alias_cleanup(old, []), old)
        self.assertEqual(
            verified_artist_alias_cleanup(old, [long_billing]),
            ["Helloween", long_billing])
        self.assertEqual(
            verified_artist_alias_cleanup(
                ["Foo", "Foo Fighters"], ["Foo Fighters"]),
            ["Foo", "Foo Fighters"])

    def test_large_isolated_root_and_programme_survive_full_publisher(self):
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row["name"] = "Festival Exemple"
        row.pop("lineup")
        row["bands"] = None
        padding = "<script>" + "x" * 700_000 + "</script>"
        root = '<main><a href="/en/lineup">Line up</a></main>'
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<p>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</p>'
                '<a href="/en/artist/alpha-band">Alpha Band</a>'
                '<a href="/en/artist/beta-band">Beta Band</a></main>')
        original = doc(row)
        for raw_root in (None, "<main>Loading</main>", root):
            with self.subTest(raw_root=raw_root):
                def fetch(address):
                    if address == site and raw_root is not None:
                        return raw_root
                    raise ValueError("Unbounded HTML body")
                calls = []
                def browser(address):
                    calls.append(address)
                    return {site: padding + root, url: padding + grid}[address]
                updated, report = apply_independently_verified_updates(
                    original, original, DAY, tick=0, fetch=fetch,
                    browser_fetch=browser, browser_sites=(site,),
                    commune_resolver=lambda *_: None)
                self.assertEqual(updated["festivals"][0]["lineup"], ["Alpha Band", "Beta Band"])
                self.assertIn(url, calls)
                self.assertEqual(report["official_edition_diagnostics"][0]["linked_pages_fetched"], 1)

    def test_large_optional_ocr_dom_cannot_abort_publisher(self):
        from grossesondes_existing_official_updates import independently_read_posters
        site = "https://festival-exemple.fr/"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        root = '<main><p>Festival Exemple 2027</p></main>'
        for size in (700_000, 1_500_000):
            with self.subTest(size=size):
                rendered = "<script>" + "x" * size + "</script>" + root
                def unexpected_reader(*args, **kwargs):
                    self.fail("No official poster candidate")
                self.assertEqual(independently_read_posters(
                    site, row, root, rendered, unexpected_reader, [1]), ([], None, []))

    def test_linkless_raw_root_recovers_only_signed_rendered_programme(self):
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row["name"] = "Festival Exemple"
        row.pop("lineup")
        row["bands"] = None
        shell = "<main>Loading</main>"
        rendered = ('<main><a href="/en/lineup">Line up</a>'
                    '<a href="https://external.example/lineup">Fake</a></main>')
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<p>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</p>'
                '<a href="/en/artist/alpha-band">Alpha Band</a>'
                '<a href="/en/artist/beta-band">Beta Band</a></main>')
        original = doc(row)
        calls = []
        def fetch(address):
            calls.append(address)
            return {site: shell, url: grid}[address]
        updated, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=fetch,
            browser_fetch={site: rendered}.__getitem__, browser_sites=(site,),
            commune_resolver=lambda *_: None)
        self.assertEqual(calls, [site, url])
        self.assertEqual(updated["festivals"][0]["lineup"], ["Alpha Band", "Beta Band"])
        self.assertEqual(report["browser_recoveries"], 1)
        self.assertEqual(report["official_edition_diagnostics"][0]["linked_pages_fetched"], 1)
        unchanged, _ = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=fetch,
            browser_fetch={site: rendered}.__getitem__, browser_sites=(),
            commune_resolver=lambda *_: None)
        self.assertEqual(unchanged["festivals"][0], row)

    def test_linkless_rendered_root_can_prove_exact_visible_roster_only(self):
        site = "https://festival-exemple.fr/"
        row = festival("festival-exemple-2027", site, dates=("2027-06-25", "2027-06-26"))
        row.update(name="Festival Exemple 2027", bands=None)
        shell = "<main>Loading</main>"
        rendered = ('<main><h1>Festival Exemple 2027</h1><p>25 au 26 juin 2027</p>'
                    '<h2>Groupes annoncés</h2><ul><li>Alpha Band</li><li>Beta Band</li></ul>'
                    '<h2>Tarifs</h2><p>Pass 2 jours : 99 €</p></main>')
        original = doc(row)
        def check(raw, browser, signed=original):
            return apply_independently_verified_updates(
                signed, signed, DAY, tick=0, fetch=lambda _: raw,
                browser_fetch=lambda _: browser, browser_sites=(site,),
                commune_resolver=lambda *_: None)
        out, report = check(shell, rendered)
        self.assertEqual(out["festivals"][0]["lineup"], ["Alpha Band", "Beta Band"])
        self.assertEqual(out["festivals"][0]["bands"], 2)
        self.assertIsNone(out["festivals"][0]["price"])
        self.assertEqual(report["browser_recoveries"], 1)
        self.assertTrue(_verified_official_update_delta(row, out["festivals"][0]))
        for invalid in (rendered.replace("25 au 26", "26 au 27"),
                        rendered.replace("2027", "2026"),
                        rendered.replace("<ul>", "<ul hidden>"),
                        rendered.replace("Festival Exemple", "Autre Festival"),
                        rendered.replace("<h2>Tarifs", "<p>Festival annulé</p><h2>Tarifs")):
            with self.subTest(invalid=invalid):
                self.assertEqual(check(shell, invalid)[0]["festivals"][0], row)
        self.assertEqual(check("<main><h1>Festival Exemple 2026</h1></main>",
                               rendered)[0]["festivals"][0], row)
        other = dict(row, slug="festival-exemple-autre", startDate="2027-07-01",
                     endDate="2027-07-02")
        self.assertEqual(check(shell, rendered, doc(row, other))[0], doc(row, other))

    def test_current_access_plan_proves_postal_town_not_exact_pin(self):
        from grossesondes_existing_official_updates import current_official_access_city
        site = "https://festival-exemple.fr/"
        access_url = site + "plan-du-site/"
        row = festival("festival-exemple-2027", site, dates=("2027-06-25", "2027-06-26"))
        row["name"] = "Festival Exemple 2027"
        home = ('<main><h1>Festival Exemple</h1><p>25 &amp; 26 juin 2027</p>'
                '<a href="/plan-du-site/">Plan du site</a></main>')
        access = ('<main><h2>Le Festival Exemple se déroule sur l’esplanade du centre à Ville-Test.</h2>'
                  '<p>3 rue des Musiques, 08123 Ville-Test</p>'
                  '<p>Le plan officiel du Festival Exemple pour la 13ème édition (2027) est en cours de finalisation.</p>'
                  '<footer><p>75000 Paris</p></footer></main>')
        self.assertEqual(current_official_access_city(home, access, row, DAY),
                         ("Ville-Test", "08123"))
        for invalid in (access.replace("édition (2027)", "édition (2026)"),
                        access.replace("08123 Ville-Test", "08123 Autreville"),
                        access.replace("<h2>Le Festival", "<h2 hidden>Le Festival"),
                        access.replace("se déroule", "a eu lieu")):
            self.assertIsNone(current_official_access_city(home, invalid, row, DAY))
        self.assertIsNone(current_official_access_city(
            home.replace("25 &amp; 26", "26 &amp; 27"), access, row, DAY))
        signed = doc(row)
        def admin(city, department):
            return {"city": city, "lat": 49.0, "lon": 4.0,
                    "codeInsee": "08123", "geoSource": "https://geo.api.gouv.fr/communes?nom=Ville-Test"}
        output, report = apply_independently_verified_updates(
            signed, signed, DAY, limit=1, tick=0,
            fetch={site: home, access_url: access}.__getitem__, commune_resolver=admin)
        updated = output["festivals"][0]
        self.assertEqual(updated["city"], "Ville-Test")
        self.assertEqual(updated["geoPrecision"], "commune")
        self.assertIn(access_url, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        def wrong_admin(city, department):
            return dict(admin(city, department), codeInsee="75101")
        unchanged, _ = apply_independently_verified_updates(
            signed, signed, DAY, limit=1, tick=0,
            fetch={site: home, access_url: access}.__getitem__, commune_resolver=wrong_admin)
        self.assertIsNone(unchanged["festivals"][0]["lat"])

    def test_official_access_links_are_publisher_research_not_ocr_targets(self):
        site = "https://festival-exemple.fr/"
        html = ('<main><a href="/festival-plan-du-site/">Plan du site</a>'
                '<a href="/programmation/">Programme</a>'
                '<a href="https://external.example/acces">Accès</a>'
                '<a href="/2026/acces">Ancienne édition</a>'
                '<a hidden href="/fake/acces">Accès masqué</a></main>')
        self.assertEqual(linked_pages(site, page(html)), [site + "programmation/"])
        self.assertEqual(linked_pages(site, page(html), prefer_programme=True),
                         [site + "programmation/", site + "festival-plan-du-site/"])

    def test_visible_programme_links_survive_hidden_void_and_nested_markup(self):
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        root = ('<main><img aria-hidden="true" src="decoration.png">'
                '<div hidden="hidden"><div>Hidden</div>'
                '<a href="/hidden/lineup">Hidden roster</a></div>'
                '<span style="visibility:hidden"><a href="/secret/lineup">'
                'Invisible</a></span>'
                '<h1>Festival Exemple 2027</h1><p>17 au 20 juin 2027</p>'
                '<a href="/en/lineup"><img hidden src="icon.png">Line up</a></main>')
        parsed = page(root)
        self.assertEqual(linked_pages(site, parsed), [url])
        self.assertTrue(any(b["text"] == "Festival Exemple 2027"
                            for b in parsed.blocks))
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row["name"] = "Festival Exemple"
        row.pop("lineup")
        row["bands"] = None
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<p>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</p>'
                '<a href="/en/artist/alpha-band">Alpha Band</a>'
                '<a href="/en/artist/beta-band">Beta Band</a></main>')
        original = doc(row)
        updated, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch={site: root, url: grid}.__getitem__,
            commune_resolver=lambda *_: None)
        self.assertEqual(updated["festivals"][0]["lineup"], ["Alpha Band", "Beta Band"])
        diagnostic = report["official_edition_diagnostics"][0]
        self.assertEqual(diagnostic["linked_pages_selected"], [url])
        self.assertEqual(diagnostic["linked_fetch_errors"], [])
        self.assertEqual(diagnostic["linked_pages_fetched"], 1)

    def test_programme_route_priority_and_fetch_failure_are_auditable(self):
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        root = ('<main><h1>Festival Exemple 2027</h1><p>17 au 20 juin 2027</p>'
                + ''.join('<a href="/news/annonce-%d">Annonce</a>' % i for i in range(8))
                + '<a href="/en/lineup">Line up</a></main>')
        self.assertNotEqual(linked_pages(site, page(root))[0], url)
        self.assertEqual(linked_pages(site, page(root), prefer_programme=True)[0], url)
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row["name"] = "Festival Exemple"
        def fetch(address):
            if address == site:
                return root
            raise TimeoutError("untrusted response details")
        original = doc(row)
        updated, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=fetch,
            commune_resolver=lambda *_: None)
        diagnostic = report["official_edition_diagnostics"][0]
        self.assertEqual(diagnostic["linked_pages_selected"][0], url)
        self.assertEqual(diagnostic["linked_fetch_errors"][0],
                         {"url": url, "error": "TimeoutError"})
        self.assertEqual(diagnostic["linked_pages_fetched"], 0)
        self.assertEqual(updated["festivals"][0], row)

    def test_no_rogue_host_or_old_edition_proof(self):
        a = page(HOME)
        self.assertEqual(linked_pages(MOZHELL, a), [ARTICLE])
        # Production homepage has a relative "fr/news" href from /fr/;
        # never request its broken /fr/fr/news variant.
        relative_locale = page(HOME.replace('href="/fr/', 'href="fr/'))
        self.assertEqual(linked_pages(MOZHELL, relative_locale), [ARTICLE])
        row = festival("mozhell-open-air", MOZHELL)
        old = NEWS.replace("MozHell en 2027", "MozHell en 2026")
        got, report = apply_independently_verified_updates(
            doc(row), doc(row), DAY, limit=1, tick=0,
            fetch=lambda u: HOME if u == MOZHELL else old)
        self.assertEqual(report["accepted"], [])
        self.assertEqual(got["festivals"][0], row)
        forbidden = (
            "<main><p>Festival 2027.</p>"
            "<script>groupes annoncés : Unfounded Band</script>"
            "<p style='display:none'>Groupe Z, Groupe W, Groupe U</p>"
            "</main>")
        self.assertEqual(listed_artists(page(forbidden).relevant()), [])
        self.assertEqual(advertised_passes(page(forbidden).relevant()), {})

    def test_untrusted_stale_new_site_and_unsupported_fields_never_accepted(self):
        a = festival("new", MOZHELL)
        b = deepcopy(a)
        b["lineup"] = ["Ultra Vomit"]
        b["bands"] = 1
        b["auditSources"] += [ARTICLE]
        self.assertTrue(_verified_official_update_delta(a, b))
        for key, value in (("venue", "Invented"), ("lat", 48.0),
                           ("startDate", "2027-07-01"),
                           ("showOnMap", True), ("status", "Annulé")):
            with self.subTest(field=key):
                changed = deepcopy(b)
                changed[key] = value
                self.assertFalse(_verified_official_update_delta(a, changed))
        changed = deepcopy(b)
        changed["auditSources"].append("https://untrusted.example/article")
        self.assertFalse(_verified_official_update_delta(a, changed))

    def test_signed_baseline_and_newer_published_editions_retain_guard(self):
        from grossesondes_cloud_sync import safe_target
        baseline_row = festival("festival-foudre-2027", MOZHELL,
                                lineup=["Known Band"])
        # Cloud signed-head guards require a realistic published catalogue
        # cardinality, even in isolated unit regressions.
        foundation = [{"slug": f"stable-base-{i}", "name": f"Base {i}"}
                      for i in range(90)]
        before = doc(*foundation, baseline_row)
        previous = doc(*foundation, baseline_row)
        previous["festivals"][-1]["lineup"] += ["Previously Approved"]
        previous["festivals"][-1]["bands"] = 2
        next_calendar = deepcopy(previous)
        next_calendar["festivals"][-1]["lineup"] += ["New Official Band"]
        next_calendar["festivals"][-1]["bands"] = 3
        next_calendar["festivals"][-1]["lastVerified"] = DAY
        next_calendar["festivals"][-1]["auditSources"] += [ARTICLE]
        from grossesondes_preview import require
        with self.assertRaises(Exception):
            safe_target(before, next_calendar, previous)
        self.assertTrue(safe_target(
            before, next_calendar, previous,
            verified_official_updates=frozenset({"festival-foudre-2027"})))
        # The same append-only proof is eligible for editions inserted after
        # the legacy baseline, without granting a private patch authority.
        empty = doc(*foundation)
        self.assertTrue(safe_target(
            empty, next_calendar, previous,
            verified_official_updates=frozenset({"festival-foudre-2027"})))
        altered = deepcopy(next_calendar)
        altered["festivals"][-1]["venue"] = "Unverified venue"
        with self.assertRaises(Exception):
            safe_target(before, altered, previous,
                        verified_official_updates=frozenset({"festival-foudre-2027"}))

    def test_ticket_only_signed_update_without_roster_is_safe(self):
        row = festival("festival-2027", MOZHELL)
        del row["lineup"]
        row["bands"] = None
        updated = deepcopy(row)
        updated["price"] = "Pass 3 jours : 129,90 € — billetterie officielle ouverte"
        updated["auditSources"] += [ARTICLE]
        updated["lastVerified"] = DAY
        self.assertTrue(_verified_official_update_delta(row, updated))
        altered = deepcopy(updated)
        altered["status"] = "Annulé"
        self.assertFalse(_verified_official_update_delta(row, altered))

    def test_cloud_rotation_ignores_nonpublisher_ci_runs(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/grossesondes-cloud-sync.yml").read_text(
            encoding="utf-8")
        publisher = (root / "scripts/grossesondes_cloud_sync.py").read_text(
            encoding="utf-8")
        # CI-only PR runs increment github.run_number without scanning sites:
        # the publisher must instead follow deterministic daily time slots.
        self.assertNotIn("GROSSES_ONDES_OFFICIAL_UPDATE_RUN:", workflow)
        self.assertIn("today.toordinal() * 2 +", publisher)
        self.assertIn("official_update_tick=rotation_tick", publisher)
        self.assertIn("official_update_limit=official_update_scan_limit(", publisher)
        self.assertNotIn("GROSSES_ONDES_OFFICIAL_UPDATE_RUN: ${{ inputs.",
                         workflow)

    def test_browser_roots_outside_raw_batch_are_checked_in_same_cycle(self):
        signed = doc(festival("mozhell-open-air", MOZHELL),
                     festival("other-festival", "https://other-festival.example.fr/"))
        ticks = [t for t in range(2)
                 if signed_rotation(signed, DAY, limit=1, tick=t)[0][0] != MOZHELL]
        self.assertEqual(len(ticks), 1)
        tick = ticks[0]
        base = signed_rotation(signed, DAY, limit=1, tick=tick)
        rotation = signed_rotation(
            signed, DAY, limit=1, tick=tick,
            browser_sites=(MOZHELL, ARTICLE, "https://unsigned.example.fr/"))
        self.assertEqual(rotation[0], base[0])
        self.assertEqual([url for url, _ in rotation], [base[0][0], MOZHELL])
        def fetch(url):
            if url == ARTICLE:
                return NEWS
            raise OSError("HTTP unavailable")
        def browser(url):
            if url == MOZHELL:
                return HOME
            raise OSError("No isolated proof")
        out, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=fetch, limit=1, tick=tick,
            browser_fetch=browser, browser_sites=(MOZHELL, ARTICLE))
        self.assertEqual(report["checked_official_hosts"], 2)
        self.assertEqual(report["browser_roots_checked"], 1)
        self.assertEqual(report["browser_recoveries"], 1)
        self.assertEqual(out["festivals"][0]["bands"], 3)

    def test_browser_extra_budget_and_deduplication_are_bounded(self):
        signed = doc(*[festival(f"festival-{i}", f"https://watch-{i}.example.fr/")
                       for i in range(70)])
        raw = signed_rotation(signed, DAY, limit=48, tick=0)
        urls = [r["officialSite"] for r in signed["festivals"]]
        combined = signed_rotation(
            signed, DAY, limit=48, tick=0, browser_sites=tuple(urls + urls))
        self.assertEqual(combined[:48], raw)
        self.assertEqual(len(combined), 56)
        self.assertEqual(len({url for url, _ in combined}), 56)
        bounded = signed_rotation(
            signed, DAY, limit=60, tick=0, browser_sites=tuple(urls))
        self.assertEqual(len(bounded), 60)

    def test_push_catches_up_all_47_signed_hosts_without_changing_daily_rotation(self):
        from grossesondes_cloud_sync import official_update_scan_limit
        self.assertEqual(official_update_scan_limit("push"), 48)
        for event in ("schedule", "workflow_run", "workflow_dispatch", "pull_request", ""):
            self.assertEqual(official_update_scan_limit(event), 24)
        rows = [festival(f"host-{i}", f"https://signed-catchup-{i}.fr/")
                for i in range(47)]
        published = doc(*rows)
        # A push run must catch up a previously unvisited host immediately.
        all_sites = signed_rotation(
            published, DAY, limit=official_update_scan_limit("push"), tick=0)
        self.assertEqual(len(all_sites), 47)
        # Normal Paris half-day slots remain exhaustive; only the unused tail
        # slot wraps to the beginning.
        morning = signed_rotation(published, DAY, limit=24, tick=0)
        evening = signed_rotation(published, DAY, limit=24, tick=1)
        self.assertEqual(len(morning), 24)
        self.assertEqual(len(evening), 24)
        self.assertEqual(len({x[0] for x in evening}), 24)
        self.assertEqual(len(set(x[0] for x in morning) & set(x[0] for x in evening)), 1)
        self.assertEqual(set(x[0] for x in all_sites),
                         {x[0] for x in morning + evening})

    def test_push_tail_batch_wraps_to_full_signed_budget(self):
        from grossesondes_cloud_sync import official_update_scan_limit
        limit = official_update_scan_limit("push")
        self.assertEqual(limit, 48)
        # In production a 48-host catch-up scanned only one site when the
        # signed pool had 49 hosts and the Paris tick selected the final
        # partial batch. It must still check the full bounded budget.
        for count in (49, 53, 59, 95):
            with self.subTest(count=count):
                rows = [festival(
                    f"festival-{i:03d}",
                    f"https://official-wrap-{i:03d}.example.fr/")
                    for i in range(count)]
                signed = doc(*rows)
                first = signed_rotation(signed, DAY, limit=limit, tick=0)
                tail = signed_rotation(signed, DAY, limit=limit, tick=1)
                first_urls = [url for url, _ in first]
                tail_urls = [url for url, _ in tail]
                self.assertEqual(len(first_urls), limit)
                self.assertEqual(len(tail_urls), limit)
                self.assertEqual(len(set(tail_urls)), limit)
                self.assertEqual(set(first_urls + tail_urls),
                                 {r["officialSite"] for r in rows})
                self.assertTrue(all(
                    len(signed_rotation(signed, DAY, limit=24, tick=t)) <= 24
                    for t in range(4)))

    def test_twenty_four_hosts_cover_signed_festival_rotation_in_three_runs(self):
        # A realistic nationwide pool of 53 independent first-party sites
        # must be completely visited in <= 3 successful cloud passes.
        rows = [festival(str(i), f"https://signed{i}.example.fr/")
                for i in range(53)]
        signed = doc(*rows)
        seen = [url for tick in range(3)
                for url, _ in signed_rotation(signed, DAY, limit=24, tick=tick)]
        self.assertEqual(len(seen), 72)
        self.assertEqual(len(set(seen)), 53)
        for tick in range(3):
            batch = [u for u, _ in signed_rotation(signed, DAY, limit=24, tick=tick)]
            self.assertEqual(len(batch), 24)
            self.assertEqual(len(set(batch)), 24)

    def test_ordinary_tail_uses_budget_without_starvation(self):
        for count in (1, 23, 24, 25, 47, 48, 49, 53, 72, 73, 121):
            with self.subTest(count=count):
                rows = [festival(f"festival-{i:03d}",
                                 f"https://ordinary-{i:03d}.example.fr/")
                        for i in range(count)]
                published = doc(*rows)
                slots = (count + 23) // 24
                # Any consecutive complete rotation covers all signed
                # sources even when it starts at the final partial slice.
                seen = set()
                for tick in range(slots - 1, 2 * slots - 1):
                    batch = [url for url, _ in signed_rotation(
                        published, DAY, limit=24, tick=tick)]
                    self.assertEqual(len(batch), min(count, 24))
                    self.assertEqual(len(set(batch)), len(batch))
                    seen.update(batch)
                self.assertEqual(seen, {r["officialSite"] for r in rows})

    def test_fresh_official_dates_clean_only_stale_historical_notes(self):
        from grossesondes_existing_official_updates import clean_obsolete_date_notes
        site = "https://www.fertoismetalfest.com/"
        row = festival(
            "fertois-metal-fest-2027", site,
            dates=("2027-08-27", "2027-08-29"))
        row["name"] = "Fertois Metal Fest 2027"
        row["notes"] = (
            "10e anniversaire : événement officiel annoncé le vendredi 27 août 2027. "
            "La date de fin n'étant pas établie, conserver startDate/endDate vides "
            "et le statut Dates à venir. Pas de période continue inventée. "
            "| Audit carte 22/10 : site officiel chemin des Deux Rivières, "
            "point sur chemin ; aucune date de fin inventée.")
        page_html = (
            "<html><head><title>Accueil | Fertois Metal Fest</title></head>"
            "<body><main><img alt='EDITION 2027 FERTOIS METAL FEST LOGO.png'>"
            "<heading>VENDREDI 27 SAMEDI 28 DIMANCHE 29 AOÛT 2027"
            "</heading></main></body></html>")
        before = doc(row)
        after, report = apply_independently_verified_updates(
            before, before, DAY, fetch=lambda _: page_html, limit=1, tick=0)
        entry = after["festivals"][0]
        self.assertEqual(report["accepted"], ["fertois-metal-fest-2027"])
        self.assertNotIn("date de fin n'étant pas établie", entry["notes"])
        self.assertNotIn("Dates à venir", entry["notes"])
        self.assertNotIn("période continue inventée", entry["notes"])
        self.assertNotIn("date de fin inventée", entry["notes"])
        self.assertIn("10e anniversaire", entry["notes"])
        self.assertIn("site officiel chemin des Deux Rivières", entry["notes"])
        self.assertEqual(entry["startDate"], row["startDate"])
        self.assertEqual(entry["endDate"], row["endDate"])
        self.assertEqual(entry["notes"], clean_obsolete_date_notes(row["notes"]))
        self.assertTrue(_verified_official_update_delta(row, entry))

    def test_cleanup_never_rewrites_unrelated_verified_notes(self):
        from grossesondes_existing_official_updates import clean_obsolete_date_notes
        untouched = (
            "Billetterie officielle : Pass 4 jours à 239 € ; "
            "Pass 1 jour à 82 € (hors frais). "
            "| Site de Kerampuilh, Carhaix-Plouguer. "
            "L'édition 2027 est datée et confirmée.")
        self.assertEqual(clean_obsolete_date_notes(untouched), untouched)
        # This is especially important for actual published archives, where
        # semicolon spacing must never masquer a source-backed field change.
        obsolete = (
            "L'édition 2027 est annoncée. Date de fin inconnue. "
            "Site officiel ; tarifs bientôt publiés.")
        cleaned = clean_obsolete_date_notes(obsolete)
        self.assertNotIn("Date de fin inconnue", cleaned)
        self.assertIn("tarifs bientôt publiés", cleaned)

    def test_notes_cleanup_requires_same_official_range_and_no_forgery(self):
        from grossesondes_existing_official_updates import clean_obsolete_date_notes
        site = "https://www.fertoismetalfest.com/"
        row = festival(
            "fertois-metal-fest-2027", site,
            dates=("2027-08-27", "2027-08-29"))
        row["name"] = "Fertois Metal Fest 2027"
        row["notes"] = "La date de fin reste inconnue. Adresse officielle maintenue."
        signed = doc(row)
        no_dates = "<main><h1>Fertois Metal Fest 2027</h1></main>"
        after, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=lambda _: no_dates, limit=1, tick=0)
        self.assertEqual(after["festivals"][0], row)
        self.assertEqual(report["accepted"], [])
        forged = deepcopy(row)
        forged["notes"] = "Texte non vérifié imposé par une proposition privée"
        self.assertFalse(_verified_official_update_delta(row, forged))
        with_proof_but_no_date = deepcopy(row)
        with_proof_but_no_date["notes"] = clean_obsolete_date_notes(row["notes"])
        self.assertTrue(_verified_official_update_delta(
            row, with_proof_but_no_date))
        # The deterministic delta guard is NOT a substitute for fresh proof:
        # only apply_independently_verified_updates may add the slug.

    def test_rotation_covers_all_sites_without_closed_roster(self):
        rows = [festival(str(i), f"https://official{i}.example.fr/")
                for i in range(80)]
        signed = doc(*rows)
        got = [u for tick in range(10)
               for u, _ in signed_rotation(signed, DAY, limit=8, tick=tick)]
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual(len(set(got)), 80)
        older = deepcopy(rows[0])
        older["startDate"] = "2026-11-10"
        self.assertNotIn(older["officialSite"], [
            u for u, _ in signed_rotation(doc(older), DAY, limit=8, tick=0)])
        external = deepcopy(rows[1])
        external["officialSite"] = "https://www.helloasso.com/events/whatever"
        self.assertEqual(signed_rotation(doc(external), DAY), [])




class MunicipalVenueCityTests(unittest.TestCase):
    def setUp(self):
        from grossesondes_openagenda_linked_edition import MUNICIPAL_PUBLIC_CONFIDENCE
        self.site = "https://www.example.fr/evenement/rock-fest/"
        self.venue = "https://www.example.fr/culture/salle/"
        self.row = festival("fictional-rock-fest-2026", self.site,
                            dates=("2026-11-28", "2026-11-28"))
        self.row.update(name="Fictional Rock Fest 2026", source=self.site,
                        sourceConfidence=MUNICIPAL_PUBLIC_CONFIDENCE)
        self.html = (
            "<html><head><title>Fictional Rock Fest #3 - Ville-Test, "
            "site officiel de la Mairie</title></head><body>"
            '<nav><a href="/culture/salle/">Salle des Musiques</a></nav>'
            "<main><h2>Fictional Rock Fest #3</h2>"
            "<h3>28 novembre 2026</h3>"
            "<p>Troisième édition du festival métal au Salle des Musiques.</p>"
            "</main></body></html>")
        self.venue_html = ("<main><p>12 rue des Lilas<br>12345 Ville-Test</p>"
                           "<h1>Salle des Musiques</h1><p>Concerts.</p></main>")

    def prove(self, html=None, venue=None, reproof=True, row=None):
        from grossesondes_existing_official_updates import signed_municipal_venue_city
        calls = []
        def fetch(url):
            calls.append(url)
            return {self.venue: self.venue_html if venue is None else venue}[url]
        def check(city, title, day, fetch):
            self.assertEqual(city, "Ville-Test")
            return (self.site, ("2026-11-28", "2026-11-28")) if reproof else None
        result = signed_municipal_venue_city(
            self.html if html is None else html, self.row if row is None else row,
            DAY, fetch, municipal_prover=check)
        return result, calls

    def test_named_municipal_venue_postal_city_and_fresh_origin(self):
        claim, calls = self.prove()
        self.assertEqual(claim, {"slug": self.row["slug"], "city": "Ville-Test",
                                 "source": self.site, "venue_source": self.venue,
                                 "venue_name": "Salle des Musiques"})
        self.assertEqual(calls, [self.venue])

    def test_signed_commune_gains_only_proved_venue_and_reconciles_note(self):
        from unittest.mock import patch
        from grossesondes_openagenda_linked_edition import MUNICIPAL_PUBLIC_NOTES
        row = dict(self.row, venue=None, city="Ville-Test",
                   geoPrecision="commune", showOnMap=True, lat=48.0, lon=2.0,
                   geoVerification={"proofMode": "current-edition-commune-direct-official.v1",
                                    "markerMeaning": "centre_indicatif_de_commune"},
                   notes=MUNICIPAL_PUBLIC_NOTES)
        signed = doc(row)
        with patch("grossesondes_existing_official_updates._reprove_signed_municipal_origin",
                   return_value=True):
            output, report = apply_independently_verified_updates(
                signed, signed, DAY,
                fetch=lambda u: {self.site: self.html, self.venue: self.venue_html}[u],
                limit=1, tick=0)
        updated = output["festivals"][0]
        self.assertEqual(updated["venue"], "Salle des Musiques")
        self.assertEqual(updated["lat"], row["lat"])
        self.assertEqual(updated["lon"], row["lon"])
        self.assertIn("centre de la commune", updated["notes"])
        self.assertIn(self.venue, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertFalse(_verified_official_update_delta(
            dict(row, venue="Existing venue"), updated))
        self.assertFalse(_verified_official_update_delta(
            row, dict(updated, notes="Unrelated claim")))
        self.assertFalse(_verified_official_update_delta(
            row, dict(updated, auditSources=[self.site])))

    def test_cms_repeats_identical_municipal_title_suffix(self):
        repeated = self.html.replace(
            "site officiel de la Mairie</title>",
            "site officiel de la Mairie     Ville-Test, site officiel de la Mairie</title>")
        self.assertIsNotNone(self.prove(html=repeated)[0])
        self.assertIsNone(self.prove(html=repeated.replace(
            "     Ville-Test,", "     Autre-Ville,"))[0])

    def test_municipal_title_is_not_event_location(self):
        self.assertIsNone(self.prove(html=self.html.replace(
            "au Salle des Musiques", "en tournée"))[0])

    def test_wrong_venue_heading_and_postal_city_rejected(self):
        self.assertIsNone(self.prove(venue=self.venue_html.replace(
            "Salle des Musiques", "Autre Salle"))[0])
        self.assertIsNone(self.prove(venue=self.venue_html.replace(
            "12345 Ville-Test", "12345 Autre-Ville"))[0])

    def test_cross_host_and_failed_independent_attribution_rejected(self):
        self.assertIsNone(self.prove(html=self.html.replace(
            'href="/culture/salle/"', 'href="https://outside.example/salle/"'))[0])
        self.assertIsNone(self.prove(reproof=False)[0])

    def test_footer_address_and_hidden_link_are_not_location_evidence(self):
        self.assertIsNone(self.prove(venue=(
            "<main><h1>Salle des Musiques</h1><p>Concerts.</p></main>"
            "<footer>12 rue des Lilas 12345 Ville-Test</footer>"))[0])
        self.assertIsNone(self.prove(html=self.html.replace(
            '<nav><a href=', '<nav style="visibility: hidden"><a href='))[0])
        self.assertIsNone(self.prove(html=self.html.replace(
            '<nav><a href=', '<nav hidden><a href='))[0])

    def test_two_distinct_named_venues_are_not_resolved_arbitrarily(self):
        html = self.html.replace(
            "</nav>", '<a href="/culture/autre/">Autre Salle</a></nav>').replace(
            "au Salle des Musiques.", "au Salle des Musiques et a Autre Salle.")
        result, calls = self.prove(html=html)
        self.assertIsNone(result)
        self.assertEqual(calls, [])

    def test_hidden_void_element_does_not_poison_following_visible_menu(self):
        html = self.html.replace("<nav>", (
            '<div hidden><input/><br/><div>hidden</div></div><nav>'))
        self.assertIsNotNone(self.prove(html=html)[0])

    def test_signed_origin_recheck_does_not_depend_on_current_agenda_index(self):
        from unittest.mock import patch
        from grossesondes_existing_official_updates import _reprove_signed_municipal_origin
        mod = "national_municipal_source_research"
        with patch(mod + ".verified_commune", return_value={
                "city": "Ville-Test", "codeInsee": "12345"}), \
             patch(mod + ".fetch_dila_records", return_value={}), \
             patch(mod + ".verified_mairie_site", return_value="https://www.example.fr/"):
            self.assertTrue(_reprove_signed_municipal_origin("Ville-Test", self.site))
            self.assertFalse(_reprove_signed_municipal_origin(
                "Ville-Test", "https://different.example.fr/event/"))

    def test_unsigned_and_cancelled_event_not_location_authority(self):
        self.assertIsNone(self.prove(row=dict(self.row, sourceConfidence="unknown"))[0])
        self.assertIsNone(self.prove(html=self.html.replace(
            "Troisième édition", "Événement annulé. Troisième édition"))[0])


if __name__ == "__main__":
    unittest.main()


class LinkedArtistGridTests(unittest.TestCase):
    def test_sitemap_fallback_publishes_only_exact_current_artist_grid(self):
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=None)
        row.pop("lineup")
        root = "<main><h1>Festival Exemple</h1></main>"
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                '<a href="/artist/alpha">Alpha</a><a href="/artist/beta">Beta</a>'
                '<p>Pass 4 jours 100 €</p></main>')
        sitemap = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                   '<url><loc>' + url + '</loc></url>'
                   '<url><loc>https://other.fr/lineup</loc></url></urlset>').encode()
        original = doc(row)
        calls = []
        def reader(address):
            calls.append(address)
            return sitemap
        out, report = apply_independently_verified_updates(original, original, DAY,
            tick=0, fetch={site: root, url: grid}.__getitem__,
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        updated = out["festivals"][0]
        self.assertEqual(calls, [site + "sitemap.xml"])
        self.assertEqual(updated["lineup"], ["Alpha", "Beta"])
        self.assertIsNone(updated["price"])
        self.assertIn(url, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(row, updated))
        self.assertEqual(report["sitemap_checks"][0]["rosters_qualified"], 1)
        zero_row = dict(row, bands=0, lineup=[])
        zero_doc = doc(zero_row)
        out, report = apply_independently_verified_updates(zero_doc, zero_doc, DAY,
            tick=0, fetch={site: root, url: grid}.__getitem__,
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        self.assertEqual(out["festivals"][0]["bands"], 2)
        self.assertEqual(out["festivals"][0]["lineup"], ["Alpha", "Beta"])
        self.assertTrue(_verified_official_update_delta(zero_row, out["festivals"][0]))
        self.assertEqual(report["sitemap_checks"][0]["rosters_qualified"], 1)
        for bad in (grid.replace("Festival Exemple 2027", "Festival Exemple 2026"),
                    grid.replace("Sunday 20 June", "Sunday 27 June")):
            out, report = apply_independently_verified_updates(original, original, DAY,
                tick=0, fetch={site: root, url: bad}.__getitem__,
                sitemap_reader=reader, commune_resolver=lambda *_: None)
            self.assertIsNone(out["festivals"][0]["bands"])
            self.assertEqual(report["sitemap_checks"][0]["rosters_qualified"], 0)

    def test_sitemap_after_bounded_oversized_root_recovery_only(self):
        from dns_pinned_https import OfficialHTMLSizeError, OfficialHTTPStatusError
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=None)
        row.pop("lineup")
        root = "<main>Loading</main>"
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                '<a href="/artist/alpha">Alpha</a><a href="/artist/beta">Beta</a></main>')
        sitemap = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                   '<url><loc>' + url + '</loc></url></urlset>').encode()
        original = doc(row)
        for error, eligible in ((OfficialHTMLSizeError("too large"), True),
                                (OfficialHTTPStatusError(403), False),
                                (OfficialHTTPStatusError(429), False),
                                (ValueError("unsafe DNS"), False)):
            with self.subTest(error=error):
                calls = []
                def fetch(address):
                    if address == site:
                        raise error
                    return grid
                def reader(address):
                    calls.append(address)
                    return sitemap
                out, report = apply_independently_verified_updates(
                    original, original, DAY, tick=0, fetch=fetch,
                    browser_fetch=lambda _: root, browser_sites=(site,),
                    sitemap_reader=reader, commune_resolver=lambda *_: None)
                self.assertEqual(calls, [site + "sitemap.xml"] if eligible else [])
                self.assertEqual(out["festivals"][0]["bands"], 2 if eligible else None)
                if eligible:
                    self.assertEqual(report["official_edition_diagnostics"][0]["raw_root_outcome"],
                                     "OfficialHTMLSizeError")
                    self.assertEqual(report["sitemap_checks"][0]["rosters_qualified"], 1)

    def test_sitemap_budget_reserves_rotating_browser_lane_without_more_requests(self):
        sites = ["https://festival-" + name + ".fr/" for name in ("alpha", "beta", "gamma", "delta")]
        rows = [festival("festival-" + str(i), site) for i, site in enumerate(sites)]
        original = doc(*rows)
        # Two raw candidates precede two browser candidates in the first
        # signed rotation; the old shared counter starved the browser lane.
        order = [url for url, _ in signed_rotation(original, DAY, limit=8, tick=0)]
        browser_sites = tuple(order[2:])
        seen = {"raw": set(), "browser": set()}
        for tick in range(8):
            calls = []
            def reader(url):
                calls.append(url)
                return b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
            result, report = apply_independently_verified_updates(original, original, DAY,
                tick=tick, limit=8, fetch=lambda _: "<main>Site officiel</main>",
                browser_sites=browser_sites, browser_fetch=lambda _: "<main>Site officiel</main>",
                sitemap_reader=reader, commune_resolver=lambda *_: None)
            self.assertEqual(len(calls), 2)
            self.assertEqual(result, original)
            self.assertEqual({row["budget_lane"] for row in report["sitemap_checks"]}, {"raw", "browser"})
            for row in report["sitemap_checks"]:
                seen[row["budget_lane"]].add(row["official_site"])
        self.assertEqual(seen["browser"], set(browser_sites))
        self.assertEqual(seen["raw"], set(order[:2]))
        # Without browser candidates the two slots remain available to raw sites.
        calls.clear()
        _, report = apply_independently_verified_updates(original, original, DAY,
            tick=0, limit=8, fetch=lambda _: "<main>Site officiel</main>",
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual({row["budget_lane"] for row in report["sitemap_checks"]}, {"shared"})

    def test_sitemap_alternate_pass_prioritizes_linkless_rendered_root(self):
        from dns_pinned_https import OfficialHTMLSizeError
        sites = ["https://festival-" + name + ".fr/" for name in ("alpha", "beta", "gamma", "delta")]
        original = doc(*(festival("festival-" + str(i), site)
                         for i, site in enumerate(sites)))
        order = [url for url, _ in signed_rotation(original, DAY, limit=8,
                                                   tick=1, rotate_within_batch=True)]
        browser_sites = (order[0], order[2])
        ordinary, linkless = browser_sites
        visits = []
        def fetch(url):
            if url == linkless:
                raise OfficialHTMLSizeError("bounded raw response")
            return "<main>Site officiel</main>"
        def browser(url):
            visits.append(url)
            return ("<main>Loading</main>" if url == linkless else
                    '<main><a href="/mentions-legales">Mentions légales</a></main>')
        def reader(url):
            return b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
        out, report = apply_independently_verified_updates(
            original, original, DAY, tick=1, limit=8, fetch=fetch,
            browser_sites=browser_sites, browser_fetch=browser,
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        self.assertEqual(out, original)
        self.assertEqual(report["sitemap_linkless_priority"], [linkless])
        self.assertEqual(len(report["sitemap_checks"]), 2)
        self.assertEqual([x["official_site"] for x in report["sitemap_checks"]
                          if x["budget_lane"] == "browser"], [linkless])
        self.assertEqual([x for x in report["checked_official_sources"]
                          if x not in browser_sites],
                         [x for x in order if x not in browser_sites])
        self.assertEqual(visits.count(linkless), 1)
        _, normal = apply_independently_verified_updates(
            original, original, DAY, tick=0, limit=8, fetch=fetch,
            browser_sites=browser_sites, browser_fetch=browser,
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        self.assertEqual(normal["sitemap_linkless_priority"], [])
        self.assertEqual(len(normal["sitemap_checks"]), 2)

    def test_oversized_linkless_declared_sitemap_qualifies_only_exact_grid(self):
        from dns_pinned_https import OfficialHTMLSizeError
        site = "https://festival-exemple.fr/"
        other = "https://festival-autre.fr/"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=None)
        row.pop("lineup")
        original = doc(row, festival("festival-autre", other))
        route = site + "en/lineup"
        declared = site + "public-pages.xml"
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                '<a href="/artist/alpha">Alpha</a><a href="/artist/beta">Beta</a>'
                '<p>Pass 4 jours 100 €</p></main>')
        xml = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
               '<url><loc>' + route + '</loc></url></urlset>').encode()
        for html, expected in ((grid, 2), (grid.replace("2027", "2026"), None)):
            calls = []
            def fetch(url):
                if url == site:
                    raise OfficialHTMLSizeError("bounded raw response")
                return html if url == route else "<main>Site officiel</main>"
            def reader(url):
                calls.append(url)
                if url == site + "robots.txt":
                    return ("Sitemap: " + declared).encode()
                if url == declared:
                    return xml
                return b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
            out, report = apply_independently_verified_updates(
                original, original, DAY, tick=3, limit=8, fetch=fetch,
                browser_sites=(site,), browser_fetch=lambda _: "<main>Loading</main>",
                sitemap_reader=reader, commune_resolver=lambda *_: None)
            self.assertEqual(out["festivals"][0]["bands"], expected)
            self.assertIsNone(out["festivals"][0]["price"])
            self.assertEqual(len(calls), 3)
            self.assertEqual(set(calls), {other + "sitemap.xml", site + "robots.txt", declared})
            self.assertEqual(len(report["sitemap_checks"]), 2)
            diagnostic = next(x for x in report["sitemap_checks"] if x["official_site"] == site)
            self.assertEqual(diagnostic["discovery"]["outcome"], "DECLARED_ROUTES_FOUND")
            self.assertEqual(diagnostic["rosters_qualified"], int(expected is not None))
            if expected:
                self.assertTrue(_verified_official_update_delta(row, out["festivals"][0]))

    def test_signed_audit_navigation_after_robots_without_sitemap(self):
        from dns_pinned_https import OfficialHTMLSizeError, OfficialHTTPStatusError
        from grossesondes_existing_official_updates import signed_audit_navigation
        site = "https://festival-exemple.fr/"
        other = "https://festival-autre.fr/"
        audit = site + "infos-pratiques"
        route = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=None,
                   auditSources=[site, audit, "https://external.fr/infos",
                                 site + "2026/news", site + "a/../news",
                                 site + "info?token=secret", site + "%69nfo"])
        row.pop("lineup")
        original = doc(row, festival("festival-autre", other))
        self.assertEqual(signed_audit_navigation(site, [row], 1), audit)
        self.assertIsNone(signed_audit_navigation(site, [dict(row, bands=2)], 1))
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                '<a href="/artist/alpha">Alpha</a><a href="/artist/beta">Beta</a>'
                '<p>Pass 4 jours 100 €</p></main>')
        for html, expected, outcome in (
                (grid, 2, "AUDIT_ROUTES_FOUND"),
                (grid.replace("2027", "2026"), None, "AUDIT_ROUTES_FOUND"),
                (None, None, "AUDIT_RATE_LIMITED")):
            calls, xml_calls = [], []
            def fetch(url):
                calls.append(url)
                if url == site:
                    raise OfficialHTMLSizeError("bounded root")
                if url == audit:
                    if html is None:
                        raise OfficialHTTPStatusError(429)
                    return '<main><a href="/en/lineup">Programme</a><a href="https://external.fr/lineup">Other</a><p>Pass 4 jours 42 €</p></main>'
                if url == route:
                    return html
                return "<main>Site officiel</main>"
            def reader(url):
                xml_calls.append(url)
                if url == site + "robots.txt":
                    return b"User-agent: *\nDisallow:"
                return b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
            out, report = apply_independently_verified_updates(
                original, original, DAY, tick=3, limit=8, fetch=fetch,
                browser_sites=(site,), browser_fetch=lambda _: "<main>Loading</main>",
                sitemap_reader=reader, commune_resolver=lambda *_: None)
            self.assertEqual(out["festivals"][0]["bands"], expected)
            self.assertIsNone(out["festivals"][0]["price"])
            self.assertEqual(calls.count(audit), 1)
            self.assertEqual(calls.count(route), int(html is not None))
            self.assertNotIn("https://external.fr/lineup", calls)
            self.assertEqual(set(xml_calls), {other + "sitemap.xml", site + "robots.txt"})
            diagnostic = next(x for x in report["sitemap_checks"] if x["official_site"] == site)
            self.assertEqual(diagnostic["discovery"]["audit_outcome"], outcome)
            self.assertEqual(diagnostic["discovery"]["robots_reads"] +
                             diagnostic["discovery"]["xml_reads"] +
                             diagnostic["discovery"]["audit_reads"], 2)
            self.assertEqual(diagnostic["rosters_qualified"], int(expected is not None))

    def test_oversized_historical_programme_uses_only_live_reproved_browser_link(self):
        from dns_pinned_https import OfficialHTMLSizeError, OfficialHTTPStatusError
        site = "https://festival-exemple.fr/"
        other = "https://festival-autre.fr/"
        audit = site + "infos-pratiques"
        route = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=None, auditSources=[site, audit])
        row.pop("lineup")
        original = doc(row, festival("festival-autre", other))
        grid = ('<script>' + 'x' * 700_000 + '</script>'
                '<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                '<a href="/artist/alpha">Alpha</a><a href="/artist/beta">Beta</a>'
                '<p>Pass 4 jours 100 €</p></main>')
        for mode, expected in (("size", 2), ("wrong_year", None),
                               ("unlinked", None), ("rate_limit", None),
                               ("network", None), ("missing_artifact", None)):
            reads = []
            def fetch(url):
                if url == site:
                    raise OfficialHTMLSizeError("bounded root")
                if url == audit:
                    return ('<main>Navigation absente</main>' if mode == "unlinked"
                            else '<main><a href="/en/lineup">Programme</a></main>')
                if url == route:
                    if mode == "rate_limit":
                        raise OfficialHTTPStatusError(429)
                    if mode == "network":
                        raise OSError("network")
                    raise OfficialHTMLSizeError("bounded programme")
                return "<main>Site officiel</main>"
            def browser(url):
                reads.append(url)
                if url == site:
                    return "<main>Loading</main>"
                self.assertEqual(url, route)
                if mode == "missing_artifact":
                    raise OSError("No isolated proof")
                return grid.replace("2027", "2026") if mode == "wrong_year" else grid
            def reader(url):
                if url == site + "robots.txt":
                    return b"User-agent: *\nDisallow:"
                return b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
            out, report = apply_independently_verified_updates(
                original, original, DAY, tick=3, limit=8, fetch=fetch,
                browser_sites=(site,), browser_fetch=browser, sitemap_reader=reader,
                commune_resolver=lambda *_: None)
            self.assertEqual(out["festivals"][0]["bands"], expected, mode)
            self.assertIsNone(out["festivals"][0]["price"])
            self.assertEqual(route in reads,
                             mode in ("size", "wrong_year", "missing_artifact"), mode)
            if expected:
                self.assertEqual(out["festivals"][0]["lineup"], ["Alpha", "Beta"])
                diagnostic = next(x for x in report["sitemap_checks"] if x["official_site"] == site)
                self.assertEqual(diagnostic["programme_browser_recoveries"], 1)
                self.assertEqual(diagnostic["rosters_qualified"], 1)

    def test_eligible_audit_passes_rotate_even_number_and_report_fetch_failure(self):
        from dns_pinned_https import OfficialHTMLSizeError, OfficialHTTPStatusError
        site = "https://festival-exemple.fr/"
        other = "https://festival-autre.fr/"
        audits = [site + "infos", site + "visite"]
        route = site + "en/lineup"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=None, auditSources=[site] + audits)
        row.pop("lineup")
        original = doc(row, festival("festival-autre", other))
        for tick, audit, error, expected in (
                (3, audits[0], OfficialHTMLSizeError("private text"), "OfficialHTMLSizeError"),
                (7, audits[1], OfficialHTTPStatusError(429), "HTTP_429"),
                (11, audits[0], OSError("private text"), "OSError")):
            calls = []
            def fetch(url):
                calls.append(url)
                if url == site:
                    raise OfficialHTMLSizeError("bounded root")
                if url in audits:
                    self.assertEqual(url, audit)
                    return '<main><a href="/en/lineup">Programme</a><a href="/fr/lineup">Programme</a></main>'
                if url in (route, site + "fr/lineup"):
                    raise error
                return "<main>Site officiel</main>"
            def reader(url):
                if url == site + "robots.txt":
                    return b"User-agent: *\nDisallow:"
                return b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
            def browser(url):
                if url == site:
                    return "<main>Loading</main>"
                raise OSError("No isolated programme proof")
            out, report = apply_independently_verified_updates(
                original, original, DAY, tick=tick, limit=8, fetch=fetch,
                browser_sites=(site,), browser_fetch=browser,
                sitemap_reader=reader, commune_resolver=lambda *_: None)
            self.assertEqual(out, original)
            self.assertEqual([url for url in calls if url in audits], [audit])
            diagnostic = next(x for x in report["sitemap_checks"] if x["official_site"] == site)
            self.assertEqual(diagnostic["discovery"]["audit_outcome"], "AUDIT_ROUTES_FOUND")
            self.assertEqual(diagnostic["programme_fetch_errors"],
                             [expected] if expected == "HTTP_429" else [expected, expected])
            self.assertEqual(diagnostic["pages_fetched"], 0)
            self.assertEqual(diagnostic["rosters_qualified"], 0)
            if expected == "HTTP_429":
                self.assertNotIn(site + "fr/lineup", calls)

    def test_signed_direct_ticket_review_only_shares_existing_vendor_budget(self):
        from grossesondes_existing_official_updates import (
            signed_direct_ticket_targets, review_signed_direct_ticket)
        from dns_pinned_https import OfficialHTTPStatusError
        site = "https://www.helloasso.com/associations/association-exemple/evenements/festival-exemple"
        row = festival("festival-exemple-2026", site, dates=("2026-12-18", "2026-12-19"))
        row.update(name="Festival Exemple", source=site,
                   organizer="Association Exemple", city="Clermont-Ferrand / Royat")
        html = ('<main><h1>Festival Exemple</h1><h2>Association Exemple</h2>'
                '<p>Du 18 au 19 décembre 2026 à Clermont-Ferrand et Royat. 2 groupes.</p>'
                '<h2>Line-up</h2><h5>Alpha (Death metal)</h5><h5>Beta (Punk)</h5>'
                '<h5 hidden>Fake (Rock)</h5><h2>Partenaires</h2><h5>Sponsor (Rock)</h5></main>')
        original = doc(row)
        self.assertEqual(signed_direct_ticket_targets(original, DAY), [(site, row)])
        self.assertEqual(signed_direct_ticket_targets(doc(dict(row, source=None)), DAY), [])
        self.assertEqual(signed_direct_ticket_targets(doc(dict(row, auditSources=[])), DAY), [])
        self.assertEqual(signed_direct_ticket_targets(doc(dict(row, lineup=["Alpha"])), DAY), [])
        self.assertEqual(signed_direct_ticket_targets(doc(dict(row, startDate="2027-12-18",
                                                              endDate="2027-12-19")), DAY), [])
        self.assertEqual(review_signed_direct_ticket(html, row, DAY),
                         ("DIRECT_TICKET_EXACT_COUNT_REVIEW_ONLY", 2, 2))
        for invalid in (html.replace("2026", "2025"), html.replace("Royat", "Paris"),
                        html.replace("Association Exemple", "Autre association"),
                        html.replace("Festival Exemple", "Autre festival")):
            self.assertEqual(review_signed_direct_ticket(invalid, row, DAY)[0],
                             "DIRECT_TICKET_UNPROVEN")
        self.assertEqual(review_signed_direct_ticket(html.replace("2 groupes", "3 groupes"), row, DAY),
                         ("DIRECT_TICKET_CARD_COUNT_MISMATCH", 3, 2))
        for tick, limited in ((2, False), (3, False), (4, True)):
            calls = []
            def fetch(url):
                calls.append(url)
                if limited:
                    raise OfficialHTTPStatusError(429)
                return html
            out, report = apply_independently_verified_updates(
                original, original, DAY, tick=tick, limit=8, fetch=fetch,
                commune_resolver=lambda *_: None)
            self.assertEqual(out, original)
            self.assertEqual(calls, [site] if tick % 2 == 0 else [])
            findings = report["signed_direct_ticket_review"]
            if tick % 2 == 0:
                self.assertEqual(findings[0]["outcome"], "DIRECT_TICKET_RATE_LIMITED" if limited
                                 else "DIRECT_TICKET_EXACT_COUNT_REVIEW_ONLY")
                self.assertFalse(findings[0]["publication_authorized"])
                self.assertEqual(report["rechecked_pages"], 1)
            else:
                self.assertEqual(findings, [])

    def test_ticket_roster_review_only_exact_identity_count_and_links(self):
        from grossesondes_existing_official_updates import (
            ticket_roster_review_target, review_ticket_roster)
        site = "https://festival-exemple.fr/"
        vendor = "https://shotgun.live/fr/festivals/festival-exemple"
        row = festival("festival-exemple-2027", site, dates=("2027-02-06", "2027-02-07"))
        row.update(name="Festival Exemple 2027", city="Montreuil")
        intro = ('<main><h1>Festival Exemple</h1>'
                 '<p>Les 6 &amp; 7 février 2027 à Montreuil, 2 groupes internationaux.</p>')
        root = intro + '<a href="' + vendor + '">Billetterie</a></main>'
        cards = (intro + '<h2>Lineup</h2>'
                 '<a href="/fr/artists/alpha">Alpha</a>'
                 '<a href="/fr/artists/shv-arz">SHV/ARZ</a></main>')
        self.assertEqual(ticket_roster_review_target(root, row, DAY), (vendor, 2))
        self.assertEqual(review_ticket_roster(cards, vendor, row, DAY, 2),
                         ("EXACT_CARD_COUNT_REVIEW_ONLY", 2))
        for bad in (root.replace("2027", "2026"), root.replace("Montreuil", "Paris"),
                    root.replace("Billetterie", "Sponsor"),
                    root.replace("festival-exemple\">", "autre-festival\">"),
                    root.replace("href=", "hidden href=")):
            self.assertIsNone(ticket_roster_review_target(bad, row, DAY))
        self.assertEqual(review_ticket_roster(cards.replace("2 groupes", "3 groupes"),
                         vendor, row, DAY, 2), ("VENDOR_COUNT_CONFLICT", 0))
        self.assertEqual(review_ticket_roster(cards.replace("SHV/ARZ", "Other"),
                         vendor, row, DAY, 2), ("VENDOR_CARD_COUNT_MISMATCH", 1))
        self.assertEqual(review_ticket_roster(cards.replace("2027", "2026"),
                         vendor, row, DAY, 2), ("VENDOR_EDITION_UNPROVEN", 0))
        original = doc(row)
        calls = []
        def fetch(url):
            calls.append(url)
            return {site: root, vendor: cards}[url]
        result, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=fetch, commune_resolver=lambda *_: None)
        self.assertEqual(result, original)
        self.assertEqual(calls.count(vendor), 1)
        self.assertEqual(report["ticket_roster_review"], [
            {"slug": row["slug"], "expected": 2, "cards": 2,
             "outcome": "EXACT_CARD_COUNT_REVIEW_ONLY", "publication_authorized": False}])

    def test_sitemap_fallback_when_only_access_link_is_selected(self):
        site = "https://festival-exemple.fr/"
        url = site + "en/lineup"
        access = site + "infos-pratiques"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row.update(name="Festival Exemple", bands=0, lineup=[])
        root = ('<main><h1>Festival Exemple</h1>'
                '<a href="/infos-pratiques">Infos pratiques</a></main>')
        grid = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                '<a href="/artist/alpha">Alpha</a><a href="/artist/beta">Beta</a></main>')
        sitemap = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                   '<url><loc>' + url + '</loc></url></urlset>').encode()
        original = doc(row)
        calls = []
        def reader(address):
            calls.append(address)
            return sitemap
        out, report = apply_independently_verified_updates(original, original, DAY,
            tick=0, fetch={site: root, access: "<main>Accès</main>", url: grid}.__getitem__,
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        self.assertEqual(calls, [site + "sitemap.xml"])
        self.assertEqual(out["festivals"][0]["lineup"], ["Alpha", "Beta"])
        self.assertEqual(report["sitemap_checks"][0]["rosters_qualified"], 1)
        calls.clear()
        root = root.replace("</main>", '<a href="/en/lineup">Line-up</a></main>')
        out, report = apply_independently_verified_updates(original, original, DAY,
            tick=0, fetch={site: root, access: "<main>Accès</main>", url: grid}.__getitem__,
            sitemap_reader=reader, commune_resolver=lambda *_: None)
        self.assertEqual(calls, [])
        self.assertEqual(report["sitemap_checks"], [])

    def test_same_route_dated_profiles_from_official_grid(self):
        from grossesondes_existing_official_updates import linked_artist_grid
        site = "https://festival-exemple.fr/"
        url = site + "line-up"
        row = dict(festival("festival-exemple-2027", site, dates=("2027-06-04", "2027-06-06")),
                   name="Festival Exemple 2027", source=site, status="Confirmé",
                   notes="Tarif inconnu. Aucun artiste 2027 confirmé sur les sources consultées. Lieu vérifié.")
        root = '<main><h1>Festival Exemple 2027</h1><p>4 au 6 juin 2027</p><a href="/line-up">Line-up</a></main>'
        # Structure observed on the Heavy Week-End programme, 22 December.
        groups = [("Vendredi 4", "Amon Amarth"), ("Samedi 5", "Blue Medusa"),
                  ("Dimanche 6", "Ugly Kid Joe")]
        cards = "".join(f'<a href="/line-up/{n.lower().replace(" ", "-")}"><div><div>{d}</div>'
                        f'<h3>{n}</h3></div></a>' for d, n in groups)
        html = ('<main><h1>Line-up</h1><p>Vendredi 4 juin Samedi 5 juin Dimanche 6 juin</p>'
                + cards + '<p>Playlist officielle Festival Exemple 2027</p></main>')
        names = [name for _, name in groups]
        signed = doc(row)
        result, _ = apply_independently_verified_updates(
            signed, signed, DAY, tick=0, fetch={site: root, url: html}.__getitem__,
            commune_resolver=lambda *_: None)
        new = result["festivals"][0]
        self.assertEqual(new["lineup"], names)
        self.assertEqual(new["bands"], 3)
        self.assertEqual(new["notes"], "Tarif inconnu. 3 artistes nommément confirmés dans la programmation publiée. Lieu vérifié.")
        self.assertTrue(_verified_official_update_delta(row, new))
        self.assertFalse(_verified_official_update_delta(row, dict(new, notes="Complet")))
        for bad in (html.replace("2027", "2026"), html.replace("4 juin", "3 juin"),
                    html.replace("Line-up", "Line-up annulé"), html.replace("/line-up/", "/archives/")):
            self.assertEqual(linked_artist_grid(url, bad, row, DAY), [])
        for bad in (html.replace("amon-amarth", "other"), html.replace("Vendredi 4<", "Samedi 4<"),
                    html.replace('href="/line-up/amon', 'hidden href="/line-up/amon'),
                    html.replace('/line-up/amon', 'https://other.example/line-up/amon')):
            self.assertEqual(linked_artist_grid(url, bad, row, DAY), names[1:])

    def test_current_edition_artist_grid_without_fixed_roster_limit(self):
        from grossesondes_existing_official_updates import linked_artist_grid
        site = "https://festival-exemple.fr/"
        row = festival("festival-exemple-2027", site, dates=("2027-06-17", "2027-06-20"))
        row["name"] = "Festival Exemple"
        row.pop("lineup")
        row["bands"] = None
        url = site + "en/lineup"
        names = ["Artist %d" % i for i in range(1, 101)]
        cards = "".join('<a href="/en/artist/artist-%d">Artist %d</a>' % (i, i)
                        for i in range(1, 101))
        html = ('<main><h1>Festival Exemple 2027</h1><h2>Line-Up</h2>'
                '<div>Thursday 17 June Friday 18 June Saturday 19 June Sunday 20 June</div>'
                + cards +
                '<a href="/en/artist/very-special-guest">VERY SPECIAL GUEST</a>'
                '<a href="/en/artist/not-the-name">Misleading</a>'
                '<a href="https://other.fr/artist/fake">Fake</a>'
                '<aside><a href="/en/artist/partner">Partner</a></aside>'
                '<a hidden href="/en/artist/hidden">Hidden</a>'
                '<a href="/en/artist/artist-1">Artist 1</a></main>')
        self.assertEqual(linked_artist_grid(url, html, row, DAY), names)
        root = ('<main><h1>Festival Exemple 2027</h1><p>17 au 20 juin 2027</p>'
                '<a href="/en/lineup">Line up</a></main>')
        original = doc(row)
        updated, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch={site: root, url: html}.__getitem__,
            commune_resolver=lambda *_: None)
        new = updated["festivals"][0]
        self.assertEqual(new["lineup"], names)
        self.assertEqual(new["bands"], 100)
        self.assertTrue(_verified_official_update_delta(row, new))
        for altered in (
            html.replace("Festival Exemple 2027", "Festival Exemple 2026"),
            html.replace("Sunday 20 June", "Sunday 27 June"),
            html.replace("Thursday 17 June", "Friday 17 June"),
            html.replace("Friday 18 June", ""),
            html.replace("Festival Exemple 2027", "Autre Festival 2027"),
            html.replace("<h2>Line-Up</h2>", "<h2>Line-Up annulé</h2>"),
        ):
            self.assertEqual(linked_artist_grid(url, altered, row, DAY), [])
        self.assertEqual(linked_artist_grid("https://other.fr/en/lineup", html, row, DAY), [])
        self.assertEqual(linked_artist_grid(site + "en/archives", html, row, DAY), [])


class DailyProgrammeTests(unittest.TestCase):
    def test_first_day_ordinal_opening_proves_current_year(self):
        from grossesondes_existing_official_updates import daily_programme_artists, page
        row = festival("festival-exemple-2026", "https://festival-exemple.fr/",
                       dates=("2026-12-01", "2026-12-03"))
        row["name"] = "Festival Exemple 2026"
        html = ("<html><head><title>Festival Exemple</title></head><body><main>"
                "<h1>† mardi 1er décembre †</h1>"
                "<p>EXPOSITIONS : Vernissage le 1er décembre 2026 18h00 | GALERIE A</p>"
                "<h1>† mercredi 2 décembre †</h1>"
                "<p>CONCERTS : Alpha † Beta | SALLE A</p>"
                "<h1>† jeudi 3 décembre †</h1>"
                "<p>CONCERTS : Third Act † Fourth Act | SALLE B</p>"
                "</main></body></html>")
        self.assertEqual(daily_programme_artists(page(html), html, row, "2026-11-27"),
                         ["Alpha", "Beta", "Third Act", "Fourth Act"])
        stale = html.replace("1er décembre 2026", "1er décembre 2025")
        self.assertEqual(daily_programme_artists(page(stale), stale, row, "2026-11-27"), [])


    def test_complete_current_daily_programme_excludes_non_music_and_venue(self):
        from grossesondes_existing_official_updates import daily_programme_artists, page
        site = "https://festival-exemple.fr/"
        row = festival("festival-exemple-2027", site, dates=("2027-08-13", "2027-08-15"))
        row["name"] = "Festival Exemple 2027"
        html = ("<html><head><title>Festival Exemple | Musiques</title></head><body><main>"
                "<h2>Programme 2027</h2><h1>† vendredi 13 août †</h1>"
                "<p>EXPOSITION : Peintre | GALERIE</p>"
                "<h1>† samedi 14 août †</h1><p>CONCERTS : Alpha † New Artist | SALLE DU REX</p>"
                "<h1>† dimanche 15 août †</h1><p>CONCERTS : Third Act • Fourth Act | SALLE B</p>"
                "<p>CINEMA : Film | SALLE C</p></main></body></html>")
        expected = ["Alpha", "New Artist", "Third Act", "Fourth Act"]
        self.assertEqual(daily_programme_artists(page(html), html, row, DAY), expected)
        original = doc(row)
        new, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=lambda _: html,
            commune_resolver=lambda *_: None)
        self.assertEqual(new["festivals"][0]["lineup"], expected)
        self.assertTrue(_verified_official_update_delta(row, new["festivals"][0]))
        dated_opening = html.replace("Programme 2027", "Programme").replace(
            "EXPOSITION : Peintre", "EXPOSITION : Vernissage le 13 août 2027")
        self.assertEqual(daily_programme_artists(page(dated_opening), dated_opening, row, DAY), expected)
        no_year = dated_opening.replace("13 août 2027", "13 août")
        self.assertEqual(daily_programme_artists(page(no_year), no_year, row, DAY), [])
        for altered in (
            html.replace("Programme 2027", "Programme 2026"),
            html.replace("dimanche 15", "lundi 15"),
            html.replace("dimanche 15 août", "dimanche 22 août"),
            html.replace("Festival Exemple |", "Autre Festival |"),
            html.replace("<h1>† dimanche 15 août †</h1>", ""),
            html.replace("EXPOSITION", "CONCERT ANNULÉ"),
        ):
            self.assertEqual(daily_programme_artists(page(altered), altered, row, DAY), [])


class FreshPosterPublisherTests(unittest.TestCase):
    def setUp(self):
        self.site = "https://festival-exemple.fr/"
        self.row = festival("festival-exemple-2027", self.site,
                            dates=("2027-08-13", "2027-08-15"))
        self.row["name"] = "Festival Exemple 2027"
        self.image = self.site + "exemple-2027.jpg"
        self.home = ("<main><h1>Festival Exemple 2027</h1>"
                     "<p>Festival Exemple du 13 au 15 août 2027</p>"
                     '<img src="/exemple-2027.jpg"></main>')
        self.reading = self.make_reading("Artistes : Alpha, New Artist", "Pass 3J : 75 €")

    def make_reading(self, *extra):
        words = []
        for y, line in enumerate(("FESTIVAL EXEMPLE", "13 au 15 août 2027", *extra)):
            x = 20
            for token in line.split():
                width = len(token) * 10
                words.append({"text": token, "confidence": 98,
                              "box": [x, y * 40, width, 25], "review_only": True})
                x += width + 8
        return {"status": "review_only", "review_only": True,
                "sha256": "a" * 64, "words": words}

    def run_update(self, *, html=None, rendered=None, reader=None):
        from unittest.mock import Mock
        reader = reader or Mock(return_value=self.reading)
        original = doc(self.row)
        result, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=lambda _: html if html is not None else self.home,
            browser_fetch=(lambda _: rendered) if rendered else None,
            browser_sites=(self.site,) if rendered else (),
            poster_reader=reader, commune_resolver=lambda *_: None)
        return original["festivals"][0], result["festivals"][0], report, reader

    def test_external_poster_strict_fallback_keeps_official_audit_origin(self):
        from unittest.mock import Mock
        url = "https://cdn.public.fr/exemple-2027.jpg"
        html = self.home.replace("/exemple-2027.jpg", url)
        original = doc(self.row)
        reader = Mock(return_value=self.reading)
        external = Mock(return_value=self.reading)
        out, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=lambda _: html,
            poster_reader=reader, external_poster_reader=external,
            commune_resolver=lambda *_: None)
        reader.assert_not_called()
        external.assert_called_once_with(url)
        new = out["festivals"][0]
        self.assertEqual(new["lineup"], ["Alpha", "New Artist"])
        self.assertEqual(new["price"], "Tarifs annoncés — Pass 3 jours : 75 €")
        self.assertIn(self.site, new["auditSources"])
        self.assertNotIn(url, new["auditSources"])
        self.assertTrue(_verified_official_update_delta(self.row, new))
        self.assertEqual(report["fresh_external_poster_proofs"][0]["image_url"], url)
        self.assertEqual(report["fresh_external_poster_proofs"][0]["sha256"], "a" * 64)
        self.assertEqual(report["fresh_poster_images_read"], 1)

    def test_external_fallback_rejects_ambiguous_or_wrong_origin(self):
        from unittest.mock import Mock
        from grossesondes_existing_official_updates import independently_read_posters
        url = "https://cdn.public.fr/exemple-2027.jpg"
        html = self.home.replace("/exemple-2027.jpg", url)
        neutral = "<main><h1>Infos pratiques</h1><img src='" + url + "'></main>"
        root = self.home.replace('<img src="/exemple-2027.jpg">',
                                 '<a href="/programmation/">Programmation</a>')
        for home, links in (
            (html.replace("13 au 15", "14 au 16"), []),
            (html.replace("</main>", '<img src="https://cdn.other.fr/exemple-2027.jpg"></main>'), []),
            (root, [(self.site + "programmation/", neutral)]),
            (root, [(self.site + "programmation/", html.replace("2027", "2026"))]),
            (root, [("https://other.fr/programmation/", html)]),
        ):
            external = Mock(return_value=self.reading)
            self.assertEqual(independently_read_posters(
                self.site, self.row, home, None, Mock(), [2],
                linked_html=links, external_reader=external), ([], None, []))
            external.assert_not_called()

    def test_external_fallback_requires_fresh_matching_ocr_and_shared_budget(self):
        from unittest.mock import Mock
        from grossesondes_existing_official_updates import independently_read_posters
        url = "https://cdn.public.fr/exemple-2027.jpg"
        html = self.home.replace("/exemple-2027.jpg", url)
        for reading in (dict(self.reading, sha256=None), dict(self.reading, words=[]),
                        {"status": "rate_limited"}):
            external = Mock(return_value=reading)
            blocked = set()
            budget = [2]
            self.assertEqual(independently_read_posters(
                self.site, self.row, html, None, Mock(), budget,
                rate_limited_hosts=blocked, external_reader=external), ([], None, []))
            self.assertEqual(budget, [1])
            if reading.get("status") == "rate_limited":
                self.assertIn("cdn.public.fr", blocked)
        external = Mock(return_value=self.reading)
        self.assertEqual(independently_read_posters(
            self.site, self.row, html, None, Mock(), [0], external_reader=external),
            ([], None, []))
        external.assert_not_called()

    def test_poster_budget_priority_rotates_without_changing_signed_batch(self):
        rows = [festival("festival-%d" % i, "https://festival-%d.fr/" % i)
                for i in range(12)]
        signed = doc(*rows)
        for limit in (4, 8, 24):
            from math import ceil
            batches = ceil(len(rows) / limit)
            for slot in range(batches):
                first = signed_rotation(signed, DAY, limit=limit, tick=slot)
                priorities = []
                for cycle in range(len(first)):
                    tick = slot + cycle * batches
                    ordinary = signed_rotation(signed, DAY, limit=limit, tick=tick)
                    rotated = signed_rotation(
                        signed, DAY, limit=limit, tick=tick, rotate_within_batch=True)
                    self.assertEqual({u for u, _ in ordinary}, {u for u, _ in rotated})
                    self.assertEqual(rotated, signed_rotation(
                        signed, DAY, limit=limit, tick=tick, rotate_within_batch=True))
                    priorities.append(rotated[0][0])
                self.assertEqual(set(priorities), {u for u, _ in first})
        # A fully covered catch-up run still changes its first origin.
        self.assertNotEqual(
            signed_rotation(signed, DAY, limit=48, tick=0, rotate_within_batch=True)[0][0],
            signed_rotation(signed, DAY, limit=48, tick=1, rotate_within_batch=True)[0][0])

    def test_fresh_current_poster_proves_additive_roster_and_announced_price(self):
        old, new, report, reader = self.run_update()
        reader.assert_called_once_with(self.site, self.image, cache={})
        self.assertEqual(new["lineup"], ["Alpha", "New Artist"])
        self.assertEqual(new["bands"], 2)
        self.assertEqual(new["price"], "Tarifs annoncés — Pass 3 jours : 75 €")
        self.assertNotIn("ouverte", new["price"])
        self.assertIn(self.image, new["auditSources"])
        self.assertTrue(_verified_official_update_delta(old, new))
        self.assertEqual(report["fresh_poster_images_read"], 1)

    def test_first_verified_lineup_initializes_unknown_legacy_fields(self):
        for legacy in (None, [], ["Existing Artist"]):
            with self.subTest(legacy=legacy):
                self.row["bands"] = None
                if legacy is None:
                    self.row.pop("lineup", None)
                else:
                    self.row["lineup"] = legacy
                old, new, report, _ = self.run_update()
                expected = (legacy or []) + ["Alpha", "New Artist"]
                self.assertEqual(new["lineup"], expected)
                self.assertEqual(new["bands"], len(expected))
                self.assertTrue(_verified_official_update_delta(old, new))
                wrong = dict(new, bands=len(expected) + 1)
                self.assertFalse(_verified_official_update_delta(old, wrong))
                if legacy:
                    self.assertFalse(_verified_official_update_delta(
                        old, dict(new, lineup=["Alpha"], bands=1)))
        self.row["lineup"] = []
        self.row["bands"] = 8
        old, new, report, _ = self.run_update()
        self.assertEqual(new["lineup"], [])
        self.assertEqual(new["bands"], 8)
        self.assertFalse(_verified_official_update_delta(
            old, dict(new, lineup=["Alpha"], bands=1)))

    def test_rendered_candidate_rechecked_and_existing_price_preserved(self):
        self.row["price"] = "Ancien tarif"
        old, new, report, reader = self.run_update(
            html="<main>Loading</main>", rendered=self.home)
        reader.assert_called_once_with(self.site, self.image, cache={})
        self.assertEqual(new["lineup"], ["Alpha", "New Artist"])
        self.assertEqual(new["price"], "Ancien tarif")
        self.assertTrue(_verified_official_update_delta(old, new))

    def test_wrong_edition_external_image_and_missing_digest_cannot_publish(self):
        from unittest.mock import Mock
        for html in (self.home.replace("13 au 15", "20 au 22"),
                     self.home.replace("/exemple-2027.jpg", "https://external.example/exemple-2027.jpg")):
            old, new, report, reader = self.run_update(html=html)
            reader.assert_not_called()
            self.assertEqual(new["lineup"], [])
            self.assertIsNone(new["price"])
        reading = dict(self.reading, sha256=None)
        old, new, report, _ = self.run_update(reader=Mock(return_value=reading))
        self.assertEqual(new["lineup"], [])
        self.assertIsNone(new["price"])

    def test_429_stops_same_host_and_never_uses_private_cache(self):
        from unittest.mock import Mock
        reader = Mock(return_value={"status": "rate_limited"})
        html = self.home.replace("</main>", '<img src="/poster-2027.jpg"></main>')
        old, new, report, _ = self.run_update(html=html, reader=reader)
        reader.assert_called_once()
        self.assertEqual(new["lineup"], [])
        self.assertIsNone(new["price"])

    def test_poster_on_official_linked_programme_page(self):
        from unittest.mock import Mock
        programme = self.site + "programmation/"
        root = self.home.replace('<img src="/exemple-2027.jpg">',
                                 '<a href="/programmation/">Programmation</a>')
        linked = self.home.replace('/exemple-2027.jpg', 'exemple-2027.jpg')
        pages = {self.site: root, programme: linked}
        reader = Mock(return_value=self.reading)
        original = doc(self.row)
        result, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=pages.__getitem__,
            poster_reader=reader, commune_resolver=lambda *_: None)
        reader.assert_called_once_with(self.site, programme + "exemple-2027.jpg", cache={})
        new = result["festivals"][0]
        self.assertEqual(new["lineup"], ["Alpha", "New Artist"])
        self.assertEqual(new["price"], "Tarifs annoncés — Pass 3 jours : 75 €")
        self.assertTrue(_verified_official_update_delta(original["festivals"][0], new))
        self.assertEqual(report["fresh_poster_images_read"], 1)

    def test_unlinked_or_wrong_edition_poster_page_cannot_publish(self):
        from unittest.mock import Mock
        from grossesondes_existing_official_updates import independently_read_posters
        programme = self.site + "programmation/"
        root = self.home.replace('<img src="/exemple-2027.jpg">', '')
        linked_root = root.replace("</main>",
                                   '<a href="/programmation/">Programmation</a></main>')
        for home, url, html in (
            (root, programme, self.home),
            (linked_root, "https://other.fr/programmation/", self.home),
            (linked_root, programme, self.home.replace("13 au 15", "20 au 22")),
        ):
            reader = Mock(return_value=self.reading)
            self.assertEqual(independently_read_posters(
                self.site, self.row, home, None, reader, [2],
                linked_html=[(url, html)]), ([], None, []))
            reader.assert_not_called()

    def test_429_after_valid_poster_discards_partial_proof(self):
        from unittest.mock import Mock
        from grossesondes_existing_official_updates import independently_read_posters
        from dns_pinned_https import OfficialHTTPStatusError
        html = self.home.replace("</main>", '<img src="/poster-2027.jpg"></main>')
        for limited in ({"status": "rate_limited"}, OfficialHTTPStatusError(429)):
            reader = Mock(side_effect=[self.reading, limited])
            blocked = set()
            self.assertEqual(independently_read_posters(
                self.site, self.row, html, None, reader, [2],
                rate_limited_hosts=blocked), ([], None, []))
            self.assertEqual(blocked, {self.site})
            reader.reset_mock()
            self.assertEqual(independently_read_posters(
                self.site, self.row, self.home, None, reader, [2],
                rate_limited_hosts=blocked), ([], None, []))
            reader.assert_not_called()

    def test_rate_limited_root_not_recovered_through_browser(self):
        from unittest.mock import Mock
        from dns_pinned_https import OfficialHTTPStatusError
        original = doc(self.row)
        fetch = Mock(side_effect=OfficialHTTPStatusError(429))
        browser = Mock(return_value=self.home)
        reader = Mock(return_value=self.reading)
        result, report = apply_independently_verified_updates(
            original, original, DAY, tick=0, fetch=fetch, browser_fetch=browser,
            poster_reader=reader, commune_resolver=lambda *_: None)
        fetch.assert_called_once()
        browser.assert_not_called()
        reader.assert_not_called()
        self.assertEqual(result, original)

    def test_conflicting_poster_rosters_and_prices_not_promoted(self):
        from unittest.mock import Mock
        reader = Mock(side_effect=[self.reading, self.make_reading("Artistes : Beta", "Pass 3J : 85 €")])
        html = self.home.replace("</main>", '<img src="/poster-2027.jpg"></main>')
        old, new, report, _ = self.run_update(html=html, reader=reader)
        self.assertEqual(reader.call_count, 2)
        self.assertEqual(new["lineup"], [])
        self.assertIsNone(new["price"])


class CountedLinkedTicketRosterTests(unittest.TestCase):
    SITE = "https://festival-exemple.fr/"
    TICKET = "https://my.weezevent.com/festival-exemple"
    ROW = dict(festival("festival-exemple", SITE, lineup=["Old Band", "Second Band"]),
               name="Festival Exemple 2027 — Act I", city="Rennes",
               organizer="Association Exemple", source=TICKET,
               auditSources=[SITE, TICKET])
    HOME = ("<main><h2>Edition 2027</h2>"
            '<a href="' + TICKET + '">Tickets</a></main>')
    HTML = ("<main><h1>Festival Exemple</h1><p>Association Exemple</p>"
            "<p>Festival Exemple à Rennes les 23, 24 et 25 juillet 2027.</p>"
            "<p>4 groupes français et internationaux.<br/>"
            "Old Band / Second Band / New Band / Another Band</p></main>")

    def test_exact_signed_source_partial_roster(self):
        from grossesondes_existing_official_updates import (
            linked_signed_ticket_roster_url, counted_signed_ticket_roster)
        self.assertEqual(linked_signed_ticket_roster_url(page(self.HOME), self.ROW),
                         self.TICKET)
        self.assertEqual(counted_signed_ticket_roster(self.HTML, self.ROW, DAY),
                         ["Old Band", "Second Band", "New Band", "Another Band"])
        for bad in (
                self.HTML.replace("4 groupes", "5 groupes"),
                self.HTML.replace("Rennes", "Nantes"),
                self.HTML.replace("23, 24 et 25", "24 et 25"),
                self.HTML.replace("Association Exemple", "Autre association"),
                self.HTML.replace("Old Band /", "Unknown Band /"),
                self.HTML.replace("Another Band", "New Band"),
                self.HTML.replace("Another Band", "<span hidden>Another Band</span>"),
                self.HTML.replace("4 groupes", "Festival annulé. 4 groupes")):
            self.assertEqual(counted_signed_ticket_roster(bad, self.ROW, DAY), [])
        self.assertIsNone(linked_signed_ticket_roster_url(
            page(self.HOME.replace(self.TICKET, self.TICKET + "-other")), self.ROW))
        self.assertIsNone(linked_signed_ticket_roster_url(page(self.HOME),
            dict(self.ROW, auditSources=[self.SITE])))

    def test_real_publisher_additive_delta(self):
        original = doc(self.ROW)
        pages = {self.SITE: self.HOME, self.TICKET: self.HTML}
        updated, report = apply_independently_verified_updates(
            original, original, DAY, fetch=lambda url: pages[url], tick=1)
        row = updated["festivals"][0]
        self.assertEqual(row["lineup"], ["Old Band", "Second Band", "New Band", "Another Band"])
        self.assertEqual(row["bands"], 4)
        self.assertEqual(row["lastVerified"], DAY)
        self.assertEqual(row["startDate"], self.ROW["startDate"])
        self.assertEqual(row["lat"], self.ROW["lat"])
        self.assertIn(self.ROW["slug"], report["accepted"])


class PartialRosterPriorityTests(unittest.TestCase):
    def test_explicit_partial_metadata_and_completed_count(self):
        from grossesondes_existing_official_updates import partial_lineup_pending
        row = dict(festival("partial-fest", "https://partial.example.fr/",
                            lineup=["First Band", "Second Band"]),
                   notes="Programmation reste donc PARTIELLE. 4 groupes à terme.")
        self.assertTrue(partial_lineup_pending(row))
        self.assertFalse(partial_lineup_pending(dict(
            row, lineup=["First Band", "Second Band", "Third Band", "Fourth Band"],
            bands=4)))
        self.assertFalse(partial_lineup_pending(dict(row, notes="Édition future")))
        self.assertFalse(partial_lineup_pending(dict(row, bands=7)))
        self.assertTrue(partial_lineup_pending(dict(row, notes="Premiers noms annoncés.")))

    def test_announced_programme_subject_to_completion_is_prioritized(self):
        from grossesondes_existing_official_updates import partial_lineup_pending
        site = "https://partial.example.fr/"
        row = dict(festival("partial-fest", site,
                            lineup=["First Band", "Second Band"]),
                   notes="Artistes annoncés ; programmation susceptible d’être complétée.")
        self.assertTrue(partial_lineup_pending(row))
        self.assertFalse(partial_lineup_pending(dict(
            row, notes="Programmation susceptible d’être complétée. 2 groupes au total.")))
        self.assertFalse(partial_lineup_pending(dict(
            row, notes="Programmation complète ; billetterie susceptible d’être complétée.")))
        self.assertFalse(partial_lineup_pending(dict(
            row, notes="Programmation non susceptible d’être complétée.")))
        ordinary = [festival("ordinary-" + str(i),
                             f"https://ordinary-{i}.example.fr/") for i in range(12)]
        signed = doc(row, *ordinary)
        seen = set()
        for tick in range(4):
            urls = [url for url, _ in signed_rotation(
                signed, DAY, limit=4, tick=tick, prioritize_partial=True)]
            self.assertIn(site, urls)
            self.assertEqual(len(set(urls)), 4)
            seen.update(urls)
        self.assertEqual(seen, {r["officialSite"] for r in [row, *ordinary]})

    def test_partial_priority_is_bounded_and_ordinary_pool_remains_exhaustive(self):
        rows = [festival("ordinary-" + str(i), f"https://ordinary-{i}.example.fr/")
                for i in range(72)]
        partials = [dict(festival("partial-" + str(i),
                                  f"https://partial-{i}.example.fr/", lineup=["First Band"]),
                         notes="Programmation partielle.") for i in range(12)]
        signed = doc(*(rows + partials))
        priority_urls = {r["officialSite"] for r in partials}
        seen = set()
        for tick in range(4):
            urls = [url for url, _ in signed_rotation(
                signed, DAY, limit=24, tick=tick, prioritize_partial=True)]
            self.assertEqual(len(urls), 24)
            self.assertEqual(len(set(urls)), 24)
            self.assertEqual(len(set(urls) & priority_urls), 6)
            seen.update(urls)
        self.assertEqual(seen, {r["officialSite"] for r in rows + partials})

    def test_reserved_direct_rotation_visits_all_three_even_in_full_scans(self):
        linked = dict(CountedLinkedTicketRosterTests.ROW, notes="Programmation partielle.")
        direct = []
        for suffix in ("alpha", "beta", "gamma"):
            site = "https://www.helloasso.com/associations/fixture-prod/evenements/fixture-metal-" + suffix
            row = festival("fixture-metal-" + suffix, site, dates=("2026-12-10", "2026-12-10"),
                           lineup=["First Band", "Second Band"])
            row.update(name="Fixture Metal " + suffix, source=site, auditSources=[site],
                       city="Rennes", venue="Fixture Hall", organizer="Fixture Prod", bands=2)
            direct.append(row)
        signed = doc(linked, *direct)
        vendors = {row["source"] for row in direct} | {CountedLinkedTicketRosterTests.TICKET}
        for limit in (24, 48):
            seen = []
            for tick in (6, 12, 18):
                calls = []
                def fetch(url):
                    calls.append(url)
                    return CountedLinkedTicketRosterTests.HOME if url == linked["officialSite"] else ""
                _, report = apply_independently_verified_updates(
                    signed, signed, DAY, tick=tick, limit=limit, fetch=fetch,
                    commune_resolver=lambda *_: None)
                self.assertTrue(report["direct_ticket_reserved_lane"])
                self.assertFalse(report["partial_roster_ticket_lane"])
                self.assertEqual(len([url for url in calls if url in vendors]), 1)
                seen.append(report["signed_direct_ticket_review"][0]["slug"])
            self.assertCountEqual(seen, [row["slug"] for row in direct])
            _, report = apply_independently_verified_updates(
                signed, signed, DAY, tick=8, limit=limit, fetch=lambda url: "",
                commune_resolver=lambda *_: None)
            self.assertTrue(report["partial_roster_ticket_lane"])
            self.assertEqual(report["signed_direct_ticket_review"], [])

    def test_partial_roster_vendor_lane_reuses_existing_request(self):
        row = dict(CountedLinkedTicketRosterTests.ROW, notes="Programmation partielle.")
        signed = doc(row)
        pages = {CountedLinkedTicketRosterTests.SITE: CountedLinkedTicketRosterTests.HOME,
                 CountedLinkedTicketRosterTests.TICKET: CountedLinkedTicketRosterTests.HTML}
        called = []
        def fetch(url):
            called.append(url)
            return pages[url]
        updated, report = apply_independently_verified_updates(
            signed, signed, DAY, fetch=fetch, limit=24, tick=2)
        self.assertTrue(report["partial_roster_ticket_lane"])
        self.assertEqual(report["partial_roster_priority_hosts"], 1)
        self.assertEqual(updated["festivals"][0]["bands"], 4)
        self.assertEqual(called.count(CountedLinkedTicketRosterTests.TICKET), 1)


class OversizedRootSignedTicketRosterTests(unittest.TestCase):
    def test_signed_box_office_completes_roster_without_large_root(self):
        from dns_pinned_https import OfficialHTMLSizeError
        from grossesondes_existing_official_updates import existing_signed_partial_ticket_url
        example = CountedLinkedTicketRosterTests
        row = dict(example.ROW, notes="Programmation partielle. 4 groupes à terme.")
        signed = doc(row)
        self.assertEqual(existing_signed_partial_ticket_url(row), example.TICKET)
        # Reproduce the real vendor description: a ticket end the following
        # morning is not the event's separately stated advertised date range.
        body = example.HTML.replace("<p>Association Exemple</p>",
            "<p>Du 23 juillet 2027 10:00<br/>Au 26 juillet 2027 02:00</p>"
            "<p>Association Exemple</p>")
        for recovered in (False, True):
            with self.subTest(recovered=recovered):
                called = []
                def fetch(url):
                    called.append(url)
                    if url == example.SITE:
                        raise OfficialHTMLSizeError("bounded response")
                    self.assertEqual(url, example.TICKET)
                    return body
                def browser(url):
                    self.assertEqual(url, example.SITE)
                    return "<main><h2>Edition 2027</h2></main>"
                updated, report = apply_independently_verified_updates(
                    signed, signed, DAY, fetch=fetch, limit=48, tick=0,
                    browser_fetch=browser if recovered else None,
                    browser_sites=(example.SITE,) if recovered else ())
                new = updated["festivals"][0]
                self.assertEqual(new["bands"], 4, report)
                self.assertEqual(new["lineup"], ["Old Band", "Second Band", "New Band", "Another Band"])
                self.assertTrue(_verified_official_update_delta(row, new))
                self.assertEqual(called.count(example.TICKET), 1)
                self.assertEqual(new["auditSources"], row["auditSources"])
                self.assertEqual(new["startDate"], row["startDate"])
                self.assertEqual(new["lat"], row["lat"])

    def test_fallback_is_not_an_authority_for_unsigned_or_conflicting_sources(self):
        from dns_pinned_https import OfficialHTMLSizeError
        from grossesondes_existing_official_updates import existing_signed_partial_ticket_url
        example = CountedLinkedTicketRosterTests
        row = dict(example.ROW, notes="Programmation partielle.")
        for invalid in (
                dict(row, auditSources=[example.SITE]),
                dict(row, source=example.TICKET + "-other",
                     auditSources=[example.SITE, example.TICKET + "-other"]),
                dict(row, status="Annulé"),
                dict(row, notes="Édition future")):
            self.assertIsNone(existing_signed_partial_ticket_url(invalid))
        for error, body in (
                (OSError("unavailable"), example.HTML),
                (OfficialHTMLSizeError("bounded response"),
                 example.HTML.replace("Old Band /", "Unknown Band /")),
                (OfficialHTMLSizeError("bounded response"),
                 example.HTML.replace("Association Exemple", "Autre association"))):
            called = []
            def fetch(url):
                called.append(url)
                if url == example.SITE:
                    raise error
                return body
            signed = doc(row)
            updated, report = apply_independently_verified_updates(
                signed, signed, DAY, fetch=fetch, limit=48, tick=0)
            self.assertEqual(updated, signed)
            self.assertLessEqual(called.count(example.TICKET), 1)
            if isinstance(error, OSError):
                self.assertNotIn(example.TICKET, called)


class SignedRosterMetadataReconciliationTests(unittest.TestCase):
    def row(self):
        return dict(
            CountedLinkedTicketRosterTests.ROW,
            lineup=["Old Band", "Second Band", "New Band", "Another Band"], bands=4,
            status="Confirmé", reportedLineupUnconfirmed=["NEW BAND", "Unconfirmed Band"],
            notes=("Dates et lieu confirmés, et 2 groupes nommément listés (Old Band, Second Band). "
                   "La billetterie annonce 4 groupes à terme, la programmation reste donc PARTIELLE. "
                   "NEW BAND figure dans l’annonce du média Exemple du 15/10/2026 "
                   "mais pas dans les 2 noms listés sur la description Weezevent consultée : "
                   "contribution rapportée par source secondaire, à recouper sur un support officiel. "
                   "Pass 2 jours Early Bird 99 €. Coordonnées communales."),
            verificationStatus="Dates ; 2 artistes confirmés sur billetterie, NEW BAND rapporté par média ; tarifs à vérifier.",
            sourceConfidence="Confirmé officiellement : programmation partielle de 2 groupes. Secondaire : Exemple pour NEW BAND et tarif Early Bird.")

    def test_exact_metadata_normalization_without_new_fetch(self):
        from grossesondes_existing_official_updates import reconciled_signed_roster_metadata
        old = self.row()
        before = doc(old)
        def no_fetch(url):
            self.fail("Metadata normalization must not require network")
        updated, report = apply_independently_verified_updates(
            before, before, DAY, fetch=no_fetch, limit=0)
        new = updated["festivals"][0]
        self.assertEqual(new["reportedLineupUnconfirmed"], ["Unconfirmed Band"])
        self.assertIn("4 groupes nommément confirmés", new["notes"])
        self.assertIn("nombre annoncé de 4 groupes est atteint", new["notes"])
        self.assertNotIn("PARTIELLE", new["notes"])
        self.assertNotIn("contribution rapportée", new["notes"])
        self.assertIn("Pass 2 jours Early Bird 99 €. Coordonnées communales.", new["notes"])
        self.assertIn("4 artistes confirmés", new["verificationStatus"])
        self.assertNotIn("NEW BAND rapporté", new["verificationStatus"])
        self.assertIn("4 groupes confirmés", new["sourceConfidence"])
        self.assertIn("Exemple pour le tarif Early Bird", new["sourceConfidence"])
        self.assertEqual(new["lastVerified"], old["lastVerified"])
        self.assertEqual(new["lineup"], old["lineup"])
        self.assertEqual(new["lat"], old["lat"])
        self.assertEqual(report["signed_roster_metadata_normalized"], [old["slug"]])
        self.assertTrue(_verified_official_update_delta(old, new))
        self.assertFalse(_verified_official_update_delta(old, dict(new, price="1 €")))
        self.assertFalse(_verified_official_update_delta(old, dict(new, notes="Inventé")))
        self.assertEqual(reconciled_signed_roster_metadata(new), {})

    def test_signed_counts_catch_up_without_fetch_or_verification_change(self):
        from grossesondes_existing_official_updates import reconciled_signed_roster_metadata
        old = festival("example-festival", MOZHELL, lineup=[f"Band {i}" for i in range(12)])
        old.update(source=MOZHELL, status="Confirmé",
                   notes=("Ouverture à 10 h. 10 artistes nommément confirmés dans la "
                          "programmation publiée. Tarif 10 €."),
                   verificationStatus="Dates et lieu futur confirmés ; 10 artistes annoncés")
        before = doc(old)
        updated, report = apply_independently_verified_updates(
            before, before, DAY, fetch=lambda url: self.fail("No network"), limit=0)
        new = updated["festivals"][0]
        self.assertEqual(new, dict(old, notes=old["notes"].replace("10 artistes", "12 artistes"),
                                   verificationStatus="Dates et lieu futur confirmés ; 12 artistes annoncés"))
        self.assertTrue(_verified_official_update_delta(old, new))
        self.assertFalse(_verified_official_update_delta(old, dict(new, lastVerified=DAY)))
        self.assertEqual(report["signed_roster_metadata_normalized"], [old["slug"]])
        self.assertEqual(reconciled_signed_roster_metadata(new), {})
        for edit in (dict(bands=11), dict(lineup=["Band"] * 12), dict(cancelled=True),
                     dict(auditSources=[]), dict(notes=old["notes"] + " " + old["notes"]),
                     dict(notes="En 2025, 10 artistes nommément confirmés dans la programmation publiée.")):
            self.assertEqual(reconciled_signed_roster_metadata(dict(old, **edit)), {})

    def test_formerly_empty_roster_metadata_reconciles_without_network(self):
        old = festival("example-festival", MOZHELL, lineup=["Band A", "Band B"])
        old.update(source=MOZHELL, status="Confirmé",
                   notes="Dates confirmées. Programmation non annoncée. Tarif non vérifié.",
                   verificationStatus="Dates et lieu futur confirmés ; programmation à venir")
        before = doc(old)
        updated, report = apply_independently_verified_updates(
            before, before, DAY, fetch=lambda url: self.fail("No network"), limit=0)
        new = updated["festivals"][0]
        self.assertEqual(new["notes"],
            "Dates confirmées. 2 artistes nommément confirmés dans la programmation publiée. Tarif non vérifié.")
        self.assertEqual(new["verificationStatus"],
            "Dates et lieu futur confirmés ; 2 artistes annoncés")
        self.assertEqual(new["lastVerified"], old["lastVerified"])
        self.assertEqual(new["lineup"], old["lineup"])
        self.assertEqual(report["signed_roster_metadata_normalized"], [old["slug"]])
        self.assertTrue(_verified_official_update_delta(old, new))
        self.assertFalse(_verified_official_update_delta(old, dict(new, price="1 €")))
        self.assertFalse(_verified_official_update_delta(old, dict(new, notes="Programmation complète.")))

    def test_formerly_empty_note_preserves_qualified_or_ambiguous_prose(self):
        from grossesondes_existing_official_updates import reconciled_signed_roster_metadata
        old = festival("example-festival", MOZHELL, lineup=["Band A"])
        old.update(source=MOZHELL, status="Confirmé",
                   verificationStatus="Dates confirmées ; programmation à venir")
        for notes in ("Programmation non annoncée intégralement.",
                      "Programmation non annoncée. Programmation non annoncée.",
                      "La mention Programmation non annoncée est historique."):
            self.assertEqual(reconciled_signed_roster_metadata(dict(old, notes=notes)), {})
        old["notes"] = "Programmation non annoncée."
        for row in (dict(old, bands=0), dict(old, cancelled=True), dict(old, auditSources=[])):
            self.assertEqual(reconciled_signed_roster_metadata(row), {})

    def test_count_conflict_unknown_old_name_and_unresolved_names(self):
        from grossesondes_existing_official_updates import reconciled_signed_roster_metadata
        old = self.row()
        for notes in (old["notes"].replace("4 groupes à terme", "5 groupes à terme"),
                      old["notes"].replace("Old Band, Second Band", "Other Band, Second Band"),
                      "Description éditoriale libre."):
            changes = reconciled_signed_roster_metadata(dict(old, notes=notes))
            self.assertEqual(changes, {"reportedLineupUnconfirmed": ["Unconfirmed Band"]})
        self.assertEqual(reconciled_signed_roster_metadata(dict(old, auditSources=[])), {})
        self.assertEqual(reconciled_signed_roster_metadata(dict(old, cancelled=True)), {})
