"""Offline regression: a partial artist profile grid is not the daily bill."""
from copy import deepcopy
import unittest

from curated_future_lead_watch import RAGE_ID, RAGE_TICKET, RAGE_INSTITUTION, PRIVATE_STATUS
from curated_corroboration import OPTIONAL_SOURCES, build_report, scan
from curated_ticket_pair import institution_day_bill, paired_day_bill

TODAY = "2026-12-28"
LEAD = {"id": RAGE_ID, "name": "Ragefest", "source_url": RAGE_TICKET,
        "official_home_candidate": RAGE_TICKET, "date_phrase": "26 et 27 mars 2027",
        "start_date": "2027-03-26", "end_date": "2027-03-27",
        "city_hint": "Fontenay-le-Comte", "region_hint": "Pays de la Loire",
        "genre_hint": "metal punk"}
FRIDAY = ["Ultra Vomit", "Crisix", "Resolve", "Revnoir", "Spleen"]
SATURDAY = ["Tagada Jones", "Cachemire", "Celkilt", "La P'tite Fumée", "Strollad"]
TICKET = ("<main><h1>Ragefest 2027</h1><h2>À propos</h2>"
          "<p>Ragefest les 26 et 27 mars 2027 à Fontenay-le-Comte</p>"
          "<p>programmation VENDREDI : " + " - ".join(FRIDAY) + "</p>"
          "<p>programmation SAMEDI : " + " - ".join(SATURDAY) + "</p>"
          "<h2>Line up</h2><p>Ultra Vomit, Crisix, Resolve, Tagada Jones, Celkilt, Strollad</p></main>")


def institution(friday=FRIDAY, saturday=SATURDAY):
    return ("<main><h1>Ragefest (ex-On n’a plus 20 ans)</h1>"
            "<p>26 et 27 mars 2027 à Fontenay-le-Comte, Espace René Cassin.</p>"
            "<p>Festival metal et punk.</p>"
            '<a href="' + RAGE_TICKET + '">Billetterie</a>'
            "<h2>Programmation 2027</h2><p>10 groupes annoncés.</p>"
            "<h2>Vendredi 26 mars 2027</h2>"
            "<h3>Ultra Vomit en tête d’affiche</h3>"
            "<p>Quatre groupes accompagnent la tête d'affiche.</p><ul>"
            + "".join("<li>" + name + "</li>" for name in friday)
            + "</ul><h2>Samedi 27 mars 2027</h2><h3>Tagada Jones</h3><p>Deuxième journée.</p><ul>"
            + "".join("<li>" + name + "</li>" for name in saturday) + "</ul></main>")


class ReviewedTicketPairTests(unittest.TestCase):
    def test_exact_roster_despite_partial_profile_grid(self):
        result = paired_day_bill(LEAD, RAGE_INSTITUTION, TICKET, institution())
        self.assertIsNotNone(result)
        self.assertEqual([r["artist_names"] for r in result["days"]], [FRIDAY, SATURDAY])
        self.assertFalse(result["publication_authorized"])
        self.assertFalse(result["independent_publisher_verified"])

    def test_total_is_in_program_intro_not_daily_narrative(self):
        actual_shape = institution().replace("10 groupes", "Dix groupes")
        self.assertIsNotNone(paired_day_bill(LEAD, RAGE_INSTITUTION, TICKET, actual_shape))
        for alternative in (
            actual_shape.replace("Dix groupes", "Des groupes"),
            actual_shape.replace("<h2>Programmation 2027</h2>", "<h2>Autres informations</h2>"),
            actual_shape.replace("<h3>Tagada Jones</h3>", "<h2>Autre événement</h2>"),
            actual_shape.replace("</ul></main>", "</ul><h2>Dimanche 28 mars 2027</h2><ul><li>Extra</li></ul></main>"),
            actual_shape.replace("<li>Spleen</li>", "<li>Spleen</li></ul><ul><li>Extra</li>"),
        ):
            self.assertIsNone(paired_day_bill(LEAD, RAGE_INSTITUTION, TICKET, alternative))

    def test_missing_swapped_or_changed_artists_never_unioned(self):
        for alternative in (institution(FRIDAY[:-1]), institution(SATURDAY, FRIDAY),
                            institution(FRIDAY[:-1] + ["Other Band"])):
            self.assertIsNone(paired_day_bill(LEAD, RAGE_INSTITUTION, TICKET, alternative))

    def test_visible_exact_link_only(self):
        for alternative in (
            institution().replace(RAGE_TICKET, RAGE_TICKET + "?redirect=other"),
            institution().replace("Billetterie", "Autre festival"),
            institution().replace("<a href=", '<a style="visibility:hidden" href='),
            institution().replace("<a href=", "<a hidden href="),
            institution().replace("<a href=", "<footer><a href=").replace("</a>", "</a></footer>"),
        ):
            self.assertIsNone(institution_day_bill(LEAD, RAGE_INSTITUTION, alternative))

    def test_wrong_date_city_count_cancellation_or_hidden_artist(self):
        for alternative in (
            institution().replace("2027", "2026"),
            institution().replace("Fontenay-le-Comte", "Chemillé-en-Anjou"),
            institution().replace("10 groupes", "11 groupes"),
            institution().replace("10 groupes", "Des groupes"),
            institution().replace("10 groupes", "10 groupes et festival annulé"),
            institution().replace("<li>Spleen", "<li hidden>Spleen"),
        ):
            self.assertIsNone(institution_day_bill(LEAD, RAGE_INSTITUTION, alternative))

    def test_current_private_report_and_stale_veto(self):
        from curated_future_lead_watch import visible_day_bill
        first = {"status": PRIVATE_STATUS, "firstSeen": "2026-12-27", "lastSeen": TODAY,
                 "lastVisibleDigest": "a" * 64, "publication_authorized": False,
                 "claim": [LEAD[k] for k in ("name", "start_date", "end_date", "date_phrase", "source_url")],
                 "day_bill_review_only": visible_day_bill(LEAD, TICKET)}
        state = {"schema": "grossesondes.source-watch.v1",
                 "curated_future_lead_observations": {RAGE_ID: first}}
        calls = []
        def fetch(url):
            calls.append(url)
            return institution()
        scan(state, [LEAD], TODAY, fetch=fetch, limit=1, sources=OPTIONAL_SOURCES)
        self.assertEqual(calls, [RAGE_INSTITUTION])
        catalogue = {"festivals": []}
        def report(s=state, cat=catalogue, day=TODAY):
            return build_report([LEAD], s, cat, day, sources=OPTIONAL_SOURCES)["dossiers"][0]
        row = report()
        self.assertIsNotNone(row["matching_day_bill_review_only"])
        self.assertFalse(row["independent_date_corroboration"])
        self.assertFalse(row["publication_authorized"])
        self.assertIsNone(report(day="2027-01-05")["matching_day_bill_review_only"])
        self.assertIsNone(report(cat={"festivals": [{"slug": RAGE_ID}]})["matching_day_bill_review_only"])
        altered = deepcopy(state)
        altered["curated_corroboration_observations"][OPTIONAL_SOURCES[0]["id"]]["possible_cancellation"] = True
        self.assertIsNone(report(altered)["matching_day_bill_review_only"])
        # A fresh failed/incomplete secondary read removes the prior hint.
        scan(state, [LEAD], "2026-12-29", fetch=lambda _: "<p>incomplete</p>",
             limit=1, sources=OPTIONAL_SOURCES)
        self.assertIsNone(report(day="2026-12-29")["matching_day_bill_review_only"])


if __name__ == "__main__":
    unittest.main()
