"""Synthetic fixture based on the public Rex agenda/detail relationship."""
import unittest
from automation.concerts import rex_paired_official_detail as rex

URL = rex.AGENDA.replace("rendez-vous/", "concert-a-et-b/")
VENUE = {"id": "le-rex-toulouse", "name": "Le Rex", "city": "Toulouse",
         "address": "15 avenue Honoré Serres", "postalCode": "31000"}
WHEN = "2027-04-29"
FOOTER = "<footer>15 avenue Honoré Serres<br>31000 Toulouse</footer>"

def row(date="jeu 29 avril 2027", url=URL, title="Band A & Band B & Guest"):
    return ('<li><a href="'+url+'">'+date+' - 19H30 '+title+
            ' (black-metal|metal)</a><a href="'+url+'">live</a></li>')

def agenda(*rows):
    return '<html><body><ul>'+''.join(rows)+'</ul>'+FOOTER+'</body></html>'

def detail(credits="✘ BAND A (Black metal - France)<br>✘ BAND B (Metal - France)"):
    return ("<html><head><title>Programmation - LE REX</title></head><body>"
            "<h1></h1><p>Live</p><p>Black Metal, Metal</p><p>"+credits+
            "</p>"+FOOTER+"</body></html>")

class RexPairedProofTests(unittest.TestCase):
    def verify(self, listing=None, body=None, date=WHEN, venue=VENUE, url=URL):
        return rex.verify(agenda(row()) if listing is None else listing,
                          detail() if body is None else body, url, date, venue)

    def test_exact_fresh_agenda_and_complete_named_detail(self):
        self.assertEqual(self.verify(), (["BAND A", "BAND B"], ["black-metal", "metal"]))

    def test_stale_rescheduled_date_and_concurrent_dates_refused(self):
        self.assertIsNone(self.verify(date="2027-01-26"))
        self.assertIsNone(self.verify(listing=agenda(row(), row("mar 26 janvier 2027"))))

    def test_safe_scope_and_exact_link(self):
        self.assertIsNone(self.verify(listing=agenda(row(url=URL+"other"))))
        self.assertIsNone(self.verify(venue=dict(VENUE, id="other")))
        self.assertIsNone(self.verify(url=URL+"?date=2027-04-29"))

    def test_full_lineup_required_no_hidden_or_extra_artist(self):
        for credits in ("✘ BAND A (Black metal - France)",
                        "✘ BAND A (Black metal - France)<br><span hidden>✘ BAND B (Metal - France)</span>",
                        "✘ BAND A (Black metal - France)<br>✘ BAND B (Metal - France)<br>✘ BAND C (Metal - France)"):
            with self.subTest(credits=credits):
                self.assertIsNone(self.verify(body=detail(credits)))

    def test_conflicting_location_genre_status_and_detail_date(self):
        b=detail()
        for bad in (b.replace("15 avenue", "16 avenue"),
                    b.replace("Black Metal, Metal", "Jazz, Pop"),
                    b.replace("<p>Live", "<p>Annulé</p><p>Live"),
                    b.replace("<p>Live", '<time datetime="2027-01-26">26 janvier</time><p>Live')):
            self.assertIsNone(self.verify(body=bad))

if __name__ == "__main__":
    unittest.main()
