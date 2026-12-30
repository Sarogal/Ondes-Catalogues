import unittest
from helloasso_visible_review import review_visible_campaign

EDITION = {"name": "Example Fest 2027", "startDate": "2027-09-11", "endDate": "2027-09-11"}
URL = "https://www.helloasso.com/associations/example/evenements/example-fest-2027-4eme-edition"
PAGE = '''<main><h1 class="CampaignHeader--Title">EXAMPLE FEST 2027 (4ème édition)</h1>
<h2 class="CampaignHeader--Subtitle">par <a href="/associations/example">Example</a></h2>
<div class="CampaignHeader--Description">Le 11 septembre 2027, Salle de Test. 2 groupes annoncés : ALPHA et BETA.</div>
<div class="CampaignPresentation"><h3>ALPHA (🇫🇷)</h3><h3>BETA (🇧🇪)</h3></div>
<section class="CardAddress--Location"><span class="CardOrganization--Title">Salle de Test</span></section>
<div class="CardOrganization--Title">Adresse de contact</div></main>'''

class VisibleReviewTest(unittest.TestCase):
    def test_exact_visible_hints(self):
        r = review_visible_campaign(PAGE, EDITION, URL)
        self.assertEqual(r["venueHint"], "Salle de Test")
        self.assertEqual(r["announcedArtistNameHints"], ["ALPHA", "BETA"])
        self.assertFalse(r["publication_authorized"])
        self.assertFalse(r["safe_to_publish"])

    def test_wrong_date_or_organizer_rejected(self):
        for page in [PAGE.replace("11 septembre", "12 septembre"),
                     PAGE.replace('href="/associations/example"', 'href="/associations/other"'),
                     PAGE.replace("2 groupes", "Annulé. 2 groupes")]:
            self.assertIsNone(review_visible_campaign(page, EDITION, URL))

    def test_incomplete_or_conflicting_bill_not_extracted(self):
        for page in [PAGE.replace("<h3>BETA (🇧🇪)</h3>", ""),
                     PAGE.replace("ALPHA et BETA", "ALPHA et GAMMA"),
                     PAGE.replace("<h3>BETA", "<h3 hidden>BETA")]:
            self.assertNotIn("announcedArtistNameHints", review_visible_campaign(page, EDITION, URL))

    def test_ambiguous_or_unbound_rejected(self):
        for url in [URL+"?token=x", URL.replace("example-fest-2027", "other-fest-2027"),
                    URL.replace("www.helloasso.com", "helloasso.com.example.org")]:
            self.assertIsNone(review_visible_campaign(PAGE, EDITION, url))
        self.assertIsNone(review_visible_campaign(PAGE, dict(EDITION, endDate="2027-09-12"), URL))
        self.assertIsNone(review_visible_campaign(PAGE.replace('class="CampaignHeader--Title"', 'hidden class="CampaignHeader--Title"'), EDITION, URL))

if __name__ == "__main__":
    unittest.main()
