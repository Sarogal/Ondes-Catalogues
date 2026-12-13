"""Yearless linked tariff proof, split calendar and fee preservation."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))

from grossesondes_existing_official_updates import apply_independently_verified_updates
from grossesondes_announced_tariffs import linked_split_calendar_tariffs, parse_announced_tariffs
from grossesondes_cloud_sync import _verified_official_update_delta

DAY = "2026-12-13"
SITE = "https://festival-exemple.fr/"
INFO = SITE + "infos-pratiques/"
TICKET = SITE + "billetterie/"
ROW = {"slug": "festival-exemple-2027", "name": "Festival Exemple 2027",
       "officialSite": SITE, "status": "Annoncé", "startDate": "2027-07-30",
       "endDate": "2027-07-31", "lineup": [], "bands": 0, "price": None,
       "showOnMap": False, "lat": None, "lon": None,
       "lastVerified": "2026-12-13", "auditSources": [SITE]}
HOME = ('<main><h1>Festival Exemple</h1>'
        '<a href="/billetterie/">Billetterie</a>'
        '<a href="/infos-pratiques/">Infos pratiques</a></main>')
SPLIT = ('<main><p>La 14ème édition de Festival Exemple aura lieu du '
         '29 au 31 juillet 2027 sur le site, avec une soirée warm-up le jeudi '
         '29 juillet et deux jours de festival vendredi 30 et samedi 31 juillet !</p></main>')
TARIFFS = ('<main><h1>Billetterie</h1><h2>Votre billet pour le Festival Exemple inclus</h2>'
           '<ul><li>Parking</li></ul><h2>Tarifs</h2>'
           '<ul><li>Pass 2 jours : 95 euros (+ frais de location).</li>'
           '<li>Pass 1 jour : à venir</li>'
           '<li>Pass warm up du jeudi : 15 euros (+ frais de location).</li>'
           '<li>Accès parking</li></ul><h2>Revente et remboursement</h2>'
           '<p>En cas d’annulation par l’organisation.</p></main>'
           '<footer>Copyright 2024</footer>')
PRICE = "Tarifs annoncés — Pass 2 jours : 95 € (+ frais de location)"


class LinkedSplitTariffsTests(unittest.TestCase):
    def test_fee_qualifier_preserved_no_warmup_or_invented_sale(self):
        self.assertEqual(linked_split_calendar_tariffs(TARIFFS, ROW, DAY), PRICE)
        self.assertEqual(parse_announced_tariffs(PRICE, ROW),
                         ({"2 jours": (False, "95 € (+ frais de location)", None)}, None))
        self.assertIsNone(parse_announced_tariffs(PRICE.replace("95", "dès 95"), ROW))

    def test_reject_stale_hidden_conflicting_or_unbound_tariff(self):
        for html in (
            TARIFFS.replace("Festival Exemple", "Autre Festival"),
            TARIFFS.replace("<h1>Billetterie</h1>", "<h1>Billetterie 2026</h1>"),
            TARIFFS.replace("<li>Pass 2", "<li hidden>Pass 2"),
            TARIFFS.replace("95 euros", "à venir"),
            TARIFFS.replace("Pass 1 jour : à venir", "Pass 2 jours : 98 euros (+ frais de location)"),
            TARIFFS.replace("Pass warm up du jeudi", "Pass 3 jours"),
            TARIFFS.replace("(+ frais de location)", "(frais inclus)", 1),
            TARIFFS.replace("<h2>Tarifs</h2>", "<h2>Tarifs</h2><p>Festival annulé</p>"),
        ):
            with self.subTest(html=html):
                self.assertIsNone(linked_split_calendar_tariffs(html, ROW, DAY))

    def test_publisher_requires_fresh_split_and_keeps_signed_delta(self):
        before = {"schema": 1, "generatedAt": DAY, "festivals": [deepcopy(ROW)]}
        pages = {SITE: HOME, INFO: SPLIT, TICKET: TARIFFS}
        def run():
            return apply_independently_verified_updates(
                before, before, DAY, limit=1, tick=1, fetch=pages.__getitem__,
                commune_resolver=lambda *_: None)
        out, report = run()
        updated = out["festivals"][0]
        self.assertEqual(updated["price"], PRICE)
        self.assertIn(INFO, updated["auditSources"])
        self.assertIn(TICKET, updated["auditSources"])
        self.assertTrue(_verified_official_update_delta(ROW, updated))
        for bad in (SPLIT.replace("2027", "2026"), SPLIT.replace("jeudi 29", "mercredi 29"),
                    "<p>Festival Exemple 2027</p>"):
            pages[INFO] = bad
            out, _ = run()
            self.assertIsNone(out["festivals"][0]["price"])


if __name__ == "__main__":
    unittest.main()
