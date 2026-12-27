import datetime as dt
import unittest
from unittest.mock import Mock, patch
import helloasso_organizer_adapter as ha
import organizer_source_contract as contract
import triage

DAY = dt.date(2026, 12, 27)
BASE = "https://www.helloasso.com/associations/zik-n-monts"
EVENT = BASE + "/evenements/soiree-metal-4-parallyx-kptn-n3mo-et-screenback"
TITLE = "Soirée METAL #4 Parallyx, KPTN N3MO et Screenback"
SOURCE = {"name": "Zik'n Monts", "url": BASE, "adapter": ha.PROFILE,
          "publish_automatically": False, "organizerSourceId": "zik-n-monts-helloasso"}


def card(url, title, day="Le 20/02/2027"):
    return f'<a class="ActionLink ActionLink-Event" href="{url}"><h3>{title}</h3><p class="Number">{day}</p></a>'


INDEX = "<h1>Zik'n Monts</h1>" + card(EVENT, TITLE) + card(
    BASE + "/evenements/vente-de-lasagnes-a-emporter", "Vente de Lasagnes à emporter") + card(
    BASE + "/evenements/devenir-benevoles-chez-zik-n-monts", "Devenir bénévole chez Zik'n Monts")


def tier(label, price):
    return f'<div class="CampaignTierWrapper"><p class="tier-item-description__title">{label}</p><div class="tier-item-price"><p>{price}</p></div></div>'


DETAIL = f'''<div class="CampaignHeader Card"><h1 class="CampaignHeader--Title">{TITLE}</h1>
<h2 class="CampaignHeader--Subtitle">par <a href="/associations/zik-n-monts">Zik'n Monts</a></h2>
<span class="CampaignHeader--Date">Le 20 février 2027, à partir de 19h</span>
<div class="CampaignHeader--Description">Parallyx, KPTN N3MO et Screenback.</div></div>
<section class="CardAddress--Location"><span class="CardOrganization--Title">Auditorium</span>
<a><p class="CardAddress--Address">218 Rue du Lavoir</p><p class="CardAddress--Address">69930 Saint-Laurent-de-Chamousset</p><p class="CardAddress--Address">France</p></a></section>''' + tier(
    "Entrée de moins de 12 ans", "Gratuit") + tier("entrée", "18€") + tier("Early Bird Noël", "15€") + '<span>Don 5 €</span>'


class HelloAssoTests(unittest.TestCase):
    def test_real_layout_replay(self):
        fetch = Mock(return_value=(DETAIL, EVENT))
        rows, stats = ha.scan(INDEX, BASE, SOURCE, DAY, 0,
                              allow=lambda _: True, fetch=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(stats["eventLinksFound"], 1)
        row, = rows
        self.assertEqual(row["artistNamesToVerify"], ["Parallyx", "KPTN N3MO", "Screenback"])
        self.assertEqual(row["date"], "2027-02-20")
        self.assertEqual(row["localTime"], "19:00")
        self.assertEqual(row["ticketUrl"], EVENT)
        self.assertEqual(row["city"], "Saint-Laurent-de-Chamousset")
        self.assertEqual(row["streetAddress"], "218 Rue du Lavoir")
        self.assertEqual(row["ticketOffersReviewOnly"], [
            {"label": "Entrée de moins de 12 ans", "advertisedPrice": "Gratuit"},
            {"label": "entrée", "advertisedPrice": "18€"},
            {"label": "Early Bird Noël", "advertisedPrice": "15€"}])
        self.assertFalse(row["publicationAllowed"])
        self.assertTrue(row["reviewRequired"])
        reviewed, _, _ = triage.classify(rows, {"events": [], "artists": [], "venues": []})
        self.assertEqual(reviewed[0]["reviewBucket"], "genre_tag_review")
        self.assertTrue(reviewed[0]["newVenueToReview"])
        self.assertEqual(contract.trusted_organizer_lead(row)["id"], "zik-n-monts-helloasso")
        import open_world_frontier as frontier
        self.assertEqual(frontier.observed_artists(row), ["Parallyx", "KPTN N3MO", "Screenback"])
        self.assertNotIn("officialArtistNames", row)

    def test_offscope_or_nonmusical_and_expired_links(self):
        bad = INDEX + card("https://www.helloasso.com/associations/other/evenements/metal-show", "Metal show") + card(
            EVENT + "?bad=1", TITLE) + card(BASE + "/evenements/old-show", "Metal show", "Le 28/11/2026") + card(
            BASE + "/evenements/volunteer", "Devenir bénévole metal")
        self.assertEqual(list(ha.listing(bad, BASE, SOURCE, DAY)), [EVENT])

    def test_natural_venue_scan_dispatch_uses_only_two_reads(self):
        import discover
        source = dict(SOURCE, priority="P2", city="Saint-Laurent-de-Chamousset", department="69")
        report = []
        def fetch(url, **kwargs):
            return (INDEX, BASE) if url == BASE else (DETAIL, EVENT)
        with patch.object(discover, "download", side_effect=fetch) as reader, patch.object(discover, "robots_allow", return_value=True):
            rows = discover.scan_venues({"venues": [source]}, set(), DAY, report)
        self.assertEqual(len(rows), 1)
        self.assertEqual([x.args[0] for x in reader.call_args_list], [BASE, EVENT])
        self.assertFalse(rows[0]["publicationAllowed"])
        self.assertEqual(report[0]["eventDetailPagesFetched"], 1)

    def test_conflicting_index_date_held(self):
        conflict = INDEX + card(EVENT, TITLE, "Le 21/02/2027")
        self.assertEqual(ha.listing(conflict, BASE, SOURCE, DAY), {})

    def test_denial_and_redirect(self):
        f = Mock(return_value=(DETAIL, EVENT + "/"))
        rows, _ = ha.scan(INDEX, BASE, SOURCE, DAY, 0, allow=lambda _: False, fetch=f)
        self.assertEqual(rows, [])
        f.assert_not_called()
        rows, _ = ha.scan(INDEX, BASE, SOURCE, DAY, 0, allow=lambda _: True, fetch=f)
        self.assertEqual(rows, [])

    def test_contradictions_and_missing_fields(self):
        for html in (DETAIL.replace("20 février", "21 février"),
                     DETAIL.replace("Zik'n Monts", "Autre association"),
                     DETAIL.replace("France", "Belgique"),
                     DETAIL.replace("Parallyx, KPTN N3MO et Screenback</h1>", "annulé</h1>"),
                     DETAIL.replace("CampaignHeader--Date", "other"),
                     DETAIL.replace("69930", "000")):
            with self.subTest(html=html[:100]):
                with self.assertRaises(ValueError):
                    ha.detail(html, EVENT, SOURCE, DAY, (TITLE, dt.date(2027, 2, 20)))

    def test_bounded_rotation(self):
        index = "<h1>Zik'n Monts</h1>" + "".join(card(BASE + "/evenements/metal-show-" + str(i), TITLE) for i in range(10))
        seen = []
        def fetch(url, **kwargs):
            seen.append(url)
            return DETAIL, url
        ha.scan(index, BASE, SOURCE, DAY, 0, allow=lambda _: True, fetch=fetch)
        self.assertEqual(len(seen), 3)
        first = set(seen)
        seen.clear()
        ha.scan(index, BASE, SOURCE, DAY, 1, allow=lambda _: True, fetch=fetch)
        self.assertEqual(len(seen), 3)
        self.assertFalse(first.intersection(seen))

    def test_hidden_and_wrong_identity(self):
        self.assertEqual(ha.listing("<h1>Zik'n Monts</h1><div hidden>" + card(EVENT, TITLE) + "</div>", BASE, SOURCE, DAY), {})
        with self.assertRaises(ValueError):
            ha.listing(INDEX.replace("Zik'n Monts</h1>", "Autre</h1>"), BASE, SOURCE, DAY)

if __name__ == "__main__":
    unittest.main()
