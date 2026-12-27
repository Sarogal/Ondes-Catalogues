"""Actual calendar shape, bounded private proposals; no live calls."""
import datetime as dt
import unittest

import artist_tour_discovery as tour
import sortilege_tour_adapter as adapter

DAY = dt.date(2026, 12, 27)
SOURCE = {"artistId": "sortilege", "sourceRole": "artist_official",
          "url": adapter.URL, "adapter": "sortilege_official_tour", "enabled": True}
CAT = {"schemaVersion": 1, "artists": [{"id": "sortilege", "name": "Sortilège"}],
       "venues": [], "events": []}
CONFIG = {"schema": "grossesondes.concert.artist_tour_sources.v1", "sources": [SOURCE]}


def card(slug, date="3 avril 2027", place="Château-Thierry, FR, La Biscuiterie",
         title="Larmes Des Héros Tour", url=None):
    return '<li><a class="event-link" href="' + (url or "https://sortilege.website/event/"+slug+"/") + '">' + "".join(
        '<div class="event-line-node">'+x+'</div>' for x in (date, place, title)) + '</a></li>'


def index(cards):
    return '<ul id="post-list">' + "".join(cards) + '</ul>'


def detail(date="3 avril 2027", city="Château-Thierry, FR", venue="La Biscuiterie",
           title="Larmes Des Héros Tour", ticket="https://www.billetweb.fr/sortilege-la-biscuiterie"):
    return '<div class="event-wrapper"><div class="event-boldtitle">'+title+'</div><table>' + "".join(
        '<tr><td class="event-icon"><i class="'+icon+'"></i></td><td>'+value+'</td></tr>'
        for icon, value in (("fa-calendar",date),("fa-globe",city),("fa-arrow-down",venue))) + (
        '</table><a class="button" href="'+ticket+'">Tickets</a></div>')


class SortilegeTourTests(unittest.TestCase):
    def test_six_fr_dates_in_current_visible_shape(self):
        rows = [card("chateau"), card("vaureal", "23 avril 2027", "Vauréal, FR, Le Forum", "Concert Évènement"),
                card("toulouse","7 mai 2027","Toulouse, FR, La Cabane"),
                card("bordeaux","8 mai 2027","Bordeaux, FR, Salle Grand Parc"),
                card("nancy","15 mai 2027","Nancy, FR, Chez Paulette"),
                card("marseille","29 mai 2027","Marseille, FR, Jas Rod"),
                card("sion","13 mars 2027","Sion, CH, Port-Franc"),
                card("sweden","19 février 2027","Gothenburg, Sweden","The Abyss Festival"),
                card("japan","12 novembre 2027","Kawasaki, JP, Club Citta")]
        self.assertEqual(len(adapter.read_index(index(rows), DAY)), 6)

    def test_scan_replays_detail_and_carries_ticket_as_hint_only(self):
        url = "https://sortilege.website/event/chateau/"
        reads = []
        def fetch(target, **kw):
            reads.append(target)
            return (index([card("chateau")]) if target == adapter.URL else detail()), target
        rows, checks = tour.scan(CAT, CONFIG, DAY, fetch=fetch, robots=lambda u,c: True)
        self.assertEqual(reads, [adapter.URL, url])
        self.assertEqual(checks[0]["candidateCount"], 1)
        out = rows[0]
        self.assertEqual(out["artistId"],"sortilege")
        self.assertEqual(out["eventDetailUrl"],url)
        self.assertTrue(out["officialDetailFound"])
        self.assertEqual(out["ticketUrl"],"https://www.billetweb.fr/sortilege-la-biscuiterie")
        self.assertEqual(out["classification"],[])
        self.assertFalse(out["publicationAllowed"])
        self.assertTrue(out["reviewRequired"])

    def test_bad_rows_do_not_create_candidates(self):
        cards = [card("past","3 avril 2026"),card("no-year","3 avril"),
                 card("bad-day","31 février 2027"),
                 card("foreign","3 avril 2027","Paris, CH, Hall"),
                 card("malicious",url="https://evil.invalid/event/chateau/"),
                 card("festival",title="Festival Métal"),card("cancelled",title="Concert annulé"),
                 '<div hidden>'+card("hidden")+'</div>',
                 card("conflict"),card("conflict",place="Paris, FR, Hall")]
        self.assertEqual(adapter.read_index(index(cards), DAY), [])

    def test_mismatch_and_cancelled_detail_are_held(self):
        for body in (detail(date="4 avril 2027"),detail(city="Château-Thierry, CH"),
                     detail(venue="Different"),detail(title="Concert annulé")):
            with self.subTest(body=body):
                rows=adapter.candidates(index([card("chateau")]),SOURCE,"Sortilège",CAT,DAY,
                      fetch=lambda u,**kw:(body,u),robots=lambda u:True)
                self.assertEqual(rows,[])

    def test_unavailable_detail_stays_review_only_and_budget_is_bounded(self):
        cards=[card("event-"+str(i),place="City "+str(i)+", FR, Venue "+str(i)) for i in range(10)]
        calls=[]
        def fetch(u,**kw):
            calls.append(u)
            raise OSError("not available")
        rows=adapter.candidates(index(cards),SOURCE,"Sortilège",CAT,DAY,fetch=fetch,robots=lambda u:True)
        self.assertEqual(len(calls),6)
        self.assertEqual(len(rows),10)
        self.assertTrue(all(not r["officialDetailFound"] and not r["publicationAllowed"] for r in rows))
        rows=adapter.candidates(index(cards),SOURCE,"Sortilège",CAT,DAY,fetch=fetch,robots=lambda u:False)
        self.assertEqual(len(calls),6)
        self.assertTrue(all("ticketUrl" not in r for r in rows))
        with self.assertRaises(ValueError):
            adapter.candidates(index(cards),SOURCE,"Other Artist",CAT,DAY,fetch=fetch,robots=lambda u:True)


if __name__ == "__main__":
    unittest.main()
