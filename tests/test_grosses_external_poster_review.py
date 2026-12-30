import sys
from pathlib import Path
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from grossesondes_external_poster_review import candidates, raster_url, scan

SITE = "https://festival-exemple.fr/"
ROW = {"slug": "festival-exemple-2027", "name": "Festival Exemple 2027",
       "startDate": "2027-08-13", "endDate": "2027-08-15",
       "officialSite": SITE, "lineup": []}
CAT = {"schema": 1, "festivals": [ROW]}
URL = "https://cdn.public.fr/public/exemple-2027-infos.png?enable-io=true&enable=upscale&crop=0.75%3A1&width=800"


class ExternalRasterTests(unittest.TestCase):
    def test_only_explicit_current_visible_named_raster(self):
        self.assertTrue(raster_url(URL))
        html = '<main><img src="' + URL.replace("&", "&amp;") + '"></main>'
        self.assertEqual(candidates(html, SITE, ROW), [URL])
        for bad in (html.replace("<img", "<img hidden"), html.replace("2027", "2026"),
                    html.replace("exemple", "autre"), html.replace("cdn.public.fr", "festival-exemple.fr"),
                    html.replace("<main>", "<nav>").replace("</main>", "</nav>")):
            self.assertEqual(candidates(bad, SITE, ROW), [])
        for bad in (URL.replace("https:", "http:"), URL.replace("cdn.public.fr", "127.0.0.1"),
                    URL.replace("cdn.public.fr", "user@cdn.public.fr"), URL.replace("width=800", "width=8000"),
                    URL.replace("width=800", "url=https://other.fr/"), URL + "&width=800",
                    URL.replace("public/", "public/../"), URL.replace(".png", ".svg"), URL + "#x"):
            self.assertFalse(raster_url(bad), bad)

    def test_larger_declared_raster_is_same_image_and_review_only(self):
        from grossesondes_external_poster_review import larger_declared_raster
        medium = URL.replace("width=800", "width=1252")
        large = URL.replace("width=800", "width=1920")
        srcset = medium + " 1252w, " + large + " 1920w"
        self.assertEqual(larger_declared_raster(URL, srcset), large)
        declared = large.replace("enable=upscale&", "")
        self.assertEqual(larger_declared_raster(URL, declared + " 1920w"), declared)
        self.assertEqual(larger_declared_raster(URL.replace("enable=upscale&", ""),
                                                large + " 1920w"),
                         URL.replace("enable=upscale&", ""))
        for wrong in (
                large.replace("cdn.public.fr", "other.fr") + " 1920w",
                large.replace("exemple-2027-infos.png", "another.png") + " 1920w",
                large.replace("crop=0.75", "crop=0.85") + " 1920w",
                large + " 1252w", large + " 2x",
                large.replace("width=1920", "width=8000") + " 8000w",
                large + "&width=1920 1920w", large + "#x 1920w",
                large + " 1920w," + ("x," * 20)):
            self.assertEqual(larger_declared_raster(URL, wrong), URL)
        html = ('<main><h1>Festival Exemple 2027</h1>'
                '<p>Festival Exemple du 13 au 15 août 2027</p><img src="' +
                URL.replace("&", "&amp;") + '" srcset="' +
                srcset.replace("&", "&amp;") + '"></main>')
        # Publisher's original image selection is explicitly unchanged.
        self.assertEqual(candidates(html, SITE, ROW), [URL])
        self.assertEqual(candidates(html, SITE, ROW, prefer_large=True), [large])
        read = Mock(return_value=("image/png", b"fake"))
        report = scan(CAT, "2026-11-28", fetch=lambda _: html, read=read,
                      recognize=Mock(return_value=[]))
        read.assert_called_once_with(large)
        self.assertEqual(report["images_read"], 1)
        self.assertFalse(report["publication_authorized"])
        self.assertNotIn(large, str(report))

    def test_fresh_signed_root_and_no_publication(self):
        html = ('<main><h1>Festival Exemple 2027</h1><p>Festival Exemple du 13 au 15 août 2027</p>'
                '<img src="' + URL.replace("&", "&amp;") + '"></main>')
        read = Mock(return_value=("image/png", b"fake"))
        report = scan(CAT, "2026-11-28", fetch=lambda _: html, read=read,
                      recognize=Mock(return_value=[]))
        read.assert_called_once_with(URL)
        self.assertFalse(report["publication_authorized"])
        self.assertNotIn(URL, str(report))
        read.reset_mock()
        scan(CAT, "2026-11-28", fetch=lambda _: html.replace("août 2027", "août 2026"),
             read=read, recognize=Mock(return_value=[]))
        read.assert_not_called()
        for wrong in (html.replace("13 au 15 août", "14 au 16 août"),
                      html.replace("</main>", "<p>20 août 2027</p></main>")):
            scan(CAT, "2026-11-28", fetch=lambda _: wrong,
                 read=read, recognize=Mock(return_value=[]))
            read.assert_not_called()

    def test_root_rejections_are_visible_without_reading_images(self):
        from unittest.mock import patch
        html = ('<main><h1>Festival Exemple 2027</h1><p>Festival Exemple du 13 au 15 août 2027</p>'
                '<img src="' + URL.replace("&", "&amp;") + '"></main>')
        read = Mock()
        for fetch, expected in (
            (Mock(side_effect=OSError("private diagnostic detail")), "ROOT_UNAVAILABLE"),
            (Mock(return_value=html), "ROOT_EDITION_UNCONFIRMED"),
            (Mock(return_value=html.replace("13 au 15 août", "14 au 16 août")), "ROOT_DATES_UNCONFIRMED"),
        ):
            with self.subTest(expected=expected), patch(
                "grossesondes_external_poster_review.home_matches_edition",
                return_value=expected != "ROOT_EDITION_UNCONFIRMED"
            ):
                report = scan(CAT, "2026-11-28", fetch=fetch, read=read)
                self.assertEqual(report["rows"], [{"slug": ROW["slug"], "candidates": 0,
                                                  "outcome": expected}])
                self.assertFalse(report["publication_authorized"])
                self.assertNotIn("private diagnostic detail", str(report))
        read.assert_not_called()

    def test_exact_title_and_future_announcement(self):
        from grossesondes_external_poster_review import page, titled_future_announcement
        row = dict(ROW, name="Exemple Sonore 2027", startDate="2027-09-11",
                   endDate="2027-09-11")
        html = ("<html><head><title>Exemple Sonore</title></head><body><main>"
                "<p>Merci pour cette édition 2026. Préparez-vous pour le 11 septembre 2027 !</p>"
                "</main></body></html>")
        self.assertTrue(titled_future_announcement(html, page(html), row))
        for bad in (html.replace("Exemple Sonore", "Autre Sonore"),
                    html.replace("Exemple Sonore", "Exemple Sonore 2026"),
                    html.replace("Préparez-vous pour le", "Photos prises le"),
                    html.replace("11 septembre", "12 septembre"),
                    html.replace("<p>", "<p hidden>"),
                    html.replace("</main>", "<p>Festival annulé</p></main>")):
            self.assertFalse(titled_future_announcement(bad, page(bad), row), bad)
        from grossesondes_external_poster_review import exact_root_dates
        conflict = html.replace("</main>", "<p>12 septembre 2027</p></main>")
        self.assertFalse(exact_root_dates(page(conflict), row))

    def test_unordered_identity_flags_never_grant_claims(self):
        from grossesondes_external_poster_review import unordered_identity_flags
        from grossesondes_official_poster_ocr import poster_review_claims
        def word(text, x, y, confidence=99):
            return {"text": text, "box": [x, y, 60, 18],
                    "confidence": confidence, "review_only": True}
        words = [word("Exemple", 0, 0), word("2027", 400, 200),
                 word("2026", 400, 250, 45)]
        flags = unordered_identity_flags(ROW, words)
        self.assertTrue(flags["all_strong_brand_tokens_present"])
        self.assertTrue(flags["strong_expected_year_token_present"])
        self.assertTrue(flags["other_year_token_present"])
        self.assertNotIn("claims", flags)
        self.assertNotIn("Exemple", str(flags))
        proof = poster_review_claims(ROW, {"status": "review_only",
                                    "review_only": True, "words": words})
        self.assertFalse(proof["publication_authorized"])
        self.assertEqual(proof["claims"], {})
        self.assertEqual(unordered_identity_flags(ROW, [{"text": "invalid"}]), {})
        self.assertFalse(unordered_identity_flags(ROW, words[:1])["expected_year_token_present"])

    def test_alternate_layout_is_independent_and_refuses_conflicting_years(self):
        from grossesondes_external_poster_review import alternate_layout_diagnostic
        def word(text, x, y):
            return {"text": text, "box": [x, y, 24, 18],
                    "confidence": 99, "review_only": True}
        original = [word("2027", 0, 0)]
        alternate = Mock(return_value=[word("Exemple", 0, 0), word("2026", 0, 30)])
        result = alternate_layout_diagnostic(ROW, original, "image/png", b"fake", alternate)
        alternate.assert_called_once_with("image/png", b"fake")
        self.assertFalse(result["publication_authorized"])
        self.assertTrue(result["unordered_identity"]["other_year_token_present"])
        self.assertNotIn("claims", result)
        self.assertEqual(original, [word("2027", 0, 0)])
        alternate.reset_mock()
        result = alternate_layout_diagnostic(ROW, original + [word("2026", 0, 50)],
                                             "image/png", b"fake", alternate)
        self.assertEqual(result["status"], "PRIMARY_IDENTITY_CONFLICT_OR_MISSING")
        alternate.assert_not_called()
        result = alternate_layout_diagnostic(ROW, original, "image/png", b"fake",
                                             Mock(side_effect=TimeoutError()))
        self.assertEqual(result["status"], "ALTERNATE_UNAVAILABLE")

    def test_access_header_date_venue_and_postal_hint_agree_in_one_pass(self):
        from grossesondes_external_poster_review import dated_access_header_review
        row = dict(ROW, startDate="2027-09-11", endDate="2027-09-11")
        def line(value, y, x=0, confidence=99):
            words = []
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": confidence, "review_only": True})
                x += width + 6
            return words
        # Layout of the public practical-information poster, not copied OCR
        # or coordinates. Real artwork must still pass the live review.
        day = line("SAMEDI 11 . 09 . 2027", 0)
        location = line("CHANAC (48) · SALLE POLYVALENTE", 24)
        postal = line("48230 Chanac", 140)
        good = day + location + postal
        result = dated_access_header_review(row, good)
        self.assertEqual(result["outcome"], "DATED_HEADER_POSTAL_AGREEMENT_REVIEW_ONLY")
        self.assertFalse(result["publication_authorized"])
        self.assertFalse(result["event_location_confirmed"])
        self.assertNotIn("Chanac", str(result))
        self.assertNotIn("48230", str(result))
        header = dated_access_header_review(row, day + location)
        self.assertEqual(header["outcome"], "DATED_HEADER_ONLY_REVIEW_ONLY")
        self.assertFalse(header["publication_authorized"])
        self.assertFalse(header["event_location_confirmed"])
        for bad in (
                day + location + line("48000 Mende", 140),
                day + line("CHANAC (34) · SALLE POLYVALENTE", 24) + postal,
                day + line("CHANAC (48) · SALLE POLYVALENTE", 90) + postal,
                day + line("CHANAC (48) · SALLE POLYVALENTE", 24, x=300) + postal,
                day + line("CHANAC (48) · SALLE POLYVALENTE", 24, confidence=70) + postal,
                day + line("CHANAC (48) · PARKING", 24) + postal,
                day + location + postal + line("30000 Nîmes", 200),
                day + location + postal + line("ANNULE", 220),
                day + location + postal + line("2026", 220),
                day + location + postal + line("DIMANCHE 12 . 09 . 2027", 220),
                day + location + postal + line("Sponsor", 24, x=450),
                line("DIMANCHE 11 . 09 . 2027", 0) + location + postal):
            with self.subTest(bad=bad):
                self.assertNotEqual(dated_access_header_review(row, bad)["outcome"],
                                    "DATED_HEADER_POSTAL_AGREEMENT_REVIEW_ONLY")
        self.assertEqual(dated_access_header_review(dict(row, department="34"), good)["outcome"],
                         "DATED_HEADER_POSTAL_CONFLICT")

    def test_access_header_crop_stays_local_and_bounded(self):
        import io
        try:
            from PIL import Image
        except ModuleNotFoundError as exc:
            if exc.name != "PIL":
                raise
            self.skipTest("Pillow is supplied by the dedicated OCR workflow")
        from unittest.mock import patch
        from types import SimpleNamespace
        from grossesondes_external_poster_review import alternate_access_header_read
        buffer = io.BytesIO()
        Image.new("RGB", (1000, 1000), "white").save(buffer, format="PNG")
        def fake_ocr(command, **kwargs):
            with Image.open(command[1]) as cropped:
                self.assertEqual(cropped.size, (1600, 560))
                self.assertEqual(cropped.mode, "L")
            self.assertEqual(command[-3:], ["--psm", "6", "tsv"])
            self.assertEqual(kwargs["timeout"], 12)
            self.assertFalse(kwargs["shell"])
            return SimpleNamespace(stdout=b"level\tleft\ttop\twidth\theight\tconf\ttext\n5\t0\t0\t10\t10\t99\t2027\n")
        with patch("grossesondes_external_poster_review.subprocess.run", side_effect=fake_ocr) as run:
            words = alternate_access_header_read("image/png", buffer.getvalue())
        run.assert_called_once()
        self.assertEqual(words[0]["text"], "2027")
        self.assertTrue(words[0]["review_only"])

    def test_postal_hint_without_edition_proof_enables_one_bounded_layout_pass(self):
        from unittest.mock import patch
        row = dict(ROW, lat=None, lon=None, showOnMap=False,
                   startDate="2027-09-11", endDate="2027-09-11")
        cat = {"schema": 1, "festivals": [row]}
        root = ('<main><h1>Festival Exemple 2027</h1>'
                '<p>Festival Exemple le 11 septembre 2027</p>'
                '<a href="/venir-au-festival/">Venir au festival</a></main>')
        access = ('<main><h1>Informations pratiques</h1><img src="' +
                  URL.replace("&", "&amp;") + '"></main>')
        def line(value, y):
            words, x = [], 0
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": 99, "review_only": True})
                x += width + 6
            return words
        primary = line("2027", 0) + line("48230 Chanac", 140)
        second = line("SAMEDI 11 . 09 . 2027", 0) + line(
            "CHANAC (48) · SALLE POLYVALENTE", 24) + line("48230 Chanac", 140)
        fetch = Mock(side_effect=lambda url: root if url == SITE else access)
        reader = Mock(return_value=("image/png", b"fake"))
        alternate = Mock(return_value=second)
        with patch("grossesondes_external_poster_review.poster_review_claims",
                   return_value={"status": "edition_identity_or_dates_unproven",
                                 "diagnostics": {}, "claims": {}}):
            report = scan(cat, "2026-11-28", tick=0, fetch=fetch, read=reader,
                          recognize=Mock(return_value=primary), alternate=Mock(side_effect=AssertionError),
                          header_alternate=alternate)
        reader.assert_called_once()
        alternate.assert_called_once_with("image/png", b"fake")
        self.assertEqual(fetch.call_count, 2)
        item = report["rows"][0]
        self.assertTrue(item["unique_postal_location_hint"])
        self.assertEqual(item["alternate_layout"]["mode"], "ACCESS_HEADER")
        self.assertEqual(item["dated_access_header"]["outcome"], "NO_DATED_ACCESS_HEADER")
        self.assertEqual(item["alternate_layout"]["dated_access_header"]["outcome"],
                         "DATED_HEADER_POSTAL_AGREEMENT_REVIEW_ONLY")
        self.assertFalse(report["publication_authorized"])
        self.assertFalse(item["alternate_layout"]["publication_authorized"])
        self.assertEqual(item["claim_types"], [])
        self.assertNotIn("Chanac", str(report))
        self.assertNotIn("48230", str(report))
        alternate.reset_mock()
        with patch("grossesondes_external_poster_review.poster_review_claims",
                   return_value={"status": "edition_conflict_or_year_missing",
                                 "diagnostics": {"contradictory_dates": True}, "claims": {}}):
            scan(cat, "2026-11-28", tick=0, fetch=fetch, read=reader,
                 recognize=Mock(return_value=primary), alternate=Mock(side_effect=AssertionError),
                          header_alternate=alternate)
        alternate.assert_not_called()

    def test_numeric_date_diagnostic_requires_single_confident_weekday_line(self):
        from grossesondes_external_poster_review import numeric_date_diagnostic
        row = dict(ROW, startDate="2027-09-11", endDate="2027-09-11")
        def line(value, y=0, confidence=99):
            words = []
            x = 0
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": confidence, "review_only": True})
                x += width + 6
            return words
        good = line("SAMEDI 11 . 09 . 2027")
        self.assertTrue(numeric_date_diagnostic(row, good)["numeric_exact_date"])
        for bad in (line("11 . 09 . 2027"), line("SAMEDI 11 . 09 . 2027", confidence=60),
                    line("SAMEDI 11") + line("09 . 2027", y=50),
                    line("SAMEDI 11 . 09 / 2027")):
            self.assertFalse(numeric_date_diagnostic(row, bad)["numeric_exact_date"])
        for bad in (line("DIMANCHE 11 . 09 . 2027"), line("SAMEDI 31 . 02 . 2027"),
                    good + line("DIMANCHE 12 . 09 . 2027", y=50)):
            result = numeric_date_diagnostic(row, bad)
            self.assertTrue(result["numeric_date_conflict"])
            self.assertFalse(result["numeric_exact_date"])

    def test_postal_location_hints_are_unique_and_never_publication_proof(self):
        from grossesondes_external_poster_review import postal_location_hints, alternate_layout_diagnostic
        def line(value, y=0, confidence=99):
            words = []
            x = 0
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": confidence, "review_only": True})
                x += width + 6
            return words
        good = line("34000 Montpellier")
        self.assertEqual(postal_location_hints(good), [("34000", "montpellier")])
        for bad in (line("34000 Montpellier", confidence=75),
                    line("34000") + line("Montpellier", y=50),
                    line("34000 Montpellier CEDEX"),
                    good + line("30000 Nîmes", y=50),
                    line("00000 Exemple"), line("34000 parking")):
            self.assertEqual(postal_location_hints(bad), [])
        result = alternate_layout_diagnostic(ROW, line("2027"), "image/png", b"fake",
                                             Mock(return_value=good))
        self.assertTrue(result["unique_postal_location_hint"])
        self.assertFalse(result["publication_authorized"])
        self.assertNotIn("Montpellier", str(result))
        self.assertNotIn("34000", str(result))

    def test_linked_surfaces_do_not_inherit_root_dates(self):
        from grossesondes_external_poster_review import linked_surface_status
        img = '<img src="' + URL.replace("&", "&amp;") + '">'
        neutral = "<main><h1>Informations pratiques</h1>" + img + "</main>"
        current = ("<main><h1>Festival Exemple 2027</h1>"
                   "<p>Du 13 au 15 août 2027</p>" + img + "</main>")
        self.assertEqual(linked_surface_status(neutral, ROW), "LINK_CONTEXT_ONLY")
        self.assertEqual(linked_surface_status(current, ROW), "LINK_EXACT_DATES")
        for html in (neutral.replace("Informations pratiques", "Festival Exemple 2026"),
                     current.replace("13 au 15 août", "14 au 16 août"),
                     current.replace("</main>", "<p>Festival annulé</p></main>"),
                     "<title>Archives 2026</title>" + neutral):
            self.assertEqual(linked_surface_status(html, ROW), "LINK_EDITION_CONFLICT")
            root = ("<main><h1>Festival Exemple 2027</h1>"
                    "<p>Festival Exemple du 13 au 15 août 2027</p>"
                    '<a href="/infos-pratiques/">Informations pratiques</a></main>')
            read = Mock()
            report = scan(CAT, "2026-11-28",
                          fetch=lambda url: root if url == SITE else html, read=read)
            read.assert_not_called()
            self.assertEqual(report["rows"][0]["linked_surfaces_rejected"], 1)
            self.assertFalse(report["publication_authorized"])

    def test_postal_venue_role_is_explicit_geometric_and_review_only(self):
        from grossesondes_external_poster_review import postal_hint_venue_role
        def line(value, y=0, x=0, confidence=99):
            words = []
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": confidence, "review_only": True})
                x += width + 6
            return words
        address = line("34000 Montpellier", 25)
        for words, expected in (
                (address, "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Lieu : 34000 Montpellier"), "EXPLICIT_LOCATION_LABEL_REVIEW_ONLY"),
                (line("Lieu du festival") + address, "EXPLICIT_LOCATION_LABEL_REVIEW_ONLY"),
                (line("Salle polyvalente") + address, "ADJACENT_VENUE_TYPE_REVIEW_ONLY"),
                (line("Partenaire") + address, "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Adresse organisateur") + address, "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Parking") + address, "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Salle polyvalente", x=400) + address, "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Salle polyvalente", confidence=80) + address,
                 "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Salle polyvalente") + line("34000 Montpellier", 80),
                 "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Salle polyvalente") + line("Sponsor", x=400) + address,
                 "POSTAL_HINT_WITHOUT_VENUE_ROLE"),
                (line("Salle polyvalente") + address + line("Sponsor", 25, x=400),
                 "AMBIGUOUS_POSTAL_CONTEXT"),
                (address + line("34000 Montpellier", 80), "AMBIGUOUS_POSTAL_CONTEXT"),
                (address + line("30000 Nîmes", 80), "NO_UNIQUE_POSTAL_HINT")):
            with self.subTest(expected=expected, words=words):
                verdict = postal_hint_venue_role(words)
                self.assertEqual(verdict["outcome"], expected)
                self.assertFalse(verdict["event_location_confirmed"])
                self.assertFalse(verdict["publication_authorized"])
                self.assertNotIn("34000", str(verdict))
                self.assertNotIn("Montpellier", str(verdict))

    def test_postal_admin_review_confirms_only_current_commune_department(self):
        from grossesondes_external_poster_review import postal_hint_admin_review
        from official_admin_communes import search_url
        row = dict(ROW, startDate="2027-09-11", endDate="2027-09-11",
                   lat=None, lon=None, showOnMap=False)
        def line(value, y=0, confidence=99):
            words, x = [], 0
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": confidence, "review_only": True})
                x += width + 6
            return words
        words = line("2027") + line("34000 Montpellier", 50)
        proof = {"city": "Montpellier", "codeInsee": "34172",
                 "geoSource": search_url("montpellier"), "lat": 43.6, "lon": 3.9,
                 "publication_authorized": False}
        resolver = Mock(return_value=proof)
        result = postal_hint_admin_review(row, words, resolver)
        resolver.assert_called_once_with("montpellier", "34")
        self.assertEqual(result["outcome"], "CURRENT_COMMUNE_DEPARTMENT_MATCH_REVIEW_ONLY")
        self.assertFalse(result["event_location_confirmed"])
        self.assertFalse(result["publication_authorized"])
        self.assertNotIn("montpellier", str(result).lower())
        self.assertNotIn("34000", str(result))
        self.assertNotIn("34172", str(result))
        for bad_words in (line("34000 Montpellier"), words + line("2026", 100),
                          words + line("30000 Nîmes", 100),
                          words + line("Festival annulé", 100),
                          words + line("DIMANCHE 12 . 09 . 2027", 100)):
            resolver.reset_mock()
            self.assertFalse(postal_hint_admin_review(row, bad_words, resolver)["lookup_attempted"])
            resolver.assert_not_called()
        for bad_row in (dict(row, department="75"), dict(row, city="Nîmes"),
                        dict(row, showOnMap=True), dict(row, cancelled=True)):
            resolver.reset_mock()
            self.assertFalse(postal_hint_admin_review(bad_row, words, resolver)["lookup_attempted"])
            resolver.assert_not_called()
        for bad in (None, dict(proof, publication_authorized=True),
                    dict(proof, codeInsee="75056"), dict(proof, city="Paris"),
                    dict(proof, historicalInsee="34172"),
                    dict(proof, geoSource=search_url("Paris"))):
            result = postal_hint_admin_review(row, words, Mock(return_value=bad))
            self.assertEqual(result["outcome"], "ADMIN_UNAVAILABLE_OR_AMBIGUOUS")
        root = ('<main><h1>Festival Exemple 2027</h1>'
                '<p>Festival Exemple le 11 septembre 2027</p><img src="' +
                URL.replace("&", "&amp;") + '"></main>')
        from unittest.mock import patch
        resolver.reset_mock()
        with patch("grossesondes_external_poster_review.poster_review_claims",
                   return_value={"status": "edition_unproven", "diagnostics": {}, "claims": {}}):
            report = scan({"schema": 1, "festivals": [row]}, "2026-11-28",
                          fetch=lambda _: root, read=Mock(return_value=("image/png", b"fake")),
                          recognize=Mock(return_value=words), admin_resolver=resolver)
        self.assertEqual(report["postal_admin_checks"], 1)
        self.assertEqual(report["rows"][0]["postal_admin_review"]["outcome"],
                         "CURRENT_COMMUNE_DEPARTMENT_MATCH_REVIEW_ONLY")
        self.assertFalse(report["publication_authorized"])
        resolver.assert_called_once_with("montpellier", "34")
        self.assertNotIn("Montpellier", str(report))
        self.assertNotIn("34000", str(report))

    def test_unlocated_access_priority_preserves_budget_and_never_grants_geo(self):
        row = dict(ROW, lat=None, lon=None, showOnMap=False,
                   startDate="2027-09-11", endDate="2027-09-11")
        cat = {"schema": 1, "festivals": [row]}
        root = ('<main><h1>Festival Exemple 2027</h1>'
                '<p>Festival Exemple le 11 septembre 2027</p>'
                '<a href="/programme/">Programme</a><a href="/lineup/">Lineup</a>'
                '<a href="/venir-au-festival/">Venir au festival</a></main>')
        access = ('<main><h1>Informations pratiques</h1><img src="' +
                  URL.replace("&", "&amp;") + '"></main>')
        def line(value, y=0):
            words, x = [], 0
            for token in value.split():
                width = len(token) * 9
                words.append({"text": token, "box": [x, y, width, 18],
                              "confidence": 99, "review_only": True})
                x += width + 6
            return words
        fetch = Mock(side_effect=lambda url: root if url == SITE else
                     access if url.endswith("/venir-au-festival/") else
                     "<main><h1>Programme</h1></main>")
        primary = line("SAMEDI 11 . 09 . 2027")
        alternate = Mock(return_value=line("34000 Montpellier", 50))
        from unittest.mock import patch
        with patch("grossesondes_external_poster_review.poster_review_claims",
                   return_value={"status": "review_only", "diagnostics": {}, "claims": {}}):
            report = scan(cat, "2026-11-28", tick=0, fetch=fetch,
                          read=Mock(return_value=("image/png", b"fake")),
                          recognize=Mock(return_value=primary), alternate=alternate)
        self.assertEqual(fetch.call_count, 3)
        self.assertIn(SITE + "venir-au-festival/", [c.args[0] for c in fetch.call_args_list])
        self.assertEqual(report["images_read"], 1)
        item = report["rows"][0]
        self.assertEqual(item["candidate_origins"], ["LINK_CONTEXT_ONLY"])
        self.assertTrue(item["numeric_calendar"]["numeric_exact_date"])
        self.assertFalse(item["unique_postal_location_hint"])
        self.assertTrue(item["alternate_layout"]["unique_postal_location_hint"])
        self.assertFalse(item["publication_authorized"])
        self.assertFalse(report["publication_authorized"])
        self.assertNotIn("Montpellier", str(report))
        self.assertNotIn("34000", str(report))
        self.assertEqual(item["claim_types"], [])
        alternate.assert_called_once_with("image/png", b"fake")
        fetch.reset_mock()
        report = scan(cat, "2026-11-28", tick=1, fetch=fetch,
                      read=Mock(return_value=("image/png", b"fake")),
                      recognize=Mock(return_value=[]))
        self.assertEqual(fetch.call_count, 3)
        self.assertNotIn(SITE + "venir-au-festival/", [c.args[0] for c in fetch.call_args_list])
        self.assertEqual(report["images_read"], 0)

    def test_neutral_link_is_research_only_even_when_ocr_returns_claims(self):
        from unittest.mock import patch
        root = ("<main><h1>Festival Exemple 2027</h1>"
                "<p>Festival Exemple du 13 au 15 août 2027</p>"
                '<a href="/infos-pratiques/">Informations pratiques</a></main>')
        neutral = ('<main><h1>Informations pratiques</h1><img src="' +
                   URL.replace("&", "&amp;") + '"></main>')
        with patch("grossesondes_external_poster_review.poster_review_claims",
                   return_value={"status": "edition_matches_review_only",
                                 "diagnostics": {}, "claims": {"venue": "Example"}}):
            report = scan(CAT, "2026-11-28",
                          fetch=lambda url: root if url == SITE else neutral,
                          read=Mock(return_value=("image/png", b"fake")),
                          recognize=Mock(return_value=[]))
        self.assertEqual(report["images_read"], 1)
        self.assertEqual(report["rows"][0]["candidate_origins"], ["LINK_CONTEXT_ONLY"])
        self.assertEqual(report["rows"][0]["claim_types"], [])
        self.assertFalse(report["publication_authorized"])

