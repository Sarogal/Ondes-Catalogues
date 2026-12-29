import base64
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "festival-automation"))
from grossesondes_future_city_publisher import (
    PROOF_MODE, apply_independently_verified_city, private_city_report,
    ready_city_reviews,
)
from grossesondes_stage import published_patch_duplicate
from grossesondes_cloud_sync import build_candidate
from test_grosses_stage import fixtures
from future_city_preflight import SCHEMA
from test_future_city_preflight import MESSAGE

SITE = "https://festival-exemple.fr/"
ROW = {
    "slug": "festival-exemple-2027", "name": "Festival Exemple 2027",
    "startDate": "2027-07-02", "endDate": "2027-07-03",
    "source": SITE, "officialSite": SITE,
    "city": None, "venue": None, "lat": None, "lon": None,
    "showOnMap": False, "futureVenueConfirmed": False,
    "status": "Annoncé", "department": "39", "region": "Bourgogne-Franche-Comté",
}


def catalog(row=ROW):
    return {"schema": 1, "generatedAt": "2026-11-20",
            "festivals": [deepcopy(row)]}


def review(**update):
    report = {
        "schema": SCHEMA, "as_of": "2026-11-21",
        "review_only": True, "safe_to_publish": False,
        "publication_authorized": False, "publisher_city_sync_connected": False,
        "eligible": 1, "checked": 1, "two_day_stable": 1, "first_day": 0,
        "findings": [{
            "slug": ROW["slug"], "status": "TWO_DAY_STABLE_REVIEW_ONLY",
            "candidate_city": {"slug": ROW["slug"], "city": "Colonne",
                               "source": SITE},
            "first_seen": "2026-11-20", "publication_authorized": False,
        }],
    }
    report.update(update)
    return report


def api(name="Colonne", code="39161", department="39"):
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {"nom": name, "code": code,
                       "codeDepartement": department},
        "geometry": {"type": "Point", "coordinates": [5.5577, 46.8832]},
    }]}


class CityPublisherTests(unittest.TestCase):
    def test_dated_department_disambiguates_only_with_independent_admin_proof(self):
        row = dict(ROW, slug="panic-fest-2027", name="Panic Fest 2027",
                   startDate="2027-07-23", endDate="2027-07-24",
                   department=None, region=None)
        published = catalog(row)
        claim = {"slug": row["slug"], "city": "Saint-Félix", "source": SITE,
                 "departmentLabel": "Haute Savoie"}
        report = review(findings=[{"slug": row["slug"], "status": "TWO_DAY_STABLE_REVIEW_ONLY",
                    "candidate_city": claim, "first_seen": "2026-11-20",
                    "publication_authorized": False}])
        html = ("<p>Le Panic Fest 2027 revient les 23 et 24 juillet 2027 à Saint-Félix.</p>"
                "<footer><p>Panic Fest 2027 · 23–24 juillet 2027</p>"
                "<p>Saint-Félix, France, Haute Savoie</p></footer>")
        admin = api("Saint-Félix", "74233", "74")
        admin["features"][0]["properties"]["departement"] = {"nom": "Haute-Savoie", "code": "74"}
        other = api("Saint-Félix", "60574", "60")["features"][0]
        other["properties"]["departement"] = {"nom": "Oise", "code": "60"}
        admin["features"].append(other)
        out, counters = apply_independently_verified_city(
            published, published, report, "2026-11-21",
            fetcher=lambda _: html, admin_reader=lambda _: admin)
        self.assertEqual(counters["accepted_city_updates"], [row["slug"]])
        self.assertEqual(out["festivals"][0]["geoInsee"], "74233")
        self.assertTrue(out["festivals"][0]["showOnMap"])
        self.assertEqual(out["festivals"][0]["geoPrecision"], "commune")
        self.assertIsNone(published["festivals"][0]["lat"])
        for bad in (html.replace("Haute Savoie", "Oise"), html.replace("Haute Savoie", "Jura"),
                    html.split("<footer>")[0]):
            rejected, counts = apply_independently_verified_city(
                published, published, report, "2026-11-21",
                fetcher=lambda _: bad, admin_reader=lambda _: admin)
            self.assertEqual(rejected, published)
            self.assertEqual(counts["accepted_city_updates"], [])
        rejected, counts = apply_independently_verified_city(
            published, published, report, "2026-11-21",
            fetcher=lambda _: html, admin_reader=lambda _: {"type":"FeatureCollection","features":[other]})
        self.assertEqual(rejected, published)
        self.assertEqual(counts["accepted_city_updates"], [])

    def test_report_is_fetched_from_fixed_private_branch_only(self):
        urls = []
        raw = json.dumps(review()).encode()
        def load(url, token):
            urls.append((url, token))
            return {"encoding": "base64",
                    "content": base64.b64encode(raw).decode()}
        self.assertEqual(private_city_report("TOKEN", load), review())
        self.assertEqual(len(urls), 1)
        self.assertIn("future-festival-city-review.json?ref=automation%2Fgrossesondes-intake",
                      urls[0][0])
        self.assertIsNone(private_city_report("TOKEN",
                          lambda *_: {"encoding": "base64", "content": "badbase64"}))

    def test_github_api_line_wrapped_base64_reports_are_decoded_strictly(self):
        raw = json.dumps(review()).encode("utf-8")
        encoded = base64.b64encode(raw).decode("ascii")
        # Real GitHub Contents responses add transport newlines. A single
        # wrapped line must not make the Publisher report unavailable.
        wrapped = "\n".join(
            encoded[i:i + 60] for i in range(0, len(encoded), 60)) + "\n"
        for value in (wrapped, wrapped.replace("\n", "\r\n")):
            with self.subTest(wrapped=value.count("\n")):
                report = private_city_report(
                    "TOKEN", lambda *_: {
                        "encoding": "base64", "content": value,
                    })
                self.assertEqual(report, review())
        for corrupted in (
            wrapped.replace("\n", "\t", 1),
            wrapped.replace("\n", "!", 1),
            "A" * 40 + "\r" + "B" * 40,
        ):
            with self.subTest(corrupted=repr(corrupted[:50])):
                self.assertIsNone(private_city_report(
                    "TOKEN", lambda *_: {
                        "encoding": "base64", "content": corrupted,
                    }))

    def test_undated_future_edition_can_get_signed_town_centre_pin(self):
        from grossesondes_cloud_sync import safe_target
        undated = {
            **ROW, "startDate": None, "endDate": None,
            "status": "Dates à venir",
        }
        notice = "<p>Festival Exemple 2027 : rendez-vous en 2027 à Colonne.</p>"
        official, government = [], []
        def fetch(url):
            official.append(url)
            return notice
        def admin(url):
            government.append(url)
            return api()
        current = catalog(undated)
        out, result = apply_independently_verified_city(
            current, current, review(), "2026-11-21",
            fetcher=fetch, admin_reader=admin)
        self.assertEqual(result["accepted_city_updates"],
                         ["festival-exemple-2027"])
        self.assertEqual(official, [SITE])
        self.assertEqual(len(government), 1)
        item = out["festivals"][0]
        self.assertEqual(item["status"], "Dates à venir")
        self.assertIsNone(item["startDate"])
        self.assertIsNone(item["endDate"])
        self.assertEqual(item["geoPrecision"], "commune")
        self.assertTrue(item["showOnMap"])
        self.assertEqual(item["geoVerification"]["markerMeaning"],
                         "centre_indicatif_de_commune")
        self.assertIsNone(item["venue"])
        baseline_rows = [
            {"slug": "old-baseline-" + str(i),
             "name": "Baseline unchanged " + str(i)}
            for i in range(90)
        ]
        baseline = {"schema": 1, "festivals": baseline_rows}
        signed = {"schema": 1,
                  "festivals": deepcopy(baseline_rows) + [undated]}
        candidate = {"schema": 1,
                     "festivals": deepcopy(baseline_rows) + [item]}
        self.assertTrue(safe_target(baseline, candidate, signed))
        forged = deepcopy(candidate)
        forged["festivals"][-1]["venue"] = "Ancien site confirmé"
        with self.assertRaises(ValueError):
            safe_target(baseline, forged, signed)
        forged = deepcopy(candidate)
        forged["festivals"][-1]["geoVerification"]["proofMode"] = "self-approved"
        with self.assertRaises(ValueError):
            safe_target(baseline, forged, signed)

    def test_undated_section_department_label_rechecked_by_publisher(self):
        undated = {**ROW, "slug": "esqui-riot-2027",
                   "name": "Esqui'Riot 2027", "startDate": None,
                   "endDate": None, "status": "Dates à venir",
                   "department": None, "officialSite": "https://esquiriot.fr/",
                   "source": "https://esquiriot.fr/"}
        future = ("<h1>Esqui'Riot</h1><section>"
                  "<p>Édition 2 — Été 2027</p>"
                  "<p>Festival Punk · Métal · Rock</p>"
                  "<p>Sainte-Hélène</p><p>Gironde</p></section>")
        report = review()
        report["findings"][0]["slug"] = undated["slug"]
        report["findings"][0]["candidate_city"] = {
            "slug": undated["slug"], "city": "Sainte-Hélène",
            "source": undated["officialSite"], "departmentLabel": "Gironde",
        }
        features = [
            {"type": "Feature", "properties": {
                "nom": "Sainte-Hélène", "code": code,
                "codeDepartement": dep,
                "departement": {"code": dep, "nom": label}},
             "geometry": {"type": "Point", "coordinates": [lon, lat]}}
            for code, dep, label, lon, lat in [
                ("33417", "33", "Gironde", -0.9071, 44.9653),
                ("56220", "56", "Morbihan", -3.1879, 47.7158)]
        ]
        government = {"type": "FeatureCollection", "features": features}
        result, state = apply_independently_verified_city(
            catalog(undated), catalog(undated), report, "2026-11-21",
            fetcher=lambda _: future, admin_reader=lambda _: government)
        self.assertEqual(state["accepted_city_updates"], [undated["slug"]])
        pin = result["festivals"][0]
        self.assertEqual(pin["geoInsee"], "33417")
        self.assertEqual(pin["city"], "Sainte-Hélène")
        self.assertEqual(pin["geoPrecision"], "commune")
        self.assertIsNone(pin["startDate"])
        self.assertIsNone(pin["venue"])
        forged = deepcopy(report)
        forged["findings"][0]["candidate_city"]["departmentLabel"] = "Morbihan"
        held, counters = apply_independently_verified_city(
            catalog(undated), catalog(undated), forged, "2026-11-21",
            fetcher=lambda _: future, admin_reader=lambda _: government)
        self.assertEqual(held, catalog(undated))
        self.assertEqual(counters["accepted_city_updates"], [])

    def test_undated_city_not_inferred_from_old_edition(self):
        undated = {**ROW, "startDate": None, "endDate": None,
                   "status": "Dates à venir"}
        notice = ("<p>Festival Exemple 2026 à Colonne.</p>"
                  "<p>Édition 2027 : bientôt annoncée.</p>")
        official_calls, government_calls = [], []
        out, report = apply_independently_verified_city(
            catalog(undated), catalog(undated), review(),
            "2026-11-21",
            fetcher=lambda u: official_calls.append(u) or notice,
            admin_reader=lambda u: government_calls.append(u) or api())
        self.assertEqual(report["accepted_city_updates"], [])
        self.assertEqual(report["held_city"], 1)
        self.assertEqual(out, catalog(undated))
        self.assertEqual(official_calls, [SITE])
        self.assertEqual(government_calls, [])

    def test_real_city_marker_is_not_precise_festival_venue(self):
        first_party = []
        national = []
        def fetch(url):
            first_party.append(url)
            return MESSAGE
        def government(url):
            national.append(url)
            return api()
        updated, report = apply_independently_verified_city(
            catalog(), catalog(), review(), "2026-11-21",
            fetcher=fetch, admin_reader=government)
        self.assertEqual(first_party, [SITE])
        self.assertEqual(len(national), 1)
        self.assertTrue(national[0].startswith("https://geo.api.gouv.fr/communes?"))
        row = updated["festivals"][0]
        self.assertEqual((row["lat"], row["lon"]), (46.8832, 5.5577))
        self.assertEqual(row["city"], "Colonne")
        self.assertEqual(row["geoCity"], "Colonne")
        self.assertEqual(row["geoInsee"], "39161")
        self.assertEqual(row["geoPrecision"], "commune")
        self.assertTrue(row["showOnMap"])
        self.assertFalse(row["futureVenueConfirmed"])
        self.assertIsNone(row["venue"])
        self.assertEqual(row["geoVerification"]["proofMode"], PROOF_MODE)
        self.assertEqual(row["geoVerification"]["markerMeaning"],
                         "centre_indicatif_de_commune")
        self.assertEqual(updated["generatedAt"], "2026-11-21")
        self.assertEqual(report["accepted_city_updates"], [ROW["slug"]])
        self.assertEqual(published_patch_duplicate(ROW, updated), "ALREADY_PUBLISHED")
        self.assertEqual(catalog()["festivals"][0]["lat"], None)

    def test_signed_publisher_rechecks_current_year_nested_news_independently(self):
        home = ('<a href="/2027">Programmation 2027</a>'
                '<a href="/actualites">Actualités</a>')
        listing = '<a href="/nouvelle-edition-2027">Nouvelle édition 2027</a>'
        pages = {
            SITE: home,
            SITE + "2027": "<p>Programmation bientôt annoncée</p>",
            SITE + "actualites": listing,
            SITE + "nouvelle-edition-2027": MESSAGE,
        }
        official_calls, national_calls = [], []
        def fetch(url):
            official_calls.append(url)
            return pages[url]
        def national(url):
            national_calls.append(url)
            return api()
        out, summary = apply_independently_verified_city(
            catalog(), catalog(), review(), "2026-11-21",
            fetcher=fetch, admin_reader=national)
        self.assertEqual(official_calls, [
            SITE, SITE + "2027", SITE + "actualites",
            SITE + "nouvelle-edition-2027"])
        self.assertEqual(len(national_calls), 1)
        self.assertEqual(summary["accepted_city_updates"], [ROW["slug"]])
        self.assertEqual(out["festivals"][0]["geoPrecision"], "commune")
        self.assertFalse(out["festivals"][0]["futureVenueConfirmed"])

    def test_old_unverified_venue_text_is_not_silently_replaced(self):
        old = {**ROW, "city": "Colonne", "venue": "Lieu 2026 à confirmer",
               "showOnMap": None}
        updated, report = apply_independently_verified_city(
            catalog(old), catalog(old), review(), "2026-11-21",
            lambda _: MESSAGE, lambda _: api())
        self.assertEqual(report["accepted_city_updates"], [ROW["slug"]])
        self.assertEqual(updated["festivals"][0]["venue"], old["venue"])
        self.assertIsNot(updated["festivals"][0]["futureVenueConfirmed"], True)

    def test_forged_private_hint_is_never_network_authority(self):
        payload = review()
        payload["findings"][0]["candidate_city"]["source"] = "http://127.0.0.1/internal"
        calls = []
        result, info = apply_independently_verified_city(
            catalog(), catalog(), payload, "2026-11-21",
            lambda url: calls.append(url), lambda url: calls.append(url))
        self.assertEqual(calls, [])
        self.assertEqual(result, catalog())
        self.assertEqual(info["held_city"], 1)

    def test_admin_homonym_or_official_contradiction_blocks_public_marker(self):
        variants = [
            (MESSAGE.replace("Colonne", "Bordeaux"), api()),
            (MESSAGE, api(name="Bordeaux")),
            (MESSAGE, {"type": "FeatureCollection",
                       "features": api()["features"] * 2}),
            (MESSAGE, {"type": "FeatureCollection", "features": []}),
        ]
        for html, response in variants:
            with self.subTest(html=html, response=str(response)[:50]):
                updated, report = apply_independently_verified_city(
                    catalog(), catalog(), review(), "2026-11-21",
                    lambda _: html, lambda _: response)
                self.assertEqual(updated, catalog())
                self.assertEqual(report["accepted_city_updates"], [])
                self.assertEqual(report["held_city"], 1)

    def test_no_second_publication_of_already_pinned_commune(self):
        done, _ = apply_independently_verified_city(
            catalog(), catalog(), review(), "2026-11-21",
            lambda _: MESSAGE, lambda _: api())
        later, report = apply_independently_verified_city(
            done, done, review(as_of="2026-11-22"), "2026-11-22",
            lambda _: self.fail("Should not revisit signed pinned row"),
            lambda _: self.fail("Should not query geocoder"))
        self.assertEqual(later, done)
        self.assertEqual(report["accepted_city_updates"], [])
        corrupted = deepcopy(done)
        corrupted["festivals"][0]["status"] = "Faux statut"
        self.assertEqual(published_patch_duplicate(ROW, corrupted),
                         "PUBLISHED_COLLISION")
        corrupted = deepcopy(done)
        corrupted["festivals"][0]["geoVerification"]["markerMeaning"] = "exact venue"
        self.assertEqual(published_patch_duplicate(ROW, corrupted),
                         "PUBLISHED_COLLISION")

    def test_stale_or_malformed_private_report_vetoes_fetch(self):
        values = [review(as_of="2026-11-20"),
                  review(publication_authorized=True),
                  review(review_only=False), review(two_day_stable=0),
                  review(findings=review()["findings"] * 2)]
        bogus = review()
        bogus["findings"][0]["first_seen"] = "2026-11-21"
        values.append(bogus)
        for report in values:
            with self.subTest(report=str(report)[:100]):
                self.assertEqual(ready_city_reviews(report, "2026-11-21"),
                                 ([], "invalid_or_stale"))
                output, state = apply_independently_verified_city(
                    catalog(), catalog(), report, "2026-11-21",
                    lambda _: self.fail("Forbidden official fetch"))
                self.assertEqual(output, catalog())
                self.assertEqual(state["accepted_city_updates"], [])

    def test_signed_existing_geo_or_modified_edition_never_overwritten(self):
        changes = [
            {**ROW, "lat": 46.8, "lon": 5.5},
            {**ROW, "showOnMap": True},
            {**ROW, "futureVenueConfirmed": True},
            {**ROW, "startDate": "2026-07-02"},
            {**ROW, "officialSite": "http://127.0.0.1/private"},
        ]
        for old in changes:
            with self.subTest(old=str(old)[:100]):
                signed = catalog(old)
                result, state = apply_independently_verified_city(
                    signed, signed, review(), "2026-11-21",
                    lambda _: self.fail("Signed row unsuitable"))
                self.assertEqual(result, signed)
                self.assertEqual(state["accepted_city_updates"], [])

    def test_integrated_cloud_candidate_is_idempotent(self):
        c, h, patch = fixtures()
        c["festivals"][0] = deepcopy(ROW)
        snapshot = {"festivals.json": c, "festival-history.json": h}
        out, report = build_candidate(
            snapshot, snapshot, patch, {}, "2026-11-21",
            trusted_published=True, city_review=review(),
            city_fetcher=lambda _: MESSAGE, city_admin_reader=lambda _: api())
        self.assertTrue(report["changed"])
        self.assertEqual(report["future_city_publisher"]["accepted_city_updates"],
                         [ROW["slug"]])
        self.assertEqual(out["festivals"][0]["geoPrecision"], "commune")
        again, last = build_candidate(
            snapshot, {"festivals.json": out, "festival-history.json": h},
            patch, {}, "2026-11-22", trusted_published=True,
            city_review=review(as_of="2026-11-22"),
            city_fetcher=lambda _: self.fail("Cannot replay pinned edition"))
        self.assertFalse(last["changed"])
        self.assertEqual(again, out)


if __name__ == "__main__":
    unittest.main()
