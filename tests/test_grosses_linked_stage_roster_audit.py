"""Offline reduced fixtures reflecting visible Hellfest page shapes."""
import datetime as dt
import unittest

from scripts import grossesondes_linked_stage_roster_audit as audit

START, END = dt.date(2027,6,17),dt.date(2027,6,20)
INDEX = """<main><p>hellfest 2027</p><h1>Line-Up</h1>
<a href="/artiste/billy-talent">BILLY TALENT</a>
<a href="/artiste/the-interrupters">THE INTERRUPTERS</a></main>"""
URL = "https://hellfest.fr/artiste/billy-talent"
PAGE = """<main><h1>BILLY TALENT</h1><p>PUNK ROCK</p><p>CANADA</p>
<p>jeudi 17 juin</p><p>MAINSTAGE 1</p><p>Biography mentions someone else.</p>
<h3>sur la même scène</h3><div>
<a href="/artiste/gojira">GOJIRA MAINSTAGE 1 dimanche 20 juin DEATH METAL PROGRESSIF</a>
<a href="/artiste/the-interrupters">THE INTERRUPTERS MAINSTAGE 1 jeudi 17 juin SKA PUNK</a>
</div><h2>Other news</h2><a href="/artiste/other">OTHER MAINSTAGE 1 jeudi 17 juin PUNK</a></main>"""


class LinkedStageRosterAuditTests(unittest.TestCase):
    def run_audit(self, page=PAGE, index=INDEX):
        return audit.audit(index,{URL:page},["BILLY TALENT","THE INTERRUPTERS"],
                           start=START,end=END)

    def test_related_lead_is_not_publication(self):
        r=self.run_audit()
        self.assertEqual(r["indexProfiles"],2)
        self.assertEqual(r["relatedProfiles"],2)
        self.assertEqual(r["newNameHints"],1)
        self.assertEqual(r["leads"][0]["name"],"GOJIRA")
        self.assertFalse(r["publicationAllowed"])

    def test_wrong_seed_or_missing_section_refused(self):
        for page in (PAGE.replace("BILLY TALENT","OTHER"),
                     PAGE.replace("sur la même scène","other artists")):
            with self.assertRaises(ValueError):
                self.run_audit(page)

    def test_foreign_urls_and_wrong_days_ignored(self):
        r=self.run_audit(PAGE.replace('href="/artiste/gojira"','href="https://else.example/artiste/gojira"')
                         .replace("jeudi 17 juin SKA PUNK","jeudi 24 juin SKA PUNK"))
        self.assertEqual(r["relatedProfiles"],0)

    def test_hidden_and_other_sections_ignored(self):
        r=self.run_audit(PAGE.replace("<div>","<div hidden>"))
        self.assertEqual(r["relatedProfiles"],0)

    def test_large_index_allowed_but_bounded(self):
        def index(n):
            return '<p>hellfest 2027</p><h1>Line-Up</h1>'+''.join(
                f'<a href="/artiste/band-{i}">Example {i}</a>' for i in range(n))
        self.assertEqual(len(audit.index_links(index(300),year=2027)),300)
        with self.assertRaises(ValueError):
            audit.index_links(index(351),year=2027)


if __name__ == "__main__":
    unittest.main()
